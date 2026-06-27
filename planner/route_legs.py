import math
from typing import Any, Dict, List, Optional, Tuple


_PLACE_ACTIVITY_TYPES = {"attraction", "meal", "shopping", "lodging"}
_NON_PLACE_TYPES = {"transfer", "transport", "rest"}


def _to_float(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)):
        try:
            return float(value)
        except Exception:
            return None
    if isinstance(value, str) and value.strip():
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _activity_coord(activity: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    lat = _to_float(activity.get("latitude"))
    lon = _to_float(activity.get("longitude"))
    if lat is None or lon is None:
        candidate = activity.get("candidate") if isinstance(activity.get("candidate"), dict) else {}
        lat = _to_float(candidate.get("latitude"))
        lon = _to_float(candidate.get("longitude"))
    if lat is None or lon is None:
        return None
    return lat, lon


def _time_to_minutes(value: Any) -> int:
    text = str(value or "").replace("：", ":")
    if ":" not in text:
        return 24 * 60
    hour, minute = text.split(":", 1)
    try:
        return int(hour) * 60 + int(minute[:2])
    except ValueError:
        return 24 * 60


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def _is_place_activity(activity: Dict[str, Any]) -> bool:
    if not isinstance(activity, dict):
        return False
    atype = str(activity.get("type") or "").strip()
    if atype in _NON_PLACE_TYPES:
        return False
    if atype in _PLACE_ACTIVITY_TYPES:
        return bool(activity.get("title"))
    return bool(activity.get("candidate_id") and activity.get("title"))


def _estimate_duration_min(distance_km: float, transport_pref: str) -> tuple[float, str]:
    mode = (transport_pref or "public").strip().lower()
    if distance_km <= 0.25:
        return 5.0, "walk_estimate"
    if mode == "drive":
        # City travel: parking/signals make short trips slower than pure road speed.
        return distance_km / 35.0 * 60.0 + 8.0, "drive_estimate"
    if mode == "mixed":
        return distance_km / 30.0 * 60.0 + 10.0, "mixed_estimate"
    if distance_km <= 1.2:
        return distance_km / 4.5 * 60.0 + 3.0, "walk_estimate"
    # Public-transit approximation without a paid transit API.
    return distance_km / 22.0 * 60.0 + 14.0, "public_transit_estimate"


def _confidence(distance_km: float, has_coords: bool) -> str:
    if not has_coords:
        return "low"
    if distance_km <= 80:
        return "medium"
    return "low"


def build_route_legs_for_timetable(
    timetable: Dict[str, Any],
    *,
    transport_pref: str = "public",
) -> List[Dict[str, Any]]:
    activities = [
        activity for activity in (timetable.get("activities") or [])
        if _is_place_activity(activity)
    ]
    activities.sort(key=lambda item: (_time_to_minutes(item.get("start")), str(item.get("activity_id") or "")))

    legs: List[Dict[str, Any]] = []
    for index in range(len(activities) - 1):
        src = activities[index]
        dst = activities[index + 1]
        src_coord = _activity_coord(src)
        dst_coord = _activity_coord(dst)
        base = {
            "from_activity_id": src.get("activity_id"),
            "to_activity_id": dst.get("activity_id"),
            "from": src.get("title"),
            "to": dst.get("title"),
            "mode": transport_pref or "public",
        }
        if not src_coord or not dst_coord:
            legs.append(
                {
                    **base,
                    "ok": False,
                    "confidence": "low",
                    "method": "missing_coordinates",
                    "warning": "缺少經緯度，暫無法估算此段距離。",
                }
            )
            continue

        lat1, lon1 = src_coord
        lat2, lon2 = dst_coord
        distance_km = round(_haversine_km(lat1, lon1, lat2, lon2), 2)
        duration_min, method = _estimate_duration_min(distance_km, transport_pref)
        warning = None
        if distance_km >= 80:
            warning = "距離偏長，建議檢查是否跨城市或需改排為整日移動。"
        elif distance_km >= 35:
            warning = "距離較長，建議保留較多交通緩衝。"

        legs.append(
            {
                **base,
                "ok": True,
                "distance_km": distance_km,
                "duration_min": int(round(duration_min)),
                "method": method,
                "confidence": _confidence(distance_km, True),
                "warning": warning,
                "from_latitude": lat1,
                "from_longitude": lon1,
                "to_latitude": lat2,
                "to_longitude": lon2,
            }
        )
    return legs


def annotate_timetable_route_legs(
    timetable: Dict[str, Any],
    *,
    transport_pref: str = "public",
) -> Dict[str, Any]:
    copied = dict(timetable or {})
    activities = [dict(item) for item in copied.get("activities") or []]
    copied["activities"] = activities

    legs = build_route_legs_for_timetable(copied, transport_pref=transport_pref)
    leg_by_from_id = {str(leg.get("from_activity_id")): leg for leg in legs if leg.get("from_activity_id")}
    for activity in activities:
        leg = leg_by_from_id.get(str(activity.get("activity_id")))
        if leg:
            activity["next_route_leg"] = leg

    ok_legs = [leg for leg in legs if leg.get("ok")]
    copied["route_legs"] = legs
    copied["total_route_distance_km"] = round(sum(float(leg.get("distance_km") or 0) for leg in ok_legs), 2)
    copied["estimated_transfer_minutes"] = int(sum(int(leg.get("duration_min") or 0) for leg in ok_legs))
    copied["route_warnings"] = [leg["warning"] for leg in legs if leg.get("warning")]
    return copied


def annotate_creative_plan_route_legs(
    creative_plan: Dict[str, Any],
    *,
    transport_pref: str = "public",
) -> Dict[str, Any]:
    copied = dict(creative_plan or {})
    itinerary: List[Dict[str, Any]] = []
    for day_item in copied.get("itinerary") or []:
        if not isinstance(day_item, dict):
            continue
        day_copy = dict(day_item)
        timetable = day_copy.get("timetable")
        if isinstance(timetable, dict):
            day_copy["timetable"] = annotate_timetable_route_legs(
                timetable,
                transport_pref=transport_pref,
            )
        itinerary.append(day_copy)
    copied["itinerary"] = itinerary
    return copied


def format_route_legs_summary(route_legs: List[Dict[str, Any]]) -> str:
    lines = []
    for leg in route_legs or []:
        if not leg.get("ok"):
            continue
        lines.append(
            f"{leg.get('from')} → {leg.get('to')}：約 {leg.get('distance_km')} km，"
            f"預估 {leg.get('duration_min')} 分鐘"
        )
    return "\n".join(lines)
