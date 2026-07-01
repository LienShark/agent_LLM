import os
import json
import re
from datetime import date
from typing import List, Dict, Any

# LangChain 導入
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser

# 導入你的工具
from tools.search_flights import search_flights
from tools.search_hotel import search_hotels
from tools.search_attractions import search_attractions

# 導入你的狀態模型
from state.model import PlanningState
from main import normalize_planner_tool_name

from dotenv import load_dotenv


def find_cheapest_option(execution_results: List[Dict[str, Any]], duration_days: int = 5) -> Dict[str, Any]:
    """
    (純 Python 函式 - 確定性計算)

    這就是你要求的「Python 計算最低價」功能。
    它會分析所有搜尋結果，找出總成本最低的 (航班 + 飯店) 組合。
    這個函式 100% 準確、速度快、且免費（不需 LLM API）。
    """
    print("\n--- 步驟 4: Python 正在執行 'find_cheapest_option' (確定性計算) ---")

    # 1. 將結果按日期分組
    results_by_date = {}
    attractions_results = []

    for item in execution_results:
        if "error" in item or "result" not in item:
            continue

        tool_name = item["tool"]
        result_data = item["result"]

        if tool_name == "search_attractions":
            attractions_results.extend(result_data)
            continue

        date_key = item["params"].get("departure_date") or item["params"].get("checkin_date")
        if not date_key:
            continue

        if date_key not in results_by_date:
            results_by_date[date_key] = {"flights": None, "hotels": None}

        if tool_name == "search_flights" and result_data and "error" not in result_data:
            # 找到此日期的最低航班價格
            prices = [f.get("price") for f in result_data if isinstance(f.get("price"), (int, float))]
            if prices:
                min_price = min(prices)
                results_by_date[date_key]["flights"] = min_price
                # 儲存對應的完整航班資料
                results_by_date[date_key]["flight_data"] = next(f for f in result_data if f.get("price") == min_price)

        elif tool_name == "search_hotels" and result_data and "error" not in result_data:
            # 找到此日期的最低飯店價格 (每晚)
            prices = [h.get("price") for h in result_data if isinstance(h.get("price"), (int, float))]
            if prices:
                min_price = min(prices)
                results_by_date[date_key]["hotels"] = min_price
                # 儲存對應的完整飯店資料
                results_by_date[date_key]["hotel_data"] = next(h for h in result_data if h.get("price") == min_price)

    # 2. 計算每個日期的總成本並找出最低價
    cheapest_option = None
    min_total_cost = float('inf')

    nights = duration_days - 1  # 五天四夜 = 4 晚

    print("--- Python 正在比較不同日期的總成本... ---")
    for date, data in results_by_date.items():
        flight_price = data.get("flights")
        hotel_price_per_night = data.get("hotels")

        if flight_price is not None and hotel_price_per_night is not None:
            total_cost = flight_price + (hotel_price_per_night * nights)
            print(
                f"  > 候選: {date}, 航班: ${flight_price}, 飯店: ${hotel_price_per_night} x {nights}晚, 總價: ${total_cost}")

            if total_cost < min_total_cost:
                min_total_cost = total_cost
                # 確保 flight_data 和 hotel_data 存在
                if "flight_data" in data and "hotel_data" in data:
                    cheapest_option = {
                        "start_date": data["flight_data"].get("departure_time", " ").split(" ")[0] or date,
                        "end_date": item["params"].get("checkout_date"),  # 從原始參數獲取退房日期
                        "total_cost": total_cost,
                        "flight": data.get("flight_data"),
                        "hotel": data.get("hotel_data")
                    }

    if cheapest_option:
        cheapest_option["attractions"] = attractions_results  # 把景點加到最終選項中
        print(f"--- Python 計算完畢！最便宜的選項已找到 ---")
    else:
        print(f"--- Python 計算完畢！未找到任何有效的組合 ---")

    return cheapest_option


