import json
import re
from typing import Any, Dict, List

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from state.model import PlanningState


def _shorten(value: Any, limit: int = 120) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def _format_hours_for_prompt(hours: Any) -> str:
    if not hours:
        return ""
    if isinstance(hours, str):
        return _shorten(hours, 180)
    if isinstance(hours, list):
        return _shorten("；".join(str(item).strip() for item in hours if str(item).strip()), 220)
    if isinstance(hours, dict):
        rows = []
        for key, value in list(hours.items())[:7]:
            rows.append(f"{key}: {value}")
        return _shorten("；".join(rows), 240)
    return _shorten(hours, 180)


def _format_spot_for_prompt(spot: Dict[str, Any]) -> str:
    title = _shorten(spot.get("title") or "未命名地點", 80)
    snippet = _shorten(spot.get("snippet") or "", 100)
    details = []
    if spot.get("address"):
        details.append(f"地址: {_shorten(spot.get('address'), 80)}")
    if spot.get("rating"):
        details.append(f"評分: {spot.get('rating')}")
    if spot.get("open_state"):
        details.append(f"即時狀態: {_shorten(spot.get('open_state'), 60)}")
    hours = _format_hours_for_prompt(spot.get("hours") or spot.get("opening_hours"))
    if hours:
        details.append(f"營業時間: {hours}")
    elif spot.get("opening_hours_note"):
        details.append(_shorten(spot.get("opening_hours_note"), 80))
    else:
        details.append("營業時間: 未提供，安排前需確認")

    info = "｜".join([x for x in [title, snippet, "；".join(details)] if x])
    return info


def _spot_hours_label(spot: Dict[str, Any]) -> str:
    hours = _format_hours_for_prompt(spot.get("hours") or spot.get("opening_hours"))
    if hours:
        return f"營業時間：{hours}"
    if spot.get("opening_hours_note"):
        return _shorten(spot.get("opening_hours_note"), 80)
    return "營業時間待確認"


