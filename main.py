import os
import json
import re
from typing import List, Dict, Any, Optional
from datetime import timedelta, date

# LangChain 導入
from langchain_openai import ChatOpenAI
# from langchain.prompts import ChatPromptTemplate
# from langchain.schema.output_parser import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate       # <-- 修正
from langchain_core.output_parsers import StrOutputParser

# 導入你的工具
from tools.search_flights import search_flights
from tools.search_hotel import search_hotels
from tools.search_attractions import search_attractions, search_attractions_v2

# 導入你的狀態模型
from state.model import PlanningState
from tools.poi_distance import summarize_day_legs
from planner.day_planning import (
    find_abnormal_days,
    update_memory_with_day,
    validate_day_plan,
)
from planner.execution import execute_plan_for_state
from planner.itinerary_optimization import optimize_itinerary_for_state
from planner.selection_v2 import find_best_option_for_state_v2
from planner.search_topic_expansion import build_search_topics
from planner.slot_filling import (
    build_timetable_skeleton_for_state,
    fill_timetable_slots_for_state,
)
from planner.utils import (
    content_lines_to_activities,
    extract_destination_from_query,
    extract_title_from_activity,
    has_tool_step,
    is_valid_date_string,
    looks_like_domestic_taiwan_trip,
    nights_from_hotel_params,
    strip_flight_steps,
)
from stateful_trip_demo.backend.agents import run_stateful_demo_pipeline
from stateful_trip_demo.backend.prompts import (
    ITINERARY_SYSTEM, 
    REVIEW_SYSTEM,
    TRIP_BRIEF_SYSTEM, 
    RESEARCH_SYSTEM,
    COMMONSENSE_CONSTRAINT_SYSTEM,
    REPAIR_SYSTEM,)
from planner.stateful_seed import (
    build_stateful_seed_search_topics,
    stateful_seed_for_state,
)
# from dotenv import load_dotenv
# load_dotenv()

