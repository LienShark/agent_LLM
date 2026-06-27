"""Lodging planning service for finalized itineraries."""

import json
import os
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from api.schemas import PlanLodgingRequest, PlanLodgingResponse
from api.services.common import safe_float_price
from main import PlannerAgent
from tools.search_hotel import search_hotels


# 將既有單飯店結果補成 hotel_segments/lodging_mode，維持舊資料向下相容。
def apply_progressive_lodging_model(final: Dict[str, Any], itinerary_days: int) -> None:
    """
    向下相容的漸進式住宿模型：
    - 短天數（<4）維持單段。
    - 4 天以上切成兩段（前半/後半），每段可用不同候選飯店。
    - 保留既有 hotel/hotel_options，同時寫入 hotel_segments/lodging_mode。
    """
    if not isinstance(final, dict):
        return
    if not final.get("hotel"):
        final["lodging_mode"] = final.get("lodging_mode") or "no_hotel"
        final["hotel_segments"] = final.get("hotel_segments") or []
        final["lodging_summary"] = final.get("lodging_summary") or "未包含住宿"
        return

    nights = max(1, (itinerary_days - 1) if itinerary_days and itinerary_days > 1 else 4)
    options = final.get("hotel_options") or []
    if not isinstance(options, list):
        options = []
    hotels = [item.get("hotel") for item in options if isinstance(item, dict) and isinstance(item.get("hotel"), dict)]
    if not hotels:
        hotels = [final.get("hotel")] if isinstance(final.get("hotel"), dict) else []
    if not hotels:
        final["lodging_mode"] = "no_hotel"
        final["hotel_segments"] = []
        final["lodging_summary"] = "未包含住宿"
        return

    segments: List[Dict[str, Any]] = []
    if nights >= 4 and len(hotels) >= 2:
        first_nights = nights // 2
        second_nights = nights - first_nights
        start_day = 1
        for idx, (hotel, nights_for_segment) in enumerate(zip([hotels[0], hotels[1]], [first_nights, second_nights]), start=1):
            end_day = start_day + nights_for_segment - 1
            price = safe_float_price(hotel.get("price")) or 0.0
            segments.append(
                {
                    "segment_id": f"s{idx}",
                    "start_day": start_day,
                    "end_day": end_day,
                    "checkin_date": "",
                    "checkout_date": "",
                    "nights": nights_for_segment,
                    "area_hint": "",
                    "hotel": hotel,
                    "hotel_options": [{"label": "候選", "hotel": hotel}],
                    "estimated_cost": round(price * nights_for_segment, 2),
                }
            )
            start_day = end_day + 1
        final["lodging_mode"] = "multi_hotel"
    else:
        hotel = hotels[0]
        price = safe_float_price(hotel.get("price")) or 0.0
        segments = [
            {
                "segment_id": "s1",
                "start_day": 1,
                "end_day": nights,
                "checkin_date": "",
                "checkout_date": "",
                "nights": nights,
                "area_hint": "",
                "hotel": hotel,
                "hotel_options": options if options else [{"label": "候選", "hotel": hotel}],
                "estimated_cost": round(price * nights, 2),
            }
        ]
        final["lodging_mode"] = "single_hotel"

    final["hotel_segments"] = segments
    final["hotel"] = segments[0]["hotel"]
    final["lodging_summary"] = (
        f"分段住宿 {len(segments)} 段，共 {nights} 晚"
        if len(segments) > 1
        else f"單住宿段（{nights} 晚）"
    )

    flight_price = safe_float_price((final.get("flight") or {}).get("price")) or 0.0
    hotel_cost = sum((safe_float_price(segment.get("estimated_cost")) or 0.0) for segment in segments)
    final["total_cost"] = round(flight_price + hotel_cost, 2)
    if len(segments) > 1:
        names = " / ".join(str((segment.get("hotel") or {}).get("name") or "住宿") for segment in segments)
        if flight_price > 0:
            final["cost_breakdown"] = f"航班 TWD {int(flight_price)} + 分段住宿 TWD {int(hotel_cost)}（{names}）"
        else:
            final["cost_breakdown"] = f"分段住宿 TWD {int(hotel_cost)}（{names}）"