def _build_opening_hours_catalog(spots: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    catalog: Dict[str, Dict[str, Any]] = {}
    for spot in spots:
        title = str(spot.get("title") or "").strip()
        if not title or title in catalog:
            continue
        catalog[title] = {
            "hours": spot.get("hours") or spot.get("opening_hours"),
            "open_state": spot.get("open_state"),
            "address": spot.get("address"),
            "source": spot.get("source"),
        }
    return catalog


_CN_NUM = {
    "一": 1,
    "二": 2,
    "兩": 2,
    "俩": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


def _parse_number_token(token: str) -> int:
    token = (token or "").strip()
    if not token:
        return 0
    if token.isdigit():
        return int(token)
    if token == "十":
        return 10
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_NUM.get(token, 0)


def _infer_trip_days(current_state: PlanningState, default: int = 5) -> int:
    constraints = current_state.constraints or {}
    for key in ("duration_days", "trip_days", "total_days", "num_days", "days"):
        value = constraints.get(key)
        if isinstance(value, int) and value > 0:
            return max(1, min(value, 14))

    query = current_state.user_query or ""
    patterns = [
        r"(\d+)\s*天(?:\s*(\d+)\s*夜)?",
        r"([一二兩俩三四五六七八九十]+)\s*天(?:\s*([一二兩俩三四五六七八九十]+)\s*夜)?",
        r"(\d+)\s*[dD]\s*(\d+)\s*[nN]",
    ]
    for pattern in patterns:
        m = re.search(pattern, query)
        if not m:
            continue
        days = _parse_number_token(m.group(1))
        if days > 0:
            return max(1, min(days, 14))

    night_patterns = [
        r"(\d+)\s*夜",
        r"([一二兩俩三四五六七八九十]+)\s*夜",
    ]
    for pattern in night_patterns:
        m = re.search(pattern, query)
        if not m:
            continue
        nights = _parse_number_token(m.group(1))
        if nights > 0:
            return max(1, min(nights + 1, 14))

    return default


def _requested_interests_from_plan(current_state: PlanningState) -> List[str]:
    interests: List[str] = []
    for step in current_state.current_plan or []:
        m = re.search(r'interest="([^"]+)"', str(step))
        if not m:
            continue
        interest = m.group(1).strip()
        if interest and interest not in interests:
            interests.append(interest)
    return interests


def _search_errors_from_history(current_state: PlanningState) -> List[str]:
    errors: List[str] = []
    for item in current_state.execution_history or []:
        result = item.get("result")
        err = item.get("error")
        if isinstance(result, dict) and result.get("error"):
            err = result.get("error")
        if err:
            label = item.get("tool") or "tool"
            params = item.get("params") or {}
            interest = params.get("interest")
            prefix = f"{label}"
            if interest:
                prefix += f"({interest})"
            msg = f"{prefix}: {err}"
            if msg not in errors:
                errors.append(msg)
    return errors[:8]


def _coerce_itinerary_length(itinerary: Any, total_days: int) -> List[Dict[str, Any]]:
    if not isinstance(itinerary, list):
        return []
    days = [item for item in itinerary if isinstance(item, dict)]
    days = days[:max(1, total_days)]
    for idx, item in enumerate(days, start=1):
        item["day"] = idx
        if not isinstance(item.get("activities"), list):
            item["activities"] = []
        item.setdefault("theme", f"Day {idx}")
    return days


def _generic_activity_from_interests(interests: List[str], when: str, fallback: str) -> str:
    if interests:
        return f"{when}：依「{'、'.join(interests[:3])}」偏好安排具體地點（搜尋額度不足，店名與營業時間待確認）"
    return fallback


def optimize_itinerary_for_state(agent: Any, current_state: PlanningState) -> PlanningState:
    """
    (這是修改後的函數)
    使用 LLM 分析「已被 Python 選出的最佳選項」，並發揮創意生成最終行程。
    LLM 不再需要計算成本，專注於創意和總結。
    """
    print("\n--- LLM 正在分析最佳選項並發揮創意... ---")
    
    # 檢查 Python 計算步驟是否成功
    if "error" in current_state.final_itinerary:
        print(f"--- 由於計算錯誤，跳過創意優化: {current_state.final_itinerary['error']} ---")
        # 狀態已經包含錯誤，直接回傳
        return current_state
    
    # 提取景點資訊：從「所有目的地」的搜尋結果收集（不只東京，含首爾等）
    anime_spots = []  # 主題景點（動漫／韓劇／古蹟等）
    food_spots = []
    for key, results in current_state.search_results.items():
        if re.match(r"\d{4}-\d{2}-\d{2}", key):
            continue
        for res in results:
            if res.get("tool") != "search_attractions" or "result" not in res:
                continue
            interest = (res.get("params") or {}).get("interest") or ""
            raw_result = res["result"]
            if isinstance(raw_result, dict) and raw_result.get("error"):
                continue
            if not isinstance(raw_result, list):
                continue
            for spot in raw_result:
                if not isinstance(spot, dict):
                    continue
                if interest == "美食":
                    food_spots.append(spot)
                else:
                    anime_spots.append(spot)
    
    # 準備傳給 LLM 的資料（保留原始 dict 供保底行程寫出具體名稱）
    primary_dest = agent._extract_destination_from_query(current_state.user_query)
    best_option_details = dict(current_state.final_itinerary or {})
    if agent._defer_lodging(current_state):
        best_option_details["hotel"] = None
        best_option_details["hotel_options"] = []
        best_option_details["hotel_segments"] = []
        best_option_details["lodging_mode"] = "draft"
        best_option_details["lodging_summary"] = "行程定稿後再規劃住宿"

    all_spots = anime_spots + food_spots
    current_state.constraints["poi_opening_hours"] = _build_opening_hours_catalog(all_spots)

    total_days = _infer_trip_days(current_state)
    input_data = {
        "user_query": current_state.user_query,
        "primary_destination": primary_dest or None,
        "best_option_details": best_option_details,
        "cost_analysis_summary": current_state.constraints.get("cost_analysis", []),
        "anime_spots": [_format_spot_for_prompt(spot) for spot in anime_spots[:10]],
        "food_spots": [_format_spot_for_prompt(spot) for spot in food_spots[:10]],
        "requested_interests": _requested_interests_from_plan(current_state),
        "search_errors": _search_errors_from_history(current_state),
        "opening_hours_policy": "若景點或餐廳資料含營業時間，安排時段必須避開明顯未營業時間；若營業時間未知，請在活動或 tips 標註「營業時間待確認」。",
        "trip_options": {
            "total_days": total_days,
            "trip_scope": current_state.constraints.get("trip_scope", "international"),
            "skip_flight": agent._skip_flight(current_state),
            "need_hotel": agent._need_hotel(current_state),
            "defer_lodging": agent._defer_lodging(current_state),
            "transport_pref": current_state.constraints.get("transport_pref", "public"),
            "pace": current_state.constraints.get("pace", "normal"),
            "dietary_notes": current_state.constraints.get("dietary_notes") or "",
            "travel_with_kids": bool(current_state.constraints.get("travel_with_kids")),
            "travel_with_seniors": bool(current_state.constraints.get("travel_with_seniors")),
        },
    }
    theme_spots_raw = anime_spots[:8]
    food_spots_raw = food_spots[:8]
    
    # --- ***【錯誤修正】*** ---
    # 1. 將 "human" 訊息改為 placeholder "{input_json}"
    # 2. 將 system prompt 中所有範例的 {var} 改為 {{var}} 來跳脫
    prompt_template = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                """你是一位頂級的旅遊行程規劃師，風格風趣且貼心。
    
                **目的地（必守）**：請以 input_json 的 **primary_destination**（若有）與 **user_query** 判定「使用者要去的那一座城市／地區」。**全程每一日**的景點與餐廳都必須在該目的地，**嚴禁**混入其他國家或都市的知名地標（例如使用者要去新加坡卻寫東京淺草寺、明治神宮等）。若 primary_destination 為 null，僅能依 user_query 與景點清單推斷，且仍須全程一致、不可中途換城市。
    
                你的任務不是計算價格（Python 已算好），而是把「搜尋到的景點與美食」排成具體、可執行的每日行程。
    
                **你的輸入資料包含：**
                1.  user_query：使用者的需求與興趣。
                2.  primary_destination：由程式從 user_query 解析出的主目的地（中文城市名，可能為 null）。
                3.  best_option_details：最佳航班與飯店。
                4.  anime_spots：主題景點列表（每筆可能包含標題、說明、地址、評分、營業時間）。
                5.  food_spots：美食／餐廳列表（每筆可能包含標題、說明、地址、評分、營業時間）。
                6.  trip_options：含 skip_flight、need_hotel、defer_lodging、交通與節奏等。若 skip_flight 為 true，**不要**寫搭飛機抵達／前往機場；若 need_hotel 為 false 或 defer_lodging 為 true，**不要**寫入住飯店、返回飯店、飯店名稱或以住宿地點作為動線中心。國內行程以高鐵／開車／當地交通描述為主。
                7.  requested_interests：使用者明確提到或 planner 搜尋過的興趣詞。
                8.  search_errors：若工具搜尋失敗（例如搜尋額度用完），請仍依 user_query 與 requested_interests 產生「可討論、可修改」的具體初稿，不要輸出空白或只有保底句。
    
                **重要：行程必須「具體到可執行」**
                - itinerary 陣列長度必須**剛好等於 trip_options.total_days**。例如使用者說三天兩夜，請只輸出 Day 1～Day 3，禁止輸出 Day 4 或 Day 5。
                - 每一天的 activities 必須寫出「具體名稱」：景點名、店名、菜色；請**優先**直接從 anime_spots / food_spots 的「標題」或「說明」擷取真實名稱，寫進對應的 day，並可加上時段（例如 上午 09:00、中午 12:00）。
                - 禁止只寫「當地著名」「人氣餐廳」「知名景點」「安排市場巡禮」等含糊用語。
                - 若 anime_spots 與 food_spots 皆為空，代表工具目前沒有可用資料；請改用 user_query 與 requested_interests 產生具體初稿，並在 tips 註明「外部搜尋失敗，營業時間需再確認」。不要只寫「依搜尋結果安排」。
                - **營業時間（必守）**：若景點或餐廳資料有「營業時間」或「即時狀態」，安排的時段必須避開明顯未營業時間。例如只在晚上營業的夜市不要排上午，只營業到中午的餐廳不要排晚餐。
                - 若某店家或景點的營業時間未知，仍可安排，但該活動字串或 tips 必須標註「營業時間待確認」；不要假裝已確認營業。
                - 餐廳時段要合理：早餐/上午、午餐、中午、下午茶、晚餐、宵夜要依營業時間與店型調整。
                - 若 trip_options.defer_lodging 為 true：這是「先排行程、後訂住宿」模式，請完全不要安排入住飯店、返回飯店或以某住宿區域收尾；每天可自然停在最後一個景點／餐廳，或寫「晚上：市區自由活動後休息」這類不指定住宿地點的語句。
                - 若 trip_options.need_hotel 為 true 且 defer_lodging 為 false：除「伴手禮與返程／前往機場」那天外，每天最後一項應回到當晚住宿點（可寫「晚上：返回飯店名稱休息」）；後端也會自動補上，但請你仍寫出具體景點名以利距離估算。
    
                **景點之間的移動（依 trip_options.transport_pref，務必寫進 activities）：**
                - `public`（大眾運輸）：當天內**每兩個不同地點的活動之間**，請插入一條**獨立字串**作為交通說明，放在「上一個景點／餐廳」與「下一個景點／餐廳」之間。格式範例：「（大眾運輸：地鐵／電車由 OO 往 △△，約 N 分；若不確定路線請以 Google Maps 或當地官方 App 為準）」或「（大眾運輸：市區巴士／觀光巴士至××，約 N 分）」。**不要捏造不存在的路線編號或月台**；不確定時寫保守建議即可。
                - `drive`（自駕）：在需移動時寫「（自駕／租車：約 N 分，可參考快速路名）」等簡短說明。
                - `mixed`（混合）：每一段標明建議「大眾運輸」或「自駕／計程車」擇一即可。
                - 國內行程同樣適用（高鐵、台鐵、客運、捷運等）。抵達日從機場／車站到飯店、返程日到機場，也請各寫一行交通建議（若 skip_flight 則依高鐵／客運等）。
    
                **輸出格式：** 純 JSON，不含 Markdown。
                {{
                    "title": "為你量身打造的行程！",
                    "summary": "（一兩句總結，含總價與目的地）",
                    "chosen_option": {{ "date_range": "...", "total_cost": 12345, "flight": "具體航班或未查機票", "hotel": null 或 "具體飯店名（僅 defer_lodging=false 時）" }},
                    "itinerary": [
                        {{"day": 1, "theme": "抵達與初探", "activities": ["抵達目的地", "晚上：具體景點或餐廳名"]}},
                        {{"day": 2, "theme": "主題日", "activities": ["上午 09:00 具體景點A", "中午 12:00 具體餐廳B", "下午 14:00 具體景點C"]}},
                        {{"day": 3, "theme": "美食與返程", "activities": ["上午/中午/晚上 依總天數安排；若這是最後一天需包含返程"]}}
                    ],
                    "tips": "（具體提醒；若有營業時間未知的點，請提醒需再確認）",
                    "opening_hours_warnings": ["若有營業時間未知或可能衝突的活動，列在這裡；沒有則回傳空陣列"]
                }}
                """
            ),
            # 1. (修正) 這裡使用 placeholder
            ("human", "{input_json}"),
        ]
    )
    # --- ***【修正結束】*** ---
    
    text_llm = getattr(agent, "text_llm", agent.llm)
    chain = prompt_template | text_llm | StrOutputParser()
    
    # 2. (修正) 將 input_data 透過 'input_json' 傳入 invoke
    response_str = chain.invoke({
        "input_json": json.dumps(input_data, ensure_ascii=False)
    })
    
    print(f"--- LLM 創意行程回應 (原始): ---\n{response_str}")
    
    # --- 使用你強大的 JSON 提取方法 ---
    json_match = re.search(r'\{.*\}', response_str, re.DOTALL)
    
    if not json_match:
        # LLM 沒有照格式回傳；用 Python 依「實際景點/美食名稱」產生保底行程（具體店名、景點名）
        print(f"--- LLM 回應中找不到 JSON 區塊，改用 Python 產生保底行程（具體名稱）---")
        best = current_state.final_itinerary or {}
        date_range = best.get("date_range", "")
        fallback_itinerary = []
        requested_interests = _requested_interests_from_plan(current_state)
        food_interests = [
            x for x in requested_interests
            if any(k in x for k in ("美食", "餐", "食", "壽喜燒", "燒肉", "咖啡", "甜點", "夜市"))
        ]
        theme_interests = [x for x in requested_interests if x not in food_interests]
    
        def _named_activities(spots, time_labels):
            """用搜尋結果的 title 產出「時段 + 具體名稱」的活動列。"""
            out = []
            for i, spot in enumerate(spots):
                if i >= len(time_labels):
                    break
                title = (spot.get("title") or "").strip()
                if not title:
                    continue
                snip = (spot.get("snippet") or "")[:40]
                hours_note = _spot_hours_label(spot)
                if snip:
                    out.append(f"{time_labels[i]} {title}（{snip}；{hours_note}）")
                else:
                    out.append(f"{time_labels[i]} {title}（{hours_note}）")
            return out
    
        day1_acts = []
        if best.get("flight") and not agent._skip_flight(current_state):
            fn = best["flight"].get("flight_number") or "航班"
            day1_acts.append(f"搭乘 {fn} 抵達目的地")
        elif agent._skip_flight(current_state):
            day1_acts.append("出發／抵達當地（依你選擇的交通方式）")
        if best.get("hotel") and agent._need_hotel(current_state) and not agent._defer_lodging(current_state):
            day1_acts.append(f"入住 {best['hotel'].get('name', '飯店')}")
        if food_spots_raw:
            t = (food_spots_raw[0].get("title") or "").strip()
            if t:
                day1_acts.append(f"晚餐：{t}")
            else:
                day1_acts.append("晚上：周邊散步與晚餐")
        else:
            day1_acts.append(_generic_activity_from_interests(food_interests, "晚上", "晚上：周邊散步與晚餐（營業時間待確認）"))
    
        fallback_itinerary.append({"day": 1, "theme": "抵達與初探", "activities": day1_acts})

        if total_days >= 2:
            theme_acts = _named_activities(
                theme_spots_raw,
                ["上午 09:00", "中午 12:00", "下午 14:00", "傍晚 17:00"],
            )
            fallback_itinerary.append({
                "day": 2,
                "theme": "主題景點日",
                "activities": theme_acts if theme_acts else [
                    _generic_activity_from_interests(
                        theme_interests,
                        "上午",
                        "上午：安排主題景點或私房景點（外部搜尋失敗，地點與營業時間待確認）",
                    ),
                    _generic_activity_from_interests(
                        food_interests,
                        "中午",
                        "中午：安排在地午餐（外部搜尋失敗，店名與營業時間待確認）",
                    ),
                    "下午：依使用者偏好補一個可討論的景點或商圈",
                ],
            })

        food_acts = _named_activities(
            food_spots_raw,
            ["早餐/上午", "午餐 12:00", "下午茶", "晚餐 18:00"],
        )

        if total_days >= 4:
            fallback_itinerary.append({
                "day": 3,
                "theme": "在地美食探索",
                "activities": food_acts if food_acts else [
                    _generic_activity_from_interests(
                        food_interests,
                        "午餐、晚餐",
                        "午餐、晚餐：安排人氣餐廳（外部搜尋失敗，店名與營業時間待確認）",
                    )
                ],
            })
    
        already_used = set()
        for a in (locals().get("theme_acts", []) + food_acts):
            parts = a.split(None, 2)
            if len(parts) >= 3:
                already_used.add(parts[2].split("（")[0].strip())
        extra = []
        for s in theme_spots_raw[4:6] + food_spots_raw[4:6]:
            title = (s.get("title") or "").strip()
            if title and title not in already_used:
                extra.append(title)
                already_used.add(title)
        for day_num in range(4, total_days):
            day_acts = extra[:3] if extra else [
                _generic_activity_from_interests(
                    theme_interests + food_interests,
                    "上午/下午",
                    "可安排未排入的景點、餐廳或商圈（營業時間待確認）",
                )
            ]
            fallback_itinerary.append({"day": day_num, "theme": "深度探索與購物", "activities": day_acts})

        final_day = total_days
        final_acts = []
        if total_days == 1:
            final_acts = fallback_itinerary[0]["activities"]
        elif total_days == 2:
            final_acts = fallback_itinerary[-1]["activities"]
            final_acts.append("下午/晚上：整理行李並返程")
        elif total_days == 3:
            if food_acts:
                final_acts.extend(food_acts[:3])
            else:
                final_acts.append(_generic_activity_from_interests(
                    food_interests,
                    "早午餐/午餐",
                    "早午餐/午餐：安排在地美食（外部搜尋失敗，店名與營業時間待確認）",
                ))
            final_acts.append("下午/晚上：採買伴手禮後返程")
            fallback_itinerary.append({"day": final_day, "theme": "美食與返程", "activities": final_acts})
        elif total_days >= 4:
            day5_acts = []
            for s in food_spots_raw:
                title = (s.get("title") or "").strip()
                if title and ("市場" in title or "伴手" in title or "美食" in title):
                    day5_acts.append(f"上午：{title} 採買伴手禮")
                    break
            if not day5_acts:
                day5_acts.append("上午：市區採買伴手禮（營業時間待確認）")
            day5_acts.append("之後準備返程")
            fallback_itinerary.append({"day": final_day, "theme": "伴手禮與返程", "activities": day5_acts})

        fallback_itinerary = fallback_itinerary[:total_days]
        for idx, item in enumerate(fallback_itinerary, start=1):
            item["day"] = idx

        creative_itinerary = {
            "title": f"為你量身打造的 {total_days} 天行程（自動產生）",
            "summary": f"根據目前找到的最佳航班、飯店與景點，為你安排了 {date_range or f'{total_days} 天'} 的保底行程。",
            "chosen_option": {
                "date_range": date_range,
                "total_cost": best.get("total_cost"),
                "flight": best.get("flight"),
                "hotel": best.get("hotel"),
            },
            "itinerary": fallback_itinerary,
            "tips": "外部搜尋失敗或資料不足時，這是一份可討論的初稿；店名、營業時間與交通請在後續討論中確認。",
        }
        # 先一次產生完整行程；僅對異常天數再逐日補排（降 API 次數）
        base_it = _coerce_itinerary_length(creative_itinerary.get("itinerary", []), total_days)
        abnormal_days = agent._find_abnormal_days(base_it)
        if abnormal_days:
            snap = []
            for d in base_it:
                acts = d.get("activities", []) if isinstance(d.get("activities", []), list) else []
                snap.append({
                    "day": int(d.get("day", 0)),
                    "title": str(d.get("theme", "")),
                    "content": "\n".join(str(x).strip() for x in acts if str(x).strip()),
                })
            regen = agent.regenerate_sparse_days(current_state, abnormal_days, snap)
            if regen:
                by_day = {int(x.get("day", 0)): x for x in base_it if isinstance(x, dict)}
                for r in regen:
                    dn = int(r.get("day", 0))
                    if dn <= 0:
                        continue
                    by_day[dn] = {
                        "day": dn,
                        "theme": r.get("theme", by_day.get(dn, {}).get("theme", f"Day {dn}")),
                        "activities": r.get("activities", by_day.get(dn, {}).get("activities", [])),
                    }
                base_it = [by_day[k] for k in sorted(by_day.keys())]
        creative_itinerary["itinerary"] = base_it
        agent._append_nightly_return_to_hotel(creative_itinerary["itinerary"], current_state)
        if current_state.shared_memory.get("warnings"):
            creative_itinerary["validation_warnings"] = current_state.shared_memory.get("warnings")
    
        current_state.final_itinerary["creative_plan"] = creative_itinerary
        current_state.global_score = current_state.final_itinerary.get("total_cost")
        return current_state
    
    response_str = json_match.group(0)
    # --- JSON 提取結束 ---
    
    try:
        # 將 LLM 的創意行程 (JSON) 與 Python 的計算結果 (Dict) 合併
        creative_itinerary = json.loads(response_str)
        base_it = _coerce_itinerary_length(creative_itinerary.get("itinerary", []), total_days)
        abnormal_days = agent._find_abnormal_days(base_it)
        if abnormal_days:
            snap = []
            for d in base_it:
                acts = d.get("activities", []) if isinstance(d.get("activities", []), list) else []
                snap.append({
                    "day": int(d.get("day", 0)),
                    "title": str(d.get("theme", "")),
                    "content": "\n".join(str(x).strip() for x in acts if str(x).strip()),
                })
            regen = agent.regenerate_sparse_days(current_state, abnormal_days, snap)
            if regen:
                by_day = {int(x.get("day", 0)): x for x in base_it if isinstance(x, dict)}
                for r in regen:
                    dn = int(r.get("day", 0))
                    if dn <= 0:
                        continue
                    by_day[dn] = {
                        "day": dn,
                        "theme": r.get("theme", by_day.get(dn, {}).get("theme", f"Day {dn}")),
                        "activities": r.get("activities", by_day.get(dn, {}).get("activities", [])),
                    }
                base_it = [by_day[k] for k in sorted(by_day.keys())]
        creative_itinerary["itinerary"] = base_it
        agent._append_nightly_return_to_hotel(creative_itinerary["itinerary"], current_state)
        if current_state.shared_memory.get("warnings"):
            creative_itinerary["validation_warnings"] = current_state.shared_memory.get("warnings")
    
        current_state.final_itinerary["creative_plan"] = creative_itinerary
        current_state.global_score = current_state.final_itinerary.get("total_cost")  # 確保分數仍然是 Python 算的
    
        print(f"--- 成功生成最終創意行程 ---")
    except json.JSONDecodeError as e:
        print(f"--- LLM 行程優化回應格式錯誤: {e} ---")
        current_state.final_itinerary["error_message"] = "無法解析 LLM 創意行程"
    
    return current_state