class PlannerAgent:
    def __init__(self, api_key: str, model_name: Optional[str] = None):
        resolved = (model_name or os.getenv("OPENAI_MODEL") or "gpt-4o").strip()
        _llm_kwargs: Dict[str, Any] = {
            "api_key": api_key,
            "model": resolved,
            "temperature": 0.0,
        }
        #gpt-5 吃的格式比較不一樣，另外處理
        if resolved.startswith("gpt-5"):
            _llm_kwargs["max_completion_tokens"] = 8192
        self.text_llm = ChatOpenAI(**_llm_kwargs)
        # 包含景點搜尋工具
        self.tools = [search_flights, search_hotels, search_attractions, search_attractions_v2]
        # 綁定工具到 LLM
        self.llm = self.text_llm.bind_tools(self.tools)
        # 預設關閉距離估算（會觸發 geocode/OSRM 網路 I/O，顯著拖慢）
        self.enable_distance_calc = str(os.getenv("ENABLE_DISTANCE_CALC", "0")).strip().lower() in (
            "1", "true", "yes", "on"
        )
        self.available_tools = """
        - search_flights(departure_city: str, destination_city: str, departure_date: str, return_date: str = None): 搜尋航班。支援目的地例如：東京、大阪、仙台、沖繩、福岡、札幌、名古屋、首爾、香港、新加坡、曼谷、釜山。日期 YYYY-MM-DD，return_date 可選。
        - search_hotels(destination: str, checkin_date: str, checkout_date: str, sort_by: str = 'price', sort_order: str = 'asc'): 搜尋飯店。destination 同上。日期 YYYY-MM-DD。
        - search_attractions(destination: str, interest: str): 搜尋該目的地的興趣景點。interest 由你依目的地與使用者喜好決定，例如：動漫、美食、古蹟、購物、自然、親子、夜景、寺廟、海灘、韓劇、咖啡廳 等，可依需求產生多個 search_attractions 呼叫（不同 interest）。
        - search_attractions_v2(queries: list[str], category: str, slot_hint: str, user_intent: str, page: int = 1, enrich_top_n: int = 2): 使用搜尋主題擴展後的具體 Google Maps query 搜尋真實 POI。
        """
    
    def _available_tools_for_state(self, state: PlanningState) -> str:
        show_flight = not self._skip_flight(state)
        show_hotel = self._need_hotel(state) and not self._defer_lodging(state)
        hotel_line = """
        - search_hotels(destination: str, checkin_date: str, checkout_date: str, sort_by: str = 'price', sort_order: str = 'asc'): 搜尋飯店。國內目的地請用精確城市名，例如：台北、台中、台南、高雄、花蓮、台東、澎湖。日期 YYYY-MM-DD。
        """
        attraction_line = """
        - search_attractions(destination: str, interest: str): 搜尋該目的地的興趣景點。interest 由你依目的地與使用者喜好決定，例如：美食、古蹟、親子、自然、夜景、海景、咖啡廳、文青、購物等，可依需求產生多個 search_attractions 呼叫（不同 interest）。
        - search_attractions_v2(queries: list[str], category: str, slot_hint: str, user_intent: str, page: int = 1, enrich_top_n: int = 2): 使用搜尋主題擴展後的具體 Google Maps query 搜尋真實 POI。
        """
        if not show_flight and not show_hotel:
            return attraction_line
        if not show_flight:
            return hotel_line + attraction_line
        if not show_hotel:
            return """
        - search_flights(departure_city: str, destination_city: str, departure_date: str, return_date: str = None): 搜尋航班。支援目的地例如：東京、大阪、仙台、沖繩、福岡、札幌、名古屋、首爾、香港、新加坡、曼谷、釜山。日期 YYYY-MM-DD，return_date 可選。
        """ + attraction_line
        return self.available_tools

    @staticmethod
    def _constraints(state: PlanningState) -> Dict[str, Any]:
        return state.constraints or {}

    def _skip_flight(self, state: PlanningState) -> bool:
        c = self._constraints(state)
        if c.get("skip_flight") is True:
            return True
        if c.get("trip_scope", "international") == "domestic":
            return True
        return looks_like_domestic_taiwan_trip(state.user_query)

    def _need_hotel(self, state: PlanningState) -> bool:
        return self._constraints(state).get("need_hotel", True) is not False
    #把找飯店這件事延後到行程決定之後
    def _defer_lodging(self, state: PlanningState) -> bool:
        return self._constraints(state).get("defer_lodging", False) is True

    @staticmethod
    def _nights_from_hotel_params(checkin_date: str, checkout_date: str, default: int = 4) -> int:
        return nights_from_hotel_params(checkin_date, checkout_date, default)

    @staticmethod
    def is_valid_date(date_str: str) -> bool:
        return is_valid_date_string(date_str)
    
    #將字典（dict or other data structure)轉成純文字
    @staticmethod
    def _json_literal(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False)

    # def _build_search_topic_steps(self, current_state: PlanningState) -> List[str]:
        try:
            topics_payload = build_search_topics(
                llm=self.text_llm,
                user_query=current_state.user_query,
                constraints=current_state.constraints,
            )
        except Exception as exc:
            current_state.constraints.setdefault("search_topic_warnings", []).append(str(exc))
            return []

        current_state.constraints["search_topics"] = topics_payload
        topics = topics_payload.get("topics") if isinstance(topics_payload, dict) else []
        if not isinstance(topics, list):
            return []

        try:
            max_topics = max(1, int(os.getenv("PLAN_SEARCH_TOPIC_LIMIT", "8")))
        except ValueError:
            max_topics = 8
        try:
            enrich_top_n = max(0, int(os.getenv("PLAN_SEARCH_ENRICH_TOP_N", "2")))
        except ValueError:
            enrich_top_n = 2

        steps: List[str] = []
        for topic in topics[:max_topics]:
            if not isinstance(topic, dict):
                continue
            queries = topic.get("queries") or []
            if not isinstance(queries, list) or not queries:
                continue
            steps.append(
                "search_attractions_v2("
                f"queries={self._json_literal(queries[:3])}, "
                f"category={self._json_literal(topic.get('category') or 'attraction')}, "
                f"slot_hint={self._json_literal(topic.get('slot_hint') or 'any')}, "
                f"user_intent={self._json_literal(topic.get('user_intent') or '')}, "
                "page=1, "
                f"enrich_top_n={enrich_top_n}"
                ")"
            )
        return steps
    def _build_search_topic_steps(self, current_state: PlanningState) -> List[str]:
        try:
            max_topics = max(1, int(os.getenv("PLAN_SEARCH_TOPIC_LIMIT", "8")))
        except ValueError:
            max_topics = 8

        try:
            enrich_top_n = max(0, int(os.getenv("PLAN_SEARCH_ENRICH_TOP_N", "2")))
        except ValueError:
            enrich_top_n = 2

        topics: List[Dict[str, Any]] = []
        seed_topics: List[Dict[str, Any]] = []
        llm_topics: List[Dict[str, Any]] = []

        # 1. 先從 stateful seed 產生 topics
        try:
            seed = stateful_seed_for_state(current_state)
            if seed:
                destination = (
                    current_state.constraints.get("destination")
                    or self._extract_destination_from_query(current_state.user_query)
                    or ""
                )
                seed_topics = build_stateful_seed_search_topics(
                    destination=destination,
                    seed=seed,
                    max_topics=max_topics,
                )
        except Exception as exc:
            current_state.constraints.setdefault("search_topic_warnings", []).append(
                f"stateful seed topics failed: {exc}"
            )

        # 2. 再跑原本的 LLM topic expansion
        try:
            topics_payload = build_search_topics(
                llm=self.text_llm,
                user_query=current_state.user_query,
                constraints=current_state.constraints,
            )
            raw_llm_topics = topics_payload.get("topics") if isinstance(topics_payload, dict) else []
            if isinstance(raw_llm_topics, list):
                llm_topics = [t for t in raw_llm_topics if isinstance(t, dict)]

            current_state.constraints["search_topics"] = {
                "stateful_seed_topics": seed_topics,
                "llm_topics_payload": topics_payload,
            }
        except Exception as exc:
            current_state.constraints.setdefault("search_topic_warnings", []).append(
                f"llm topics failed: {exc}"
            )
            current_state.constraints["search_topics"] = {
                "stateful_seed_topics": seed_topics,
                "llm_topics_payload": None,
            }

        # 3. 合併：seed topics 優先，LLM topics 補足
        seen_queries = set()

        def add_topic(topic: Dict[str, Any]) -> None:
            queries = topic.get("queries") or []
            if not isinstance(queries, list) or not queries:
                return

            cleaned_queries = []
            for query in queries:
                q = str(query or "").strip()
                if not q or q in seen_queries:
                    continue
                seen_queries.add(q)
                cleaned_queries.append(q)

            if not cleaned_queries:
                return

            copied = dict(topic)
            copied["queries"] = cleaned_queries[:3]
            topics.append(copied)

        for topic in seed_topics:
            if len(topics) >= max_topics:
                break
            add_topic(topic)

        for topic in llm_topics:
            if len(topics) >= max_topics:
                break
            add_topic(topic)

        current_state.constraints["search_topics_merged"] = topics

        # 4. 跟原本一樣，把 topics 轉成 search_attractions_v2(...) 字串
        steps: List[str] = []
        for topic in topics[:max_topics]:
            queries = topic.get("queries") or []
            if not isinstance(queries, list) or not queries:
                continue

            steps.append(
                "search_attractions_v2("
                f"queries={self._json_literal(queries[:3])}, "
                f"category={self._json_literal(topic.get('category') or 'attraction')}, "
                f"slot_hint={self._json_literal(topic.get('slot_hint') or 'any')}, "
                f"user_intent={self._json_literal(topic.get('user_intent') or '')}, "
                "page=1, "
                f"enrich_top_n={enrich_top_n}"
                ")"
            )

        return steps
    def generate_initial_plan(self, current_state: PlanningState) -> PlanningState:
        prompt_template = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    """你是一位頂級的問題解決專家和專案規劃師。
                    你的任務是根據使用者的請求，生成一個搜尋計劃，並執行任務。
                    你擁有以下工具可以使用：
                    {tools}

                    **重要規則**：
                    1. 每個工具的參數必須嚴格符合其定義的簽名和格式要求。
                    2. 日期參數（例如 departure_date, checkin_date, checkout_date）必須是有效的 YYYY-MM-DD 格式，且**必須是今日之後**（過去或當日查詢常會失敗）。
                    3. 使用者請求提到「某月份」時，請在該月份內生成多個日期範圍；若該月已過，請改為下一個未來的月份。若使用者說「最近」或未指定月份，請以查詢日為準，產生**至少數日後**的日期（避免當日／明日查詢常無結果）。
                    4. **務必遵守 human 訊息開頭的「使用者選項」JSON**：若 trip_scope 為 domestic，**禁止**在 plan 中加入 search_flights；若 need_hotel 為 false 或 defer_lodging 為 true，**禁止** search_hotels。
                    4a. **defer_lodging 為 true 時**代表「先排行程、行程定稿後才規劃住宿」：此階段只排航班（如需要）與景點／美食搜尋，不可搜尋或指定任何飯店。
                    4b. **國內且 need_hotel 為 true 且 defer_lodging 為 false 時**，計畫內**必須至少包含一筆** search_hotels：`destination` 用精確城市名（例如「花蓮」「台南」，勿只寫「台灣」），`checkin_date`／`checkout_date` 為**今日之後**的 YYYY-MM-DD，且退房日晚於入住日（三天兩夜通常為入住 2 晚＝退房日＝入住日往後推 2 天）。
                    5. 國外且需要過夜、且 defer_lodging 為 false 時：每個日期範圍應有 search_flights 與 search_hotels，且 departure_date 等於 checkin_date、return_date 等於 checkout_date（除非選項已排除航班／飯店）。
                    6. 為興趣生成 search_attractions 工具呼叫；可依目的地與使用者描述自動選擇多種 interest（例如東京用動漫、美食，首爾用韓劇、美食，台北用美食、自然、古蹟，曼谷用寺廟、美食）。**search_attractions 最多 4 次**，相近興趣請合併，例如「寶可夢 任天堂」可合併成同一次。
                    7. 支援目的地包含：台灣（台北、台中、高雄、台南、花蓮等）、東京、大阪、仙台、沖繩、福岡、札幌、名古屋、首爾、釜山、香港、新加坡、曼谷等。**日本若說仙台／Sendai，search_flights 的 destination_city 必須用「仙台」；韓國若說釜山／Busan，search_flights 的 destination_city 與 search_hotels 的 destination 必須用「釜山」；勿只寫「日本」「韓國」或誤用「東京」「首爾」。**
                    8. 確保計劃中的工具呼叫語法正確，例如：search_flights(departure_city="台北", destination_city="東京", departure_date="2025-09-01", return_date="2025-09-05")。
                    8a. **plan 陣列內每筆字串必須直接以工具名開頭**：search_flights、search_hotels、search_attractions。**禁止**使用 functions. 或其他前綴（例如錯誤：functions.search_flights(...)）。
                    9. 你的回答必須是純 JSON 格式，不包含任何額外的文字或 Markdown 標記（例如 ```json 或 ```）。
                    10. 若「使用者選項」JSON 內含 **peer_traveler_hints**（相似過往查詢摘要），僅作靈感與工具安排參考；**目的地、天數、日期、預算仍以當前使用者這句請求與選項為準**，不可把舊查詢的目的地套用到本次。

                    JSON 格式必須是：
                    {{
                        "plan": ["工具呼叫1", "工具呼叫2", ...]
                    }}

                    **今日日期**：{today}。請依此判斷「今日之後」與「該月是否已過」；例如若今日為 2026-03-15，則「今年三月」應使用 2026-03-xx，不可使用 2024 或 2025 年的三月。
                    """,
                ),
                ("human", "使用者選項（JSON）：{opts_json}\n\n這是我的請求：{query}"),
            ]
        )

        chain = prompt_template | self.text_llm | StrOutputParser()

        print("--- Planner Agent 正在呼叫 LLM 進行思考... ---")

        today_str = date.today().isoformat()
        c = self._constraints(current_state)
        opt_dict: Dict[str, Any] = {
            "trip_scope": c.get("trip_scope", "international"),
            "need_hotel": self._need_hotel(current_state),
            "defer_lodging": self._defer_lodging(current_state),
            "transport_pref": c.get("transport_pref", "public"),
            "pace": c.get("pace", "normal"),
            "dietary_notes": c.get("dietary_notes") or "",
            "travel_with_kids": bool(c.get("travel_with_kids")),
            "travel_with_seniors": bool(c.get("travel_with_seniors")),
        }
        peer = (c.get("peer_traveler_hints") or "").strip()
        if peer:
            opt_dict["peer_traveler_hints"] = peer
        opts_json = json.dumps(opt_dict, ensure_ascii=False)
        response_str = chain.invoke({
            "tools": self._available_tools_for_state(current_state),
            "query": current_state.user_query,
            "today": today_str,
            "opts_json": opts_json,
        })

        print(f"--- LLM 回應的原始字串: ---\n{response_str}")

        response_str = re.sub(r'^```json\n|\n```$', '', response_str).strip()

        try:
            response_json = json.loads(response_str)
            plan = response_json.get("plan", [])

            # 驗證計劃中的工具呼叫
            validated_plan = []
            for step in plan:
                if "search_flights" in step:
                    if "departure_date=" in step:
                        date_match = re.search(r'departure_date="(\d{4}-\d{2}-\d{2})"', step)
                        if not date_match or not self.is_valid_date(date_match.group(1)):
                            print(f"--- 無效的日期格式在 {step}，跳過此步驟 ---")
                            continue
                    if "return_date=" in step and "return_date=\"None\"" not in step:
                        date_match = re.search(r'return_date="(\d{4}-\d{2}-\d{2})"', step)
                        if not date_match or not self.is_valid_date(date_match.group(1)):
                            print(f"--- 無效的回程日期格式在 {step}，跳過此步驟 ---")
                            continue
                    validated_plan.append(step)
                elif "search_hotels" in step:
                    if "checkin_date=" in step and "checkout_date=" in step:
                        checkin_match = re.search(r'checkin_date="(\d{4}-\d{2}-\d{2})"', step)
                        checkout_match = re.search(r'checkout_date="(\d{4}-\d{2}-\d{2})"', step)
                        if not checkin_match or not checkout_match or not self.is_valid_date(checkin_match.group(1)) or not self.is_valid_date(checkout_match.group(1)):
                            print(f"--- 無效的日期格式在 {step}，跳過此步驟 ---")
                            continue
                        validated_plan.append(step)
                elif "search_attractions" in step:
                    validated_plan.append(step)
                else:
                    print(f"--- 未知工具呼叫: {step}，跳過此步驟 ---")

            if self._skip_flight(current_state):
                before = len(validated_plan)
                validated_plan = strip_flight_steps(validated_plan)
                removed = before - len(validated_plan)
                if removed:
                    constraints = self._constraints(current_state)
                    if constraints.get("trip_scope") == "domestic":
                        skip_reason = "國內旅遊"
                    elif constraints.get("skip_flight") is True:
                        skip_reason = "不查機票模式"
                    else:
                        skip_reason = "推定國內旅遊"
                    print(f"--- {skip_reason}：已移除 {removed} 個 search_flights 步驟 ---")
            if self._defer_lodging(current_state) or not self._need_hotel(current_state):
                validated_plan = [s for s in validated_plan if "search_hotels" not in s]

            dest = self._extract_destination_from_query(current_state.user_query)
            topic_steps = self._build_search_topic_steps(current_state)
            if topic_steps:
                validated_plan = [s for s in validated_plan if "search_attractions" not in s]
                validated_plan.extend(topic_steps)
                print(f"--- Search Topic Expansion：改用 {len(topic_steps)} 個 search_attractions_v2 搜尋主題 ---")
            else:
                attraction_steps = [s for s in validated_plan if "search_attractions" in s]
                if len(attraction_steps) > 4:
                    kept = set(attraction_steps[:4])
                    validated_plan = [s for s in validated_plan if "search_attractions" not in s or s in kept]
                    print(f"--- 景點搜尋步驟過多：保留前 4 個 search_attractions，避免消耗過多搜尋額度 ---")

            if self._skip_flight(current_state) and not has_tool_step(validated_plan, "search_attractions") and dest:
                validated_plan.append(f'search_attractions(destination="{dest}", interest="美食")')
                validated_plan.append(f'search_attractions(destination="{dest}", interest="景點")')
                print(f"--- 國內／不查機票模式：補入 {dest} 景點與美食搜尋 ---")

            current_state.current_plan = validated_plan
            print(f"--- 成功解析並更新計劃: {validated_plan} ---")
        except json.JSONDecodeError as e:
            print(f"--- LLM 回應格式錯誤，無法解析 JSON：{e}。將使用空計劃。 ---")
            current_state.current_plan = []

        return current_state

    def _hotel_list_has_rows(self, res: Any) -> bool:
        return isinstance(res, list) and len(res) > 0