# 依總天數換算住宿晚數，並決定住宿要切成哪些 day span。
def choose_lodging_segment_spans(total_days: int) -> List[tuple[int, int]]:
    """以晚數切住宿段：三天兩夜應是 2 晚，而不是 3 晚。"""
    total_nights = max(0, total_days - 1)
    if total_nights <= 0:
        return []
    if total_nights <= 3:
        return [(1, total_nights)]
    mid = total_nights // 2
    return [(1, mid), (mid + 1, total_nights)]


# 行程定稿後實際查飯店，組出每段住宿的候選、主選與總成本。
def build_hotel_segments_after_finalize(
    *,
    query: str,
    itinerary_days: int,
    flight: Optional[Dict[str, Any]],
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], Optional[Dict[str, Any]], float]:
    dest = PlannerAgent._extract_destination_from_query(query) or "台北"
    spans = choose_lodging_segment_spans(itinerary_days)
    if not spans:
        return [], [], None, 0.0

    base_checkin = date.today() + timedelta(days=10)
    hotel_segments: List[Dict[str, Any]] = []
    first_options: List[Dict[str, Any]] = []
    primary_hotel: Optional[Dict[str, Any]] = None
    total_hotel_cost = 0.0

    for idx, (start_day, end_day) in enumerate(spans, start=1):
        nights = max(1, end_day - start_day + 1)
        checkin = base_checkin + timedelta(days=(start_day - 1))
        checkout = checkin + timedelta(days=nights)
        payload = search_hotels.invoke(
            {
                "destination": dest,
                "checkin_date": checkin.strftime("%Y-%m-%d"),
                "checkout_date": checkout.strftime("%Y-%m-%d"),
                "sort_by": "price",
                "sort_order": "asc",
            }
        )
        rows = json.loads(payload) if isinstance(payload, str) else payload
        options: List[Dict[str, Any]] = []
        picked: Optional[Dict[str, Any]] = None
        if isinstance(rows, list):
            hotels = [hotel for hotel in rows if isinstance(hotel, dict)]
            if hotels:
                # 將飯店評分欄位轉成可排序的 float。
                def _rating(hotel: Dict[str, Any]) -> float:
                    rating = hotel.get("rating")
                    if isinstance(rating, (int, float)):
                        return float(rating)
                    if isinstance(rating, str):
                        try:
                            return float(rating)
                        except Exception:
                            return 0.0
                    return 0.0

                # 將飯店價格欄位轉成可排序的 float，缺值時排到最後。
                def _price(hotel: Dict[str, Any]) -> float:
                    price = safe_float_price(hotel.get("price"))
                    return price if price is not None else float("inf")

                # 用評分除以價格估算 CP 值排序分數。
                def _cp(hotel: Dict[str, Any]) -> float:
                    price = _price(hotel)
                    if price <= 0 or price == float("inf"):
                        return 0.0
                    return _rating(hotel) / price

                # 用名稱與地址中的市中心/車站關鍵字估算住宿便利性。
                def _convenience_score(hotel: Dict[str, Any]) -> float:
                    text = f"{hotel.get('name','')} {hotel.get('address','')}".lower()
                    score = 0.0
                    center_keys = [
                        "station", "main station", "downtown", "city center", "city centre",
                        "central", "mrt", "bts", "捷運", "車站", "市中心", "中央",
                    ]
                    for key in center_keys:
                        if key in text:
                            score += 1.0
                    score += _rating(hotel) * 0.1
                    price = _price(hotel)
                    if price < float("inf"):
                        score += max(0.0, 2.0 - (price / 3000.0))
                    return score

                raw_opts = [
                    ("最便宜", min(hotels, key=_price)),
                    ("CP值最高", max(hotels, key=_cp)),
                    ("評價最好", max(hotels, key=_rating)),
                    ("距離當日景點最方便", max(hotels, key=_convenience_score)),
                ]
                seen = set()
                for label, hotel in raw_opts:
                    key = (str(hotel.get("name", "")), safe_float_price(hotel.get("price")) or -1.0)
                    if key in seen:
                        continue
                    seen.add(key)
                    options.append({"label": label, "hotel": hotel})
                picked = options[0]["hotel"] if options else hotels[0]
        if primary_hotel is None and picked is not None:
            primary_hotel = picked
            first_options = options
        price = safe_float_price((picked or {}).get("price")) or 0.0
        estimated = round(price * nights, 2)
        total_hotel_cost += estimated
        hotel_segments.append(
            {
                "segment_id": f"s{idx}",
                "start_day": start_day,
                "end_day": end_day,
                "checkin_date": checkin.strftime("%Y-%m-%d"),
                "checkout_date": checkout.strftime("%Y-%m-%d"),
                "nights": nights,
                "area_hint": dest,
                "hotel": picked or {"name": "（查無可用飯店）", "price": 0},
                "hotel_options": options,
                "estimated_cost": estimated,
            }
        )

    flight_price = safe_float_price((flight or {}).get("price")) or 0.0
    return hotel_segments, first_options, primary_hotel, round(total_hotel_cost + flight_price, 2)


