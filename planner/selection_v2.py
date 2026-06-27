import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from state.model import PlanningState


def _safe_float_price(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)) and float(value) == float(value):
        return float(value)
    if isinstance(value, str) and value.strip() not in ("", "-"):
        match = re.search(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)", value.replace(" ", ""))
        if match:
            return float(match.group(1).replace(",", ""))
    return None


def _minutes_from_time(value: Any, default: int = 12 * 60) -> int:
    match = re.search(r"(\d{1,2}):(\d{2})", str(value or ""))
    if not match:
        return default
    return int(match.group(1)) * 60 + int(match.group(2))


def _flight_duration_minutes(flight: Dict[str, Any]) -> int:
    duration = flight.get("duration_minutes")
    return int(duration) if isinstance(duration, (int, float)) else 999999


def _flight_identity(flight: Dict[str, Any]) -> Tuple[Any, Any, Any]:
    return (
        flight.get("flight_number"),
        flight.get("departure_time"),
        flight.get("arrival_time"),
    )


def _valid_flights(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    return [
        item
        for item in raw
        if isinstance(item, dict)
        and _safe_float_price(item.get("price")) is not None
    ]


def _dedupe_labeled_options(
    options: List[Dict[str, Any]],
    candidate_key: str,
    identity_fn: Any,
) -> List[Dict[str, Any]]:
    cleaned: List[Dict[str, Any]] = []
    seen = set()
    for option in options:
        candidate = option.get(candidate_key)
        if not isinstance(candidate, dict):
            continue
        identity = identity_fn(candidate)
        if identity in seen:
            continue
        seen.add(identity)
        cleaned.append(option)
    return cleaned


def _flight_option_reason(label: str, flight: Dict[str, Any], *, is_return: bool = False) -> str:
    price = _safe_float_price(flight.get("price"))
    price_text = f"TWD {int(price)}" if price is not None else "價格待確認"
    if label == "最便宜":
        return f"{price_text}，是目前候選中價格最低的航班。"
    if label == "航程最短":
        return "總飛行時間最短，適合想降低移動疲勞的旅客。"
    if label == "時間最好":
        if is_return:
            return "回程起飛時間較適中，最後一天仍保留半日活動與前往機場緩衝。"
        return "出發時間接近白天，抵達後較容易安排下午或傍晚活動。"
    return "由系統依價格、時間與行程銜接性選出。"


def _build_outbound_flight_options(flights: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not flights:
        return []

    cheapest = min(flights, key=lambda f: _safe_float_price(f.get("price")) or float("inf"))
    shortest = min(flights, key=_flight_duration_minutes)
    best_time = min(
        flights,
        key=lambda f: abs(_minutes_from_time(f.get("departure_time")) - 10 * 60),
    )
    options = [
        {"label": "最便宜", "flight": cheapest},
        {"label": "時間最好", "flight": best_time},
        {"label": "航程最短", "flight": shortest},
    ]
    deduped = _dedupe_labeled_options(options, "flight", _flight_identity)
    for option in deduped:
        option["reason"] = _flight_option_reason(option["label"], option["flight"])
    return deduped


def _collect_return_candidates(flights: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    seen = set()
    for flight in flights:
        nested_rows = []
        if isinstance(flight.get("return_options"), list):
            nested_rows.extend(flight["return_options"])
        if isinstance(flight.get("return_flight"), dict):
            nested_rows.append(flight["return_flight"])
        if isinstance(flight.get("return"), dict):
            nested_rows.append(flight["return"])
        for item in nested_rows:
            if not isinstance(item, dict):
                continue
            identity = _flight_identity(item)
            if identity in seen:
                continue
            seen.add(identity)
            candidates.append(item)
    return candidates


def _build_return_flight_options(return_flights: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not return_flights:
        return []

    cheapest = min(return_flights, key=lambda f: _safe_float_price(f.get("price")) or float("inf"))
    shortest = min(return_flights, key=_flight_duration_minutes)
    best_time = min(
        return_flights,
        key=lambda f: abs(_minutes_from_time(f.get("departure_time"), default=16 * 60) - 16 * 60),
    )
    options = [
        {"label": "時間最好", "flight": best_time},
        {"label": "最便宜", "flight": cheapest},
        {"label": "航程最短", "flight": shortest},
    ]
    deduped = _dedupe_labeled_options(options, "flight", _flight_identity)
    for option in deduped:
        option["reason"] = _flight_option_reason(option["label"], option["flight"], is_return=True)
    return deduped


def _hotel_numeric_price(hotel: Dict[str, Any]) -> Optional[float]:
    value = _safe_float_price(hotel.get("price"))
    return value if value is not None and value >= 0 else None


def _hotel_rating(hotel: Dict[str, Any]) -> float:
    rating = hotel.get("rating")
    if isinstance(rating, (int, float)):
        return float(rating)
    if isinstance(rating, str) and rating.strip() not in ("", "-"):
        try:
            return float(rating)
        except ValueError:
            return 0.0
    return 0.0


def _valid_hotels(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    return [
        item
        for item in raw
        if isinstance(item, dict)
        and _hotel_numeric_price(item) is not None
    ]


def _hotel_cp_score(hotel: Dict[str, Any]) -> float:
    price = _hotel_numeric_price(hotel)
    if not price or price <= 0:
        return 0.0
    return _hotel_rating(hotel) / (price / 1000.0)


def _hotel_identity(hotel: Dict[str, Any]) -> Tuple[Any, Any]:
    return hotel.get("name"), _hotel_numeric_price(hotel)


def _hotel_option_reason(label: str, hotel: Dict[str, Any]) -> str:
    price = _hotel_numeric_price(hotel)
    rating = _hotel_rating(hotel)
    price_text = f"TWD {int(price)} / 晚" if price is not None else "價格待確認"
    if label == "最便宜":
        return f"{price_text}，是目前候選住宿中價格最低的選擇。"
    if label == "評價最好":
        return f"Google/平台評分約 {rating:g}，適合重視住宿品質的旅客。"
    if label == "CP值最高":
        return f"{price_text} 且評分約 {rating:g}，在價格與評價間較平衡。"
    return "由系統依價格與評價選出。"


def _build_hotel_options(hotels: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not hotels:
        return []
    cheapest = min(hotels, key=lambda h: _hotel_numeric_price(h) or float("inf"))
    best_rating = max(hotels, key=_hotel_rating)
    best_cp = max(hotels, key=_hotel_cp_score)
    options = [
        {"label": "最便宜", "hotel": cheapest},
        {"label": "評價最好", "hotel": best_rating},
        {"label": "CP值最高", "hotel": best_cp},
    ]
    deduped = _dedupe_labeled_options(options, "hotel", _hotel_identity)
    for option in deduped:
        option["reason"] = _hotel_option_reason(option["label"], option["hotel"])
    return deduped


def _find_tool_result(rows: List[Dict[str, Any]], tool_name: str) -> Optional[Dict[str, Any]]:
    return next(
        (
            item
            for item in rows
            if isinstance(item, dict)
            and item.get("tool") == tool_name
            and "result" in item
        ),
        None,
    )


def _date_rows(search_results: Dict[str, Any]) -> Iterable[Tuple[str, List[Dict[str, Any]]]]:
    for key, rows in (search_results or {}).items():
        if isinstance(rows, list):
            yield str(key), rows


def _synthetic_no_flight() -> Dict[str, Any]:
    return {
        "flight_number": "（國內／不查機票）",
        "departure_time": "-",
        "arrival_time": "-",
        "price": 0,
        "duration_minutes": 0,
    }


def _build_transport_selection(
    *,
    skip_flight: bool,
    flight_rows: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if skip_flight:
        no_flight = _synthetic_no_flight()
        return {
            "flight": no_flight,
            "flight_options": [],
            "return_flight": None,
            "return_flight_options": [],
            "selected_transport": {
                "mode": "none",
                "outbound": None,
                "return": None,
                "summary": "使用者選擇國內或不查機票，因此不納入航班選擇。",
                "warnings": [],
            },
            "flight_price": 0.0,
            "trace": ["未搜尋航班：國內／不查機票模式。"],
        }

    flights = _valid_flights(flight_rows)
    if not flights:
        return None

    outbound_options = _build_outbound_flight_options(flights)
    selected_outbound = (outbound_options[0] or {}).get("flight") if outbound_options else flights[0]
    return_options = _build_return_flight_options(_collect_return_candidates(flights))
    selected_return = (return_options[0] or {}).get("flight") if return_options else None
    warnings: List[str] = []
    if not selected_return:
        warnings.append("未取得可用回程航班時間，最後一天行程需保守安排並請使用者確認。")

    trace = [
        "航班選擇：以價格最低作為主方案，另保留時間最佳與航程最短選項。",
    ]
    if selected_return:
        trace.append("已取得回程航班候選，最後一天可依回程起飛時間安排。")
    else:
        trace.append("尚未取得回程航班候選，系統會標記低信心。")

    outbound_price = _safe_float_price(selected_outbound.get("price")) or 0.0
    return_price = _safe_float_price((selected_return or {}).get("price")) or 0.0
    return {
        "flight": selected_outbound,
        "flight_options": outbound_options,
        "return_flight": selected_return,
        "return_flight_options": return_options,
        "selected_transport": {
            "mode": "flight",
            "outbound": selected_outbound,
            "return": selected_return,
            "summary": "固定日期下的航班選擇結果。",
            "warnings": warnings,
        },
        "flight_price": outbound_price + return_price,
        "trace": trace,
    }


def _build_lodging_selection(
    *,
    agent: Any,
    need_hotel: bool,
    date_key: str,
    hotel_result: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not need_hotel:
        date_range = (
            f"{date_key} 起（未訂飯店／僅景點）"
            if re.match(r"\d{4}-\d{2}-\d{2}", str(date_key))
            else "（僅景點／未對齊住宿日期）"
        )
        return {
            "hotel": {
                "name": "（行程未含住宿）",
                "price": 0,
                "rating": "-",
                "reviews": "-",
                "description": "-",
                "address": "-",
            },
            "hotel_options": [],
            "hotel_segments": [],
            "lodging_mode": "no_hotel",
            "lodging_summary": "未包含住宿",
            "hotel_cost": 0.0,
            "nights": 0,
            "checkout_date": date_key,
            "date_range": date_range,
            "trace": ["未納入住宿：使用者選擇不查飯店或先排行程。"],
        }

    if not hotel_result:
        return None
    hotels = _valid_hotels(hotel_result.get("result"))
    if not hotels:
        return None

    params = hotel_result.get("params") or {}
    checkin_date = str(params.get("checkin_date") or date_key)
    checkout_date = str(params.get("checkout_date") or date_key)
    nights = agent._nights_from_hotel_params(checkin_date, checkout_date)
    hotel_options = _build_hotel_options(hotels)
    selected_hotel = (hotel_options[0] or {}).get("hotel") if hotel_options else hotels[0]
    price_per_night = _hotel_numeric_price(selected_hotel) or 0.0
    hotel_cost = price_per_night * nights
    segment = {
        "segment_id": "s1",
        "start_day": 1,
        "end_day": max(1, nights),
        "checkin_date": checkin_date,
        "checkout_date": checkout_date,
        "nights": nights,
        "area_hint": "",
        "hotel": selected_hotel,
        "hotel_options": hotel_options,
        "estimated_cost": hotel_cost,
    }
    return {
        "hotel": selected_hotel,
        "hotel_options": hotel_options,
        "hotel_segments": [segment],
        "lodging_mode": "single_hotel",
        "lodging_summary": f"單住宿段（{nights} 晚）",
        "hotel_cost": hotel_cost,
        "nights": nights,
        "checkout_date": checkout_date,
        "date_range": f"{checkin_date} 至 {checkout_date}",
        "trace": ["住宿選擇：以價格最低作為主方案，另保留評價最好與 CP 值最高選項。"],
    }


def _cost_breakdown(skip_flight: bool, need_hotel: bool, flight_price: float, hotel_cost: float, nights: int) -> str:
    if skip_flight and need_hotel:
        return f"（未含機票）住宿 TWD {int(hotel_cost)}（{nights} 晚）"
    if skip_flight and not need_hotel:
        return "未查機票與飯店（以下為景點行程）"
    if need_hotel:
        return f"航班 TWD {int(flight_price)} + 住宿 TWD {int(hotel_cost)}"
    return f"航班 TWD {int(flight_price)}（未訂飯店）"


def _select_best_option_v2(agent: Any, state: PlanningState) -> Optional[Dict[str, Any]]:
    skip_flight = agent._skip_flight(state)
    need_hotel = agent._need_hotel(state) and not agent._defer_lodging(state)
    options: List[Dict[str, Any]] = []

    for date_key, rows in _date_rows(state.search_results):
        flight_result = _find_tool_result(rows, "search_flights")
        hotel_result = _find_tool_result(rows, "search_hotels")

        if not skip_flight:
            if not flight_result:
                continue
            raw_flights = flight_result.get("result")
            if isinstance(raw_flights, dict) and raw_flights.get("error"):
                continue
            transport = _build_transport_selection(
                skip_flight=False,
                flight_rows=raw_flights if isinstance(raw_flights, list) else [],
            )
            if not transport:
                continue
        else:
            transport = _build_transport_selection(skip_flight=True, flight_rows=[])

        lodging = _build_lodging_selection(
            agent=agent,
            need_hotel=need_hotel,
            date_key=date_key,
            hotel_result=hotel_result,
        )
        if not lodging:
            continue

        flight_price = float(transport["flight_price"])
        hotel_cost = float(lodging["hotel_cost"])
        total_cost = flight_price + hotel_cost
        trace = [
            "selection_v2：固定日期下選擇航班與住宿候選。",
            *transport["trace"],
            *lodging["trace"],
            "主方案排序：目前以最低總成本為優先。",
        ]
        option = {
            "date_range": lodging["date_range"],
            "flight": transport["flight"],
            "outbound_flight": transport["flight"],
            "return_flight": transport["return_flight"],
            "flight_options": transport["flight_options"],
            "return_flight_options": transport["return_flight_options"],
            "selected_transport": transport["selected_transport"],
            "hotel": lodging["hotel"],
            "hotel_options": lodging["hotel_options"],
            "lodging_mode": lodging["lodging_mode"],
            "hotel_segments": lodging["hotel_segments"],
            "lodging_summary": lodging["lodging_summary"],
            "total_cost": total_cost,
            "cost_breakdown": _cost_breakdown(skip_flight, need_hotel, flight_price, hotel_cost, lodging["nights"]),
            "selection_trace": trace,
            "schema_version": "selection_v2",
        }
        options.append(option)

    if not options:
        return None
    return min(options, key=lambda item: item.get("total_cost") or float("inf"))


def _has_place_candidates(state: PlanningState) -> bool:
    for row in state.execution_history or []:
        if not isinstance(row, dict):
            continue
        if row.get("tool") not in {"search_attractions", "search_attractions_v2"}:
            continue
        result = row.get("result")
        if isinstance(result, list) and any(isinstance(item, dict) and item.get("title") for item in result):
            return True
    return False


def _first_booking_dates(state: PlanningState) -> Tuple[Optional[str], Optional[str]]:
    departure_date = None
    return_date = None
    for row in state.execution_history or []:
        if not isinstance(row, dict):
            continue
        params = row.get("params") or {}
        departure_date = departure_date or params.get("departure_date") or params.get("checkin_date")
        return_date = return_date or params.get("return_date") or params.get("checkout_date")
        if departure_date and return_date:
            break
    if not departure_date:
        plan_text = "\n".join(str(step) for step in state.current_plan or [])
        dep_match = re.search(r'departure_date="(\d{4}-\d{2}-\d{2})"', plan_text)
        ret_match = re.search(r'return_date="(\d{4}-\d{2}-\d{2})"', plan_text)
        departure_date = dep_match.group(1) if dep_match else None
        return_date = ret_match.group(1) if ret_match else None
    return str(departure_date) if departure_date else None, str(return_date) if return_date else None


def _booking_recovery_option(agent: Any, state: PlanningState) -> Dict[str, Any]:
    skip_flight = agent._skip_flight(state)
    need_hotel = agent._need_hotel(state) and not agent._defer_lodging(state)
    departure_date, return_date = _first_booking_dates(state)
    if departure_date and return_date:
        date_range = f"{departure_date} 至 {return_date}（航班／住宿待確認）"
    elif departure_date:
        date_range = f"{departure_date} 起（航班／住宿待確認）"
    else:
        date_range = "（僅景點／航班住宿待確認）"

    flight = _synthetic_no_flight() if skip_flight else {
        "flight_number": "（航班待確認）",
        "departure_time": "-",
        "arrival_time": "-",
        "price": 0,
        "duration_minutes": 0,
    }
    hotel = {
        "name": "（住宿待確認）" if need_hotel else "（行程未含住宿）",
        "price": 0,
        "rating": "-",
        "reviews": "-",
        "description": "-",
        "address": "-",
    }
    trace = [
        "selection_v2：航班／住宿未能形成完整可計價組合。",
        "但景點與餐廳候選池已成功建立，因此保留候選資料並繼續產生 time table 與 slot filling 草案。",
    ]
    if not skip_flight:
        trace.append("航班資料待確認：可能是機場代碼、API 額度、或該日期查無結果造成。")
    if need_hotel:
        trace.append("住宿資料待確認：/api/plan 先產生行程草案，住宿可在行程定稿後再查。")

    return {
        "date_range": date_range,
        "flight": flight,
        "outbound_flight": None if skip_flight else flight,
        "return_flight": None,
        "flight_options": [],
        "return_flight_options": [],
        "selected_transport": {
            "mode": "none" if skip_flight else "unresolved_flight",
            "outbound": None,
            "return": None,
            "summary": "航班未納入主方案；先根據已取得的 POI 候選產生可討論行程。",
            "warnings": ["航班待確認"] if not skip_flight else [],
        },
        "hotel": hotel,
        "hotel_options": [],
        "lodging_mode": "single_hotel_pending" if need_hotel else "no_hotel",
        "hotel_segments": [],
        "lodging_summary": "住宿待確認" if need_hotel else "未包含住宿",
        "total_cost": 0,
        "cost_breakdown": "航班／住宿未能完成比價；以下先依已取得的景點與餐廳候選產生行程草案。",
        "selection_trace": trace,
        "schema_version": "selection_v2_booking_recovery",
    }


def find_best_option_for_state_v2(agent: Any, current_state: PlanningState) -> PlanningState:
    """
    Selection v2 keeps the old final_itinerary fields for compatibility, while adding
    explicit outbound/return transport fields and a trace that can be shown in the UI
    or thesis module explanation.
    """
    print("\n--- Selection v2 正在分析固定日期的航班／住宿選項... ---")
    try:
        selected = _select_best_option_v2(agent, current_state)
    except Exception as exc:
        current_state.constraints.setdefault("selection_v2_warnings", []).append(str(exc))
        selected = None

    if selected:
        print(
            f"--- Selection v2 完成：{selected['date_range']}，總價 TWD {selected['total_cost']} ---"
        )
        current_state.final_itinerary = selected
        current_state.global_score = selected["total_cost"]
        current_state.constraints["cost_analysis"] = [selected]
        current_state.constraints["selection_v2_meta"] = {
            "status": "selected",
            "has_return_flight": bool(selected.get("return_flight")),
        }
        return current_state

    if _has_place_candidates(current_state):
        selected = _booking_recovery_option(agent, current_state)
        print("--- Selection v2 找不到完整訂票組合，但已有 POI 候選；改以行程草案模式繼續 ---")
        current_state.final_itinerary = selected
        current_state.global_score = 0
        current_state.constraints["cost_analysis"] = [selected]
        current_state.constraints["selection_v2_meta"] = {
            "status": "booking_recovery",
            "has_return_flight": False,
        }
        return current_state

    print("--- Selection v2 找不到完整組合，回退舊版 selection.py ---")
    from planner.selection import find_best_option_for_state as legacy_find_best_option

    current_state.constraints.setdefault("selection_v2_meta", {})["status"] = "fallback_to_legacy"
    return legacy_find_best_option(agent, current_state)