#這個function應該要用LLM重新查找而不是hard code之後再改
    def _inject_domestic_hotel_if_missing(
        self,
        current_state: PlanningState,
        execution_results: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        國內＋要查飯店時，若執行結果中沒有任何一筆有效的飯店列表，自動用目的地補查一次，
        避免因 LLM 漏叫 search_hotels 或日期鍵未寫入導致整段流程失敗。
        """
        for r in execution_results:
            if r.get("tool") != "search_hotels" or "result" not in r:
                continue
            res = r["result"]
            if isinstance(res, dict) and "error" in res:
                continue
            if self._hotel_list_has_rows(res):
                return []
        dest = self._extract_destination_from_query(current_state.user_query) or "台北"
        checkin = date.today() + timedelta(days=9)
        checkout = checkin + timedelta(days=2)
        params = {
            "destination": dest,
            "checkin_date": checkin.strftime("%Y-%m-%d"),
            "checkout_date": checkout.strftime("%Y-%m-%d"),
            "sort_by": "price",
            "sort_order": "asc",
        }
        print(f"--- 國內自動補查飯店：{params} ---")
        try:
            hotel_tool = next((t for t in self.tools if t.name == "search_hotels"), search_hotels)
            raw = hotel_tool.invoke(params)
            payload = json.loads(raw) if isinstance(raw, str) else raw
            return [{"tool": "search_hotels", "params": params, "result": payload}]
        except Exception as e:
            print(f"--- 國內自動補查飯店失敗：{e} ---")
            return []

    def execute_plan(self, current_state: PlanningState) -> PlanningState:
        return execute_plan_for_state(self, current_state)

    @staticmethod
    def _extract_title_from_activity(activity: str) -> str:
        return extract_title_from_activity(activity)

    @staticmethod
    def _extract_destination_from_query(query: str) -> str:
        return extract_destination_from_query(query)

    def _init_shared_memory(self, current_state: PlanningState, total_days: int) -> None:
        memory = current_state.shared_memory or {}
        best = current_state.final_itinerary or {}
        memory.setdefault("trip_meta", {})
        memory["trip_meta"].update({
            "destination": self._extract_destination_from_query(current_state.user_query),
            "date_range": best.get("date_range", ""),
            "total_days": total_days,
        })
        memory.setdefault("hard_constraints", [
            "避免重複景點",
            "每日活動 3-5 個，保留休息與彈性",
            "戶外活動需準備雨天備案",
            "同區塊動線優先，避免長距離折返",
        ])
        memory.setdefault("visited_pois", [])
        memory.setdefault("used_restaurants", [])
        memory.setdefault("day_summaries", {})
        memory.setdefault("warnings", [])
        c = self._constraints(current_state)
        extra = []
        if c.get("dietary_notes"):
            extra.append(f"飲食：{c['dietary_notes']}")
        if c.get("travel_with_kids"):
            extra.append("同行含兒童，避免過長步行與過晚行程")
        if c.get("travel_with_seniors"):
            extra.append("同行含長輩，動線平緩、多休息點")
        tp = c.get("transport_pref", "public")
        extra.append(f"交通偏好：{tp}")
        pace = c.get("pace", "normal")
        if pace == "relaxed":
            extra.append("節奏：輕鬆，每日活動偏少")
        elif pace == "packed":
            extra.append("節奏：緊湊，可安排較滿")
        memory["hard_constraints"] = (memory.get("hard_constraints") or []) + extra
        current_state.shared_memory = memory

    def _distance_hints_for_titles(self, titles: List[str], city: str) -> List[Dict[str, Any]]:
        if not self.enable_distance_calc:
            return []
        return summarize_day_legs(titles[:6], city) if len(titles) >= 2 else []

    def _find_abnormal_days(self, itinerary: List[Dict[str, Any]]) -> List[int]:
        return find_abnormal_days(itinerary)

    def _validate_day_plan(
        self,
        day_plan: Dict[str, Any],
        memory: Dict[str, Any],
        leg_total_km: float = 0.0,
        transport_pref: str = "public",
    ) -> List[str]:
        return validate_day_plan(day_plan, memory, leg_total_km, transport_pref)

    def _update_memory_with_day(self, day: int, day_plan: Dict[str, Any], memory: Dict[str, Any]) -> None:
        update_memory_with_day(day, day_plan, memory)

    def _plan_single_day(
        self,
        day: int,
        theme: str,
        seed_activities: List[str],
        memory: Dict[str, Any],
        current_state: PlanningState,
        precomputed_legs: Any = None,
    ) -> Dict[str, Any]:
        city = self._extract_destination_from_query(current_state.user_query)
        seed_titles = []
        for a in seed_activities:
            if isinstance(a, str):
                t = self._extract_title_from_activity(a)
                if t and len(t) > 1:
                    seed_titles.append(t)
        leg_hints = precomputed_legs
        if leg_hints is None:
            leg_hints = self._distance_hints_for_titles(seed_titles, city)
        c = self._constraints(current_state)

        dest_label = (city or "").strip() or "（請僅依 user_query 與 seed_activities 推斷，且全程同一城市）"
        prompt_template = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    """你是每日行程子 Agent。請只規劃第 {day} 天，並輸出純 JSON。

**地理（必守）**：本次行程**唯一**目的地為「{destination_city}」。當天所有景點、餐廳、商圈、交通銜接敘述都必須在該城市（或當日可往返的近郊）；**嚴禁**混入其他國家或都市的知名地標（例如未去日本卻寫淺草寺、明治神宮、新宿御苑等）。若 seed_activities 已寫出該城真實地點，請在其脈絡內改寫或補齊，**不要**整段換成別的城市。

規則：
1. 不可安排 memory.visited_pois 已出現的地點，除非使用者明確要求回訪。
2. 每天 3-5 個活動，節奏合理，避免過度移動。
3. 至少提供 1 個雨天備案（寫在 notes）。
4. 活動需具體名稱，禁止「著名景點」等模糊詞。
5. 參考 leg_distance_hints：若相鄰兩點 distance_km 很大，請勿排在相近時段或改選鄰近替代景點。
6. 參考 payload 內 transport_pref：若為 public，在兩個不同地點的活動之間插入獨立字串「（大眾運輸：…）」說明如何銜接（地鐵／巴士／步行為主）；不確定時寫「請以 Google Maps／當地 App 規劃 A→B」，勿捏造路線編號。若為 drive 則寫自駕／計程車摘要；mixed 則擇一標示。
7. 參考 payload 內 poi_opening_hours：若 seed_activities 或候選地點已有營業時間，請避開明顯未營業時段；若營業時間未知，活動或 notes 需標註「營業時間待確認」。

輸出格式：
{{
  "day": {day},
  "theme": "主題",
  "activities": ["上午 ...", "中午 ...", "下午 ..."],
  "notes": "雨天備案與提醒"
}}
只輸出 JSON。"""
                ),
                ("human", "{input_json}"),
            ]
        )
        chain = prompt_template | self.text_llm | StrOutputParser()
        payload = {
            "day": day,
            "theme": theme,
            "destination_city": dest_label,
            "user_query": (current_state.user_query or "")[:400],
            "seed_activities": seed_activities,
            "memory": memory,
            "leg_distance_hints": leg_hints,
            "poi_opening_hours": current_state.constraints.get("poi_opening_hours", {}),
            "pace": c.get("pace", "normal"),
            "transport_pref": c.get("transport_pref", "public"),
        }
        raw = chain.invoke({
            "day": day,
            "destination_city": dest_label,
            "input_json": json.dumps(payload, ensure_ascii=False),
        })
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return {"day": day, "theme": theme, "activities": seed_activities[:4], "notes": "使用保底方案"}
        try:
            data = json.loads(m.group(0))
            if not isinstance(data.get("activities"), list):
                data["activities"] = seed_activities[:4]
            data.setdefault("day", day)
            data.setdefault("theme", theme)
            data.setdefault("notes", "請再人工檢查營業時間與交通")
            return data
        except json.JSONDecodeError:
            return {"day": day, "theme": theme, "activities": seed_activities[:4], "notes": "LLM JSON 解析失敗，使用保底方案"}

    def _build_day_by_day_itinerary(self, current_state: PlanningState, base_itinerary: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not isinstance(base_itinerary, list) or not base_itinerary:
            return base_itinerary

        self._init_shared_memory(current_state, len(base_itinerary))
        memory = current_state.shared_memory
        current_state.daily_plans = {}
        final_days: List[Dict[str, Any]] = []

        city = self._extract_destination_from_query(current_state.user_query)
        tp = current_state.constraints.get("transport_pref", "public")

        for item in base_itinerary:
            day = int(item.get("day", len(final_days) + 1))
            theme = str(item.get("theme", f"Day {day}"))
            seed_activities = item.get("activities", []) if isinstance(item.get("activities", []), list) else []
            seed_titles = []
            for a in seed_activities:
                if isinstance(a, str):
                    t = self._extract_title_from_activity(a)
                    if t and len(t) > 1:
                        seed_titles.append(t)
            pre_legs = self._distance_hints_for_titles(seed_titles, city)
            pre_total_km = sum(x.get("distance_km") or 0 for x in pre_legs if x.get("ok"))

            day_plan = self._plan_single_day(day, theme, seed_activities, memory, current_state, pre_legs)

            issues = self._validate_day_plan(day_plan, memory, pre_total_km, tp)
            if issues:
                memory.setdefault("warnings", []).append({"day": day, "issues": issues})
                retry_seed = (seed_activities + [f"避免：{issue}" for issue in issues])[:6]
                day_plan = self._plan_single_day(day, theme, retry_seed, memory, current_state, pre_legs)
                retry_issues = self._validate_day_plan(day_plan, memory, pre_total_km, tp)
                if retry_issues:
                    memory.setdefault("warnings", []).append({"day": day, "retry_issues": retry_issues})

            self._update_memory_with_day(day, day_plan, memory)
            current_state.daily_plans[str(day)] = day_plan
            final_days.append({
                "day": day_plan.get("day", day),
                "theme": day_plan.get("theme", theme),
                "activities": day_plan.get("activities", seed_activities),
            })

        current_state.shared_memory = memory
        return final_days

    def _append_nightly_return_to_hotel(
        self,
        days: List[Dict[str, Any]],
        current_state: PlanningState,
    ) -> None:
        """有訂飯店時，非返程日每日結束補「返回住宿」，動線較合理。"""
        if not days or not self._need_hotel(current_state) or self._defer_lodging(current_state):
            return
        hotel = (current_state.final_itinerary or {}).get("hotel")
        if not isinstance(hotel, dict):
            return
        name = (hotel.get("name") or "").strip() or "住宿"
        n = len(days)
        for idx, day in enumerate(days):
            if not isinstance(day, dict):
                continue
            acts = day.get("activities")
            if not isinstance(acts, list) or not acts:
                continue
            last = str(acts[-1])
            theme = str(day.get("theme", ""))
            if idx == n - 1:
                tail = last + theme
                if any(
                    k in tail
                    for k in ("機場", "返程", "回程", "出境", "前往機場", "搭機", "飛返")
                ):
                    continue
            if any(
                re.search(r"返回|回住宿|回飯店|回到\s*\S{0,20}(住宿|飯店|酒店|旅店|民宿)", str(a))
                for a in acts
            ):
                continue
            if re.search(r"入住|check\s*into", last, re.I):
                continue
            day["activities"] = list(acts) + [f"晚上：返回 {name} 休息"]

    @staticmethod
    def _content_lines_to_activities(content: str) -> List[str]:
        return content_lines_to_activities(content)

    def regenerate_following_days(
        self,
        current_state: PlanningState,
        from_day: int,
        itinerary_snapshot: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        以 itinerary_snapshot 中第 1～from_day 天為定稿（已含使用者修改），
        從 from_day+1 起重新呼叫每日子 Agent，更新 shared_memory，避免重複並銜接新動線。
        """
        if not itinerary_snapshot or from_day < 1:
            return []
        by_day: Dict[int, Dict[str, Any]] = {}
        for d in itinerary_snapshot:
            try:
                dn = int(d.get("day", 0))
            except (TypeError, ValueError):
                continue
            if dn > 0:
                by_day[dn] = d
        if not by_day:
            return []
        total_days = max(by_day.keys())
        if from_day >= total_days:
            return []

        self._init_shared_memory(current_state, total_days)
        memory = current_state.shared_memory or {}
        current_state.daily_plans = dict(current_state.daily_plans or {})

        for day in range(1, from_day + 1):
            rec = by_day.get(day)
            if not rec:
                continue
            acts = self._content_lines_to_activities(str(rec.get("content", "")))
            plan = {
                "day": day,
                "theme": str(rec.get("title", f"Day {day}")),
                "activities": acts,
            }
            self._update_memory_with_day(day, plan, memory)

        city = self._extract_destination_from_query(current_state.user_query)
        tp = current_state.constraints.get("transport_pref", "public")
        regenerated: List[Dict[str, Any]] = []

        for day in range(from_day + 1, total_days + 1):
            rec = by_day.get(day)
            if not rec:
                continue
            theme = str(rec.get("title", f"Day {day}"))
            seed_activities = self._content_lines_to_activities(str(rec.get("content", "")))
            seed_titles: List[str] = []
            for a in seed_activities:
                if isinstance(a, str):
                    t = self._extract_title_from_activity(a)
                    if t and len(t) > 1:
                        seed_titles.append(t)
            pre_legs = self._distance_hints_for_titles(seed_titles, city)
            pre_total_km = sum(x.get("distance_km") or 0 for x in pre_legs if x.get("ok"))

            day_plan = self._plan_single_day(day, theme, seed_activities, memory, current_state, pre_legs)
            issues = self._validate_day_plan(day_plan, memory, pre_total_km, tp)
            if issues:
                memory.setdefault("warnings", []).append({"day": day, "issues": issues, "phase": "regenerate"})
                retry_seed = (seed_activities + [f"避免：{issue}" for issue in issues])[:6]
                day_plan = self._plan_single_day(day, theme, retry_seed, memory, current_state, pre_legs)

            self._update_memory_with_day(day, day_plan, memory)
            current_state.daily_plans[str(day)] = day_plan
            regenerated.append({
                "day": day_plan.get("day", day),
                "theme": day_plan.get("theme", theme),
                "activities": day_plan.get("activities", seed_activities),
            })

        current_state.shared_memory = memory
        return regenerated

    def regenerate_sparse_days(
        self,
        current_state: PlanningState,
        sparse_day_numbers: List[int],
        itinerary_snapshot: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        對「有效行程行數過少」的天數重新跑每日子 Agent；其餘天數先寫入 shared_memory 作為已定稿，
        用於補齊跨日調整後被清空的那一天（例如內容被挪到他日）。
        """
        if not sparse_day_numbers or not itinerary_snapshot:
            return []
        by_day: Dict[int, Dict[str, Any]] = {}
        for d in itinerary_snapshot:
            try:
                dn = int(d.get("day", 0))
            except (TypeError, ValueError):
                continue
            if dn > 0:
                by_day[dn] = d
        if not by_day:
            return []
        total_days = max(by_day.keys())
        sparse_set = {int(x) for x in sparse_day_numbers if int(x) >= 1}
        if not sparse_set:
            return []

        self._init_shared_memory(current_state, total_days)
        memory = current_state.shared_memory or {}
        current_state.daily_plans = dict(current_state.daily_plans or {})

        for day in range(1, total_days + 1):
            if day in sparse_set:
                continue
            rec = by_day.get(day)
            if not rec:
                continue
            acts = self._content_lines_to_activities(str(rec.get("content", "")))
            plan = {
                "day": day,
                "theme": str(rec.get("title", f"Day {day}")),
                "activities": acts,
            }
            self._update_memory_with_day(day, plan, memory)

        city = self._extract_destination_from_query(current_state.user_query)
        tp = current_state.constraints.get("transport_pref", "public")
        regenerated: List[Dict[str, Any]] = []

        for day in sorted(sparse_set):
            if day > total_days:
                continue
            rec = by_day.get(day) or {"day": day, "title": f"Day {day}", "content": ""}
            theme = str(rec.get("title", f"Day {day}"))
            seed_activities = self._content_lines_to_activities(str(rec.get("content", "")))
            seed_titles: List[str] = []
            for a in seed_activities:
                if isinstance(a, str):
                    t = self._extract_title_from_activity(a)
                    if t and len(t) > 1:
                        seed_titles.append(t)
            pre_legs = self._distance_hints_for_titles(seed_titles, city)
            pre_total_km = sum(x.get("distance_km") or 0 for x in pre_legs if x.get("ok"))

            day_plan = self._plan_single_day(day, theme, seed_activities, memory, current_state, pre_legs)
            issues = self._validate_day_plan(day_plan, memory, pre_total_km, tp)
            if issues:
                memory.setdefault("warnings", []).append({"day": day, "issues": issues, "phase": "sparse_regen"})
                retry_seed = (seed_activities + [f"避免：{issue}" for issue in issues])[:6]
                day_plan = self._plan_single_day(day, theme, retry_seed, memory, current_state, pre_legs)

            self._update_memory_with_day(day, day_plan, memory)
            current_state.daily_plans[str(day)] = day_plan
            regenerated.append({
                "day": day_plan.get("day", day),
                "theme": day_plan.get("theme", theme),
                "activities": day_plan.get("activities", seed_activities),
            })

        current_state.shared_memory = memory
        return regenerated

    def optimize_itinerary(self, current_state: PlanningState) -> PlanningState:
        return optimize_itinerary_for_state(self, current_state)

    def find_best_option(self, current_state: PlanningState) -> PlanningState:
        return find_best_option_for_state_v2(self, current_state)

    def build_timetable_skeleton(self, current_state: PlanningState) -> PlanningState:
        return build_timetable_skeleton_for_state(self, current_state)

    def fill_timetable_slots(self, current_state: PlanningState) -> PlanningState:
        return fill_timetable_slots_for_state(self, current_state)

    # ... (這是你原來的 optimize_itinerary 函數) ...


# if __name__ == '__main__':
#     state = PlanningState(
#         user_query="今年2025年的十二月我想去東京，幫我找最便宜的五天四夜行程，我對動漫和美食有興趣。"
#     )
#     from dotenv import load_dotenv
#
#     print("--- 執行本地測試 (main.py) ---")
#
#     load_dotenv()  # 讀取你本地的 .env 檔案
#
#     # 從環境變數讀取 API key
#     local_api_key = os.environ.get("OPENAI_API_KEY")
#     planner = PlannerAgent(api_key=local_api_key)
#     updated_state = planner.generate_initial_plan(state)
#     updated_state = planner.execute_plan(updated_state)
#     updated_state = planner.optimize_itinerary(updated_state)
#
#     # 檢視最終狀態
#     print("\n--- 最終更新後的狀態 ---")
#     print(updated_state.model_dump_json(indent=2))
if __name__ == '__main__':
    state = PlanningState(
        user_query="2026年三月我想去東京，幫我找最便宜的五天四夜行程，我對動漫和美食有興趣。"
    )
    from dotenv import load_dotenv

    print("--- 執行本地測試 (main.py) ---")

    load_dotenv()  # 讀取你本地的 .env 檔案

    # 從環境變數讀取 API key
    local_api_key = os.environ.get("OPENAI_API_KEY")
    planner = PlannerAgent(api_key=local_api_key)

    # 步驟 1: LLM 產生工具呼叫計畫
    updated_state = planner.generate_initial_plan(state)

    # 步驟 2: Python 執行工具 (呼叫 API)
    updated_state = planner.execute_plan(updated_state)

    # *** 步驟 3: (新!) Python 執行精確計算 ***
    updated_state = planner.find_best_option(updated_state)

    # 步驟 4: 建立 timetable skeleton，讓 LLM 先填 structured slots
    updated_state = planner.build_timetable_skeleton(updated_state)
    updated_state = planner.fill_timetable_slots(updated_state)

    # 步驟 5: 若 slot filling 失敗，fallback 到舊版創意行程生成
    if "creative_plan" not in updated_state.final_itinerary:
        updated_state = planner.optimize_itinerary(updated_state)

    # 檢視最終狀態
    print("\n--- 最終更新後的狀態 ---")
    # 為了方便閱讀，我們只印出 final_itinerary
    # print(updated_state.model_dump_json(indent=2))
    print(json.dumps(updated_state.final_itinerary, indent=2, ensure_ascii=False))