# 處理 `/api/plan_lodging`，在行程定稿後回傳住宿方案與費用摘要。
async def plan_lodging_after_finalize_response(request: PlanLodgingRequest) -> PlanLodgingResponse:
    """行程定稿後才執行住宿規劃（可分段）。"""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return PlanLodgingResponse(status="error", message="OPENAI_API_KEY 未設定")
    if not request.need_hotel:
        return PlanLodgingResponse(
            status="success",
            lodging_mode="no_hotel",
            hotel_segments=[],
            lodging_summary="未包含住宿",
            total_cost=safe_float_price((request.flight or {}).get("price")) or 0.0,
            cost_breakdown="未包含住宿",
            message="你已選擇不查飯店",
        )
    if not request.itinerary:
        return PlanLodgingResponse(status="error", message="請先提供已定稿的 itinerary")

    try:
        total_days = max(int(day.day) for day in request.itinerary if isinstance(day.day, int) and day.day > 0)
    except Exception:
        total_days = len(request.itinerary)
    total_days = max(1, total_days)

    try:
        segments, first_options, primary_hotel, total_cost = build_hotel_segments_after_finalize(
            query=request.query,
            itinerary_days=total_days,
            flight=request.flight,
        )
        mode = "multi_hotel" if len(segments) > 1 else "single_hotel"
        segment_hotel_cost = sum(safe_float_price(item.get("estimated_cost")) or 0.0 for item in segments)
        flight_price = safe_float_price((request.flight or {}).get("price")) or 0.0
        if flight_price > 0:
            breakdown = f"航班 TWD {int(flight_price)} + 住宿 TWD {int(segment_hotel_cost)}"
        else:
            breakdown = f"住宿 TWD {int(segment_hotel_cost)}"
        return PlanLodgingResponse(
            status="success",
            hotel=primary_hotel,
            hotel_options=first_options,
            hotel_segments=segments,
            lodging_mode=mode,
            lodging_summary=(
                f"分段住宿 {len(segments)} 段，共 {sum(int(s.get('nights') or 0) for s in segments)} 晚"
                if mode == "multi_hotel"
                else f"單住宿段（{sum(int(s.get('nights') or 0) for s in segments)} 晚）"
            ),
            total_cost=total_cost,
            cost_breakdown=breakdown,
            message="已依定稿行程產生住宿方案",
        )
    except Exception as exc:
        return PlanLodgingResponse(status="error", message=f"住宿規劃失敗：{str(exc)}")
