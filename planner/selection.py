import re
from typing import Any, Dict, List, Optional

from state.model import PlanningState


def find_best_option_for_state(agent: Any, current_state: PlanningState) -> PlanningState:
    """
    Analyze executed search results and store the lowest-cost viable option.

    `agent` is intentionally duck-typed to keep this extraction low-risk: it
    supplies the same helper methods that used to live beside this logic in
    PlannerAgent.
    """
    print("\n--- 正在用 Python 程式碼分析最佳選項... ---")

    results_by_date = current_state.search_results
    cost_analysis = []

    cheapest_option = None
    min_total_cost = float("inf")

    skip_flight = agent._skip_flight(current_state)
    need_hotel = agent._need_hotel(current_state) and not agent._defer_lodging(current_state)

    for date_key, results in results_by_date.items():
        if not re.match(r"\d{4}-\d{2}-\d{2}", date_key):
            continue

        try:
            if skip_flight:
                cheapest_flight_data = {
                    "flight_number": "（國內／不查機票）",
                    "departure_time": "-",
                    "arrival_time": "-",
                    "price": 0,
                    "duration_minutes": 0,
                }
                cheapest_flight_price = 0
                flight_options: List[Dict[str, Any]] = []
            else:
                flight_result = next((r for r in results if r["tool"] == "search_flights" and "result" in r), None)
                if not flight_result:
                    print(f"--- 日期 {date_key}: 找不到航班資料，跳過 ---")
                    continue
                fr = flight_result["result"]
                if isinstance(fr, dict) and "error" in fr:
                    print(f"--- 日期 {date_key}: 航班查詢失敗（{fr.get('error', '')[:50]}），跳過 ---")
                    continue
                if not isinstance(fr, list) or not fr:
                    print(f"--- 日期 {date_key}: 航班結果為空，跳過 ---")
                    continue

                valid_flights = [f for f in fr if isinstance(f, dict) and f.get("price") is not None]
                if not valid_flights:
                    print(f"--- 日期 {date_key}: 航班資料中無有效價格，跳過 ---")
                    continue

                def _departure_minutes_from_midnight(f):
                    t = (f or {}).get("departure_time") or ""
                    m = re.search(r"(\d{1,2}):(\d{2})", str(t))
                    if m:
                        return int(m.group(1)) * 60 + int(m.group(2))
                    return 12 * 60

                cheapest_flight_data = min(valid_flights, key=lambda f: f.get("price") or float("inf"))
                cheapest_flight_price = cheapest_flight_data.get("price")

                def _dur(f):
                    d = f.get("duration_minutes")
                    return int(d) if isinstance(d, (int, float)) else 999999

                shortest_flight_data = min(valid_flights, key=_dur)
                target_minutes = 10 * 60
                best_time_flight_data = min(
                    valid_flights,
                    key=lambda f: abs(_departure_minutes_from_midnight(f) - target_minutes),
                )

                flight_options = [
                    {"label": "最便宜", "flight": cheapest_flight_data},
                    {"label": "時間最好", "flight": best_time_flight_data},
                    {"label": "航程最短", "flight": shortest_flight_data},
                ]
                seen = set()
                for i, opt in enumerate(flight_options):
                    key = (opt["flight"].get("flight_number"), opt["flight"].get("departure_time"))
                    if key in seen:
                        candidates = [
                            f
                            for f in valid_flights
                            if (f.get("flight_number"), f.get("departure_time")) not in seen
                        ]
                        if candidates:
                            if opt["label"] == "時間最好":
                                flight_options[i]["flight"] = min(
                                    candidates,
                                    key=lambda f: abs(_departure_minutes_from_midnight(f) - target_minutes),
                                )
                            elif opt["label"] == "航程最短":
                                flight_options[i]["flight"] = min(candidates, key=_dur)
                            else:
                                flight_options[i]["flight"] = min(
                                    candidates,
                                    key=lambda f: f.get("price") or float("inf"),
                                )
                            seen.add(
                                (
                                    flight_options[i]["flight"].get("flight_number"),
                                    flight_options[i]["flight"].get("departure_time"),
                                )
                            )
                    else:
                        seen.add(key)

            if need_hotel:
                hotel_result = next((r for r in results if r["tool"] == "search_hotels" and "result" in r), None)
                if not hotel_result:
                    print(f"--- 日期 {date_key}: 找不到飯店資料，跳過 ---")
                    continue
                hr = hotel_result["result"]
                if isinstance(hr, dict) and "error" in hr:
                    print(f"--- 日期 {date_key}: 飯店查詢失敗（{hr.get('error', '')[:50]}），跳過 ---")
                    continue
                if not isinstance(hr, list) or not hr:
                    print(f"--- 日期 {date_key}: 飯店結果為空，跳過 ---")
                    continue

                def _hotel_numeric_price(h: Dict[str, Any]) -> Optional[float]:
                    p = h.get("price")
                    if isinstance(p, (int, float)) and float(p) == float(p):
                        v = float(p)
                        return v if v >= 0 else None
                    if isinstance(p, str) and p.strip() not in ("", "-"):
                        m = re.search(
                            r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)",
                            p.replace(" ", ""),
                        )
                        if m:
                            return float(m.group(1).replace(",", ""))
                    return None

                def _hotel_price_for_sort(h: Dict[str, Any]) -> float:
                    v = _hotel_numeric_price(h)
                    return v if v is not None else float("inf")

                def _hotel_rating(h):
                    r = h.get("rating")
                    if isinstance(r, (int, float)):
                        return float(r)
                    if isinstance(r, str) and r != "-":
                        try:
                            return float(r)
                        except ValueError:
                            pass
                    return 0.0

                valid_hotels = [
                    h for h in hr if isinstance(h, dict) and _hotel_numeric_price(h) is not None
                ]
                if not valid_hotels:
                    print(f"--- 日期 {date_key}: 飯店資料中無可解析價格，跳過 ---")
                    continue

                cheapest_hotel_data = min(valid_hotels, key=_hotel_price_for_sort)
                cheapest_hotel_price_per_night = _hotel_numeric_price(cheapest_hotel_data) or 0.0
                best_rating_hotel_data = max(valid_hotels, key=lambda h: _hotel_rating(h))

                def _cp(h):
                    p = _hotel_price_for_sort(h)
                    return (_hotel_rating(h) / (p / 1000.0 + 1e-6)) if p < float("inf") and p > 0 else 0

                best_cp_hotel_data = max(valid_hotels, key=_cp)

                hotel_options = [
                    {"label": "最便宜", "hotel": cheapest_hotel_data},
                    {"label": "評價最好", "hotel": best_rating_hotel_data},
                    {"label": "CP值最高", "hotel": best_cp_hotel_data},
                ]
                seen_h = set()
                for i, opt in enumerate(hotel_options):
                    key = (opt["hotel"].get("name"), _hotel_price_for_sort(opt["hotel"]))
                    if key in seen_h:
                        candidates = [
                            h
                            for h in valid_hotels
                            if (h.get("name"), _hotel_price_for_sort(h)) not in seen_h
                        ]
                        if candidates:
                            if opt["label"] == "評價最好":
                                hotel_options[i]["hotel"] = max(candidates, key=lambda h: _hotel_rating(h))
                            elif opt["label"] == "CP值最高":
                                hotel_options[i]["hotel"] = max(candidates, key=_cp)
                            else:
                                hotel_options[i]["hotel"] = min(candidates, key=_hotel_price_for_sort)
                            seen_h.add(
                                (
                                    hotel_options[i]["hotel"].get("name"),
                                    _hotel_price_for_sort(hotel_options[i]["hotel"]),
                                )
                            )
                    else:
                        seen_h.add(key)

                hp = hotel_result.get("params") or {}
                nights = agent._nights_from_hotel_params(
                    str(hp.get("checkin_date", date_key)),
                    str(hp.get("checkout_date", date_key)),
                )
                checkout_disp = str(hp.get("checkout_date", date_key))
                date_range_str = f"{date_key} 至 {checkout_disp}"
            else:
                hotel_result = None
                cheapest_hotel_data = {
                    "name": "（行程未含住宿）",
                    "price": 0,
                    "rating": "-",
                    "reviews": "-",
                    "description": "-",
                    "address": "-",
                }
                cheapest_hotel_price_per_night = 0
                hotel_options = []
                nights = 0
                checkout_disp = date_key
                date_range_str = f"{date_key} 起（未訂飯店／僅景點）"

            total_hotel_cost = cheapest_hotel_price_per_night * nights
            total_cost = (cheapest_flight_price or 0) + total_hotel_cost

            if skip_flight and need_hotel:
                cost_breakdown = f"（未含機票）飯店 TWD {cheapest_hotel_price_per_night} x {nights}晚"
            elif skip_flight and not need_hotel:
                cost_breakdown = "未查機票與飯店（以下為景點行程）"
            elif need_hotel:
                cost_breakdown = f"航班 TWD {cheapest_flight_price} + 飯店 TWD {cheapest_hotel_price_per_night} x {nights}晚"
            else:
                cost_breakdown = f"航班 TWD {cheapest_flight_price}（未訂飯店）"

            lodging_mode = "single_hotel" if need_hotel else "no_hotel"
            hotel_segments = []
            if need_hotel:
                hotel_segments.append(
                    {
                        "segment_id": "s1",
                        "start_day": 1,
                        "end_day": max(1, nights),
                        "checkin_date": str(hp.get("checkin_date", date_key)),
                        "checkout_date": checkout_disp,
                        "nights": nights,
                        "area_hint": "",
                        "hotel": cheapest_hotel_data,
                        "hotel_options": hotel_options,
                        "estimated_cost": total_hotel_cost,
                    }
                )

            analysis = {
                "date_range": date_range_str,
                "flight": cheapest_flight_data,
                "flight_options": flight_options,
                "hotel": cheapest_hotel_data,
                "hotel_options": hotel_options,
                "lodging_mode": lodging_mode,
                "hotel_segments": hotel_segments,
                "lodging_summary": f"單住宿段（{nights} 晚）" if need_hotel else "未包含住宿",
                "total_cost": total_cost,
                "cost_breakdown": cost_breakdown,
            }
            cost_analysis.append(analysis)

            if total_cost < min_total_cost:
                min_total_cost = total_cost
                cheapest_option = analysis

        except Exception as e:
            print(f"--- 分析日期 {date_key} 時發生錯誤: {e} ---")

    if cheapest_option:
        print(
            f"--- Python 分析完成：最低成本選項為 {cheapest_option['date_range']}，總價 TWD {cheapest_option['total_cost']} ---"
        )
        current_state.final_itinerary = cheapest_option
        current_state.global_score = cheapest_option["total_cost"]
        current_state.constraints["cost_analysis"] = cost_analysis
    elif skip_flight and need_hotel and not cheapest_option:
        dest = agent._extract_destination_from_query(current_state.user_query)
        dest_display = dest or "當地"
        print(f"--- 國內＋住宿：無可計價的飯店組合，改以保底選項繼續產生 {dest_display} 景點行程 ---")
        syn = {
            "date_range": f"（國內・{dest_display}，飯店即時報價未併入）",
            "flight": {
                "flight_number": "（國內／不查機票）",
                "departure_time": "-",
                "arrival_time": "-",
                "price": 0,
                "duration_minutes": 0,
            },
            "flight_options": [],
            "hotel": {
                "name": f"（請於{dest_display}自訂住宿，或改「不查飯店」／指定 YYYY-MM-DD 入住日再試）",
                "price": 0,
                "rating": "-",
                "reviews": "-",
                "description": "-",
                "address": "-",
            },
            "hotel_options": [],
            "lodging_mode": "single_hotel",
            "hotel_segments": [
                {
                    "segment_id": "s1",
                    "start_day": 1,
                    "end_day": 1,
                    "checkin_date": "",
                    "checkout_date": "",
                    "nights": 0,
                    "area_hint": dest_display,
                    "hotel": {
                        "name": f"（請於{dest_display}自訂住宿，或改「不查飯店」／指定 YYYY-MM-DD 入住日再試）",
                        "price": 0,
                        "rating": "-",
                        "reviews": "-",
                        "description": "-",
                        "address": "-",
                    },
                    "hotel_options": [],
                    "estimated_cost": 0,
                }
            ],
            "lodging_summary": "住宿報價缺失（保底）",
            "total_cost": 0,
            "cost_breakdown": (
                "未能取得可計價的飯店（API 無結果、價格為「-」或未對齊日期鍵）。"
                " 以下仍會依景點產生行程；若想略過住宿價格請選「不查飯店」。"
            ),
        }
        current_state.final_itinerary = syn
        current_state.global_score = 0
        current_state.constraints["cost_analysis"] = cost_analysis
    elif skip_flight and not need_hotel:
        print("--- 僅景點模式：略過機票／飯店比價，直接產生行程 ---")
        syn = {
            "date_range": "（僅景點／未對齊住宿日期）",
            "flight": {
                "flight_number": "（國內／不查機票）",
                "departure_time": "-",
                "arrival_time": "-",
                "price": 0,
                "duration_minutes": 0,
            },
            "flight_options": [],
            "hotel": {
                "name": "（行程未含住宿）",
                "price": 0,
                "rating": "-",
                "reviews": "-",
                "description": "-",
                "address": "-",
            },
            "hotel_options": [],
            "lodging_mode": "no_hotel",
            "hotel_segments": [],
            "lodging_summary": "未包含住宿",
            "total_cost": 0,
            "cost_breakdown": "未查機票與飯店，以下將依景點資料產生行程",
        }
        current_state.final_itinerary = syn
        current_state.global_score = 0
        current_state.constraints["cost_analysis"] = cost_analysis
    else:
        print("--- Python 分析完成：找不到任何有效的行程選項 ---")
        err = "找不到有效的航班和飯店組合"
        if skip_flight:
            err += "（國內模式：請確認仍有飯店搜尋結果與有效價格，或勾選需要住宿。）"
        current_state.final_itinerary = {"error": err}

    return current_state