class PlannerAgent:
    def __init__(self, api_key: str, model_name: str = "gpt-4o"):
        self.llm = ChatOpenAI(api_key=api_key, model=model_name, temperature=0.0)

        # 工具列表：專注於「搜尋」
        self.tools = [
            search_flights,
            search_hotels,
            search_attractions
        ]

        # 綁定工具到 LLM
        #self.llm = self.llm.bind_tools(self.tools)

        self.available_tools = """
        - search_flights(departure_city: str, destination_city: str, departure_date: str, return_date: str = None): 搜尋航班。支援目的地：東京、大阪、沖繩、福岡、札幌、名古屋、首爾、香港、新加坡、曼谷、釜山等。日期 YYYY-MM-DD。
        - search_hotels(destination: str, checkin_date: str, checkout_date: str, sort_by: str = 'price', sort_order: str = 'asc'): 搜尋飯店。destination 同上。
        - search_attractions(destination: str, interest: str): 搜尋該目的地的興趣景點。interest 由你依目的地與使用者喜好決定，例如：動漫、美食、古蹟、購物、自然、親子、夜景、寺廟、海灘、韓劇、咖啡廳 等，可依需求產生多個 search_attractions（不同 interest）。
        """

    def generate_initial_plan(self, current_state: PlanningState) -> PlanningState:
        """
        步驟 1: LLM 生成「搜尋計劃」
        """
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
                    4. 對於每個日期範圍，生成 search_flights 和 search_hotels 工具呼叫，確保 departure_date 等於 checkin_date，return_date 等於 checkout_date。
                    5. 為興趣生成 search_attractions 工具呼叫；可依目的地與使用者描述自動選擇多種 interest（例如東京用動漫、美食，首爾用韓劇、美食）。
                    6. 支援目的地包含：東京、大阪、沖繩、福岡、札幌、名古屋、首爾、香港、新加坡、曼谷、釜山等；請依使用者說的「想去哪裡」使用對應城市名稱。
                    7. 確保計劃中的工具呼叫語法正確，例如：search_flights(departure_city="台北", destination_city="東京", departure_date="2025-09-01", return_date="2025-09-05")。
                    8. 你的回答必須是純 JSON 格式，不包含任何額外的文字或 Markdown 標記（例如 ```json 或 ```）。

                    JSON 格式必須是：
                    {{
                        "plan": ["工具呼叫1", "工具呼叫2", ...]
                    }}

                    **今日日期**：{today}。請依此判斷「今日之後」與「該月是否已過」；例如若今日為 2026-03-15，則「今年三月」必須使用 2026-03-xx，不可使用 2024 或 2025 年的三月。
                    """,
                ),
                ("human", "這是我的請求：{query}"),
            ]
        )
        chain = prompt_template | self.llm | StrOutputParser()
        print("--- 步驟 1: LLM 正在呼叫 'generate_initial_plan' (規劃任務) ---")
        today_str = date.today().isoformat()
        response_str = chain.invoke({
            "tools": self.available_tools,
            "query": current_state.user_query,
            "today": today_str,
        })

        try:
            # 使用更強大的 JSON 提取
            json_match = re.search(r'\{.*\}', response_str, re.DOTALL)
            response_json = json.loads(json_match.group(0))
            plan = response_json.get("plan", [])

            # 過濾掉非搜尋工具的錯誤步驟
            valid_plan = [step for step in plan if any(tool.name in step for tool in self.tools)]
            current_state.current_plan = valid_plan
            print(f"--- 成功生成搜尋計劃: {valid_plan} ---")

        except Exception as e:
            print(f"--- 規劃 JSON 解析失敗: {e} ---")
            print(f"--- 原始回應: {response_str} ---")
            current_state.current_plan = []

        return current_state

    def execute_plan(self, current_state: PlanningState) -> PlanningState:
        """
        步驟 2: Python 執行「搜尋計劃」
        """
        print("\n--- 步驟 2: Python 正在執行 'execute_plan' (工具呼叫) ---")
        execution_results = []
        for step in current_state.current_plan:
            print(f"  > 執行: {step}")
            try:
                tool_name = normalize_planner_tool_name(step.split("(")[0])
                tool = next((t for t in self.tools if t.name == tool_name), None)
                if not tool:
                    print(f"    ! 警告: 找不到工具 {tool_name}，跳過")
                    continue

                # 改用更強大的正則表達式來解析參數
                param_str = step[step.find("(") + 1:step.rfind(")")]
                params = {}
                # 這個正則表達式能正確處理引號內的逗號
                for param in re.split(r',\s*(?=(?:[^"]*"[^"]*")*[^"]*$)', param_str):
                    if "=" in param:
                        key, value = param.split("=", 1)
                        key = key.strip()
                        value = value.strip('"')  # 去除前後引號
                        if value == "None":
                            value = None
                        params[key] = value

                result = tool.invoke(params)
                execution_results.append({"tool": tool_name, "params": params,
                                          "result": json.loads(result) if isinstance(result, str) else result})
                print(f"    ... {tool_name} 執行完畢")
            except Exception as e:
                print(f"    ! 錯誤: 執行 {step} 失敗: {str(e)} ---")
                execution_results.append({"tool": tool_name, "params": params, "error": str(e)})

        current_state.execution_history = execution_results
        return current_state

    def generate_final_itinerary(self, current_state: PlanningState, best_option: Dict[str, Any]) -> PlanningState:
        """
        步驟 3: LLM 只負責「排行程」 (主觀創意)
        """
        print("\n--- 步驟 5: LLM 正在執行 'generate_final_itinerary' (主觀創意) ---")

        # 從 best_option 中提取所需資訊，以簡化傳遞給 Prompt 的內容
        try:
            flight_info = best_option['flight']
            hotel_info = best_option['hotel']
            attractions_list = best_option['attractions']
            cost_info = {
                "start_date": best_option['start_date'],
                "end_date": best_option['end_date'],
                "total_cost": best_option['total_cost']
            }
        except KeyError as e:
            print(f"--- 錯誤: 'best_option' 缺少關鍵資料: {e} ---")
            current_state.final_itinerary = {"error": f"最佳選項資料不完整: {e}"}
            return current_state

        prompt_template = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    """你是一位頂級的東京行程規劃師。你的任務是**只根據**我提供給你的「最佳航班」、「最佳飯店」和「景點清單」，來生成一個詳細、吸引人的五天四夜行程。

                    **你的嚴格限制**：
                    1.  你**不准**做任何計算或選擇。你**必須**使用我提供的航班和飯店。
                    2.  你的工作是發揮創意，將「景點」和我提供的「航班/飯店」資訊整合成一個**合理、吸引人**的每日行程。
                    3.  行程應該看起來很合理（例如：第一天是下午抵達，活動就該安排在傍晚）。
                    4.  從景點清單中挑選適合的動漫和美食景點。
                    5.  你的回答必須是純 JSON 格式，不包含任何額外的文字或 Markdown 標記。

                    JSON 格式必須是：
                    {{
                        "best_option_summary": {cost_info_json},
                        "final_flight": {flight_info_json},
                        "final_hotel": {hotel_info_json},
                        "itinerary": [
                            {{"day": 1, "theme": "抵達與初探", "activities": ["下午: 抵達東京 (航班 {flight_number})", "傍晚: 飯店 Check-in ({hotel_name})", "晚上: [從景點列表中選一個鄰近的美食]"]}},
                            {{"day": 2, "theme": "動漫主題日", "activities": ["[從景點列表中選 2-3 個動漫相關，例如秋葉原]"]}},
                            {{"day": 3, "theme": "美食與文化", "activities": ["[從景點列表中選 2-3 個美食相關，例如築地市場]"]}},
                            {{"day": 4, "theme": "深度探索", "activities": ["[從景點列表中選 2-3 個其他景點]"]}},
                            {{"day": 5, "theme": "回程", "activities": ["上午: 最後採買", "中午: 前往機場", "下午: 搭乘航班返家"]}}
                        ]
                    }}
                    """
                ),
                (
                    "human",
                    "這是 Python 計算出的最佳選項成本: {cost_info_json}\n"
                    "這是最佳航班: {flight_info_json}\n"
                    "這是最佳飯店: {hotel_info_json}\n"
                    "這是景點清單: {attractions_json}\n"
                    "請生成最終行程。"
                ),
            ]
        )

        chain = prompt_template | self.llm | StrOutputParser()

        cost_info_json = json.dumps(cost_info, ensure_ascii=False)
        flight_info_json = json.dumps(flight_info, ensure_ascii=False)
        hotel_info_json = json.dumps(hotel_info, ensure_ascii=False)

        response_str = chain.invoke({
            "cost_info_json": cost_info_json,
            "flight_info_json": flight_info_json,
            "hotel_info_json": hotel_info_json,
            "attractions_json": json.dumps(attractions_list, ensure_ascii=False),
            # 為了讓 system prompt 能讀取，我們也把 flight 和 hotel 的具體名稱傳入
            "flight_number": flight_info.get("flight_number", "N/A"),
            "hotel_name": hotel_info.get("name", "N/A")
        })

        print(f"--- LLM 行程規劃回應 (原始): ---\n{response_str}")

        try:
            # 使用更強大的 JSON 提取
            json_match = re.search(r'\{.*\}', response_str, re.DOTALL)
            final_itinerary = json.loads(json_match.group(0))
            current_state.final_itinerary = final_itinerary
            print(f"--- 成功生成最終行程 (Level 3) ---")
        except Exception as e:
            print(f"--- LLM 行程 JSON 解析失敗: {e} ---")
            current_state.final_itinerary = {"error": "無法解析行程優化結果"}

        return current_state


# --- 主執行流程 (Hybrid Architecture) ---
if __name__ == '__main__':
    print("--- 執行 Level 3 (混合架構) 測試 ---")

    load_dotenv()
    local_api_key = os.environ.get("OPENAI_API_KEY")

    if not local_api_key:
        print("請先在 .env 檔案中設定 OPENAI_API_KEY")
    else:
        # 你的原始查詢
        state = PlanningState(
            user_query="今年2026年的二月我想去東京，幫我找最便宜的五天四夜行程，我對動漫和美食有興趣。"
        )

        # 1. 初始化 Agent
        planner = PlannerAgent(api_key=local_api_key)

        # 步驟 1: LLM 生成「搜尋計劃」
        state = planner.generate_initial_plan(state)

        # 步驟 2: Python 執行「搜尋計劃」
        state = planner.execute_plan(state)

        # 步驟 3: Python「計算」最佳選項
        # 這裡不再是 LLM，而是我們的新函式
        best_option = find_cheapest_option(state.execution_history, duration_days=5)

        if best_option:
            # 步驟 4: LLM 只負責「排行程」
            state = planner.generate_final_itinerary(state, best_option)
        else:
            print("--- 錯誤：Python 未能找到任何有效的航班/飯店組合 ---")
            state.final_itinerary = {"error": "未能找到任何有效的航班/飯店組合"}

        # 步驟 5: 檢視最終行程
        print("\n\n--- 最終更新後的狀態 (Level 3 混合架構) ---")
        final_dict = state.model_dump()

        # 2. 使用 json 函式庫來 dump 字串，並正確設定 ensure_ascii=False
        final_json_output = json.dumps(
            final_dict,
            indent=2,
            ensure_ascii=False
        )

        print(final_json_output)