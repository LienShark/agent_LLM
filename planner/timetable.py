import re
from typing import Any, Dict, List, Optional, Tuple

from planner.utils import extract_title_from_activity


DEFAULT_TABLE_START = "07:00"
DEFAULT_TABLE_END = "23:00"
DEFAULT_GRANULARITY_MINUTES = 60

WAKE_STYLE_WINDOWS = {
    "late_start": ("10:00", "21:00"),
    "sleep_in": ("10:00", "21:00"),
    "early_bird": ("08:00", "20:00"),
    "normal": ("09:00", "21:00"),
}

TIME_RE = re.compile(r"(?P<hour>\d{1,2})[:：](?P<minute>\d{2})")
TIME_RANGE_RE = re.compile(
    r"(?P<start>\d{1,2}[:：]\d{2})\s*(?:-|~|～|至|到)\s*(?P<end>\d{1,2}[:：]\d{2})"
)


def _to_minutes(hhmm: str) -> int:
    text = str(hhmm or "").strip().replace("：", ":")
    match = TIME_RE.fullmatch(text)
    if not match:
        raise ValueError(f"Invalid time format: {hhmm}")
    hour = int(match.group("hour"))
    minute = int(match.group("minute"))
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError(f"Invalid time value: {hhmm}")
    return hour * 60 + minute


def _to_hhmm(minutes: int) -> str:
    minutes = max(0, min(minutes, 23 * 60 + 59))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _ranges_overlap(start_a: int, end_a: int, start_b: int, end_b: int) -> bool:
    return start_a < end_b and start_b < end_a


def _infer_activity_type(text: str) -> str:
    value = text or ""
    if any(k in value for k in ("大眾運輸", "自駕", "計程車", "步行", "移動", "轉乘", "前往")):
        return "transfer"
    if any(k in value for k in ("早餐", "午餐", "晚餐", "咖啡", "餐", "食", "拉麵", "燒肉", "甜點", "夜市")):
        return "meal"
    if any(k in value for k in ("飯店", "住宿", "酒店", "旅店", "民宿", "check-in", "入住", "休息")):
        return "lodging"
    if any(k in value for k in ("機場", "搭機", "航班", "高鐵", "台鐵", "客運")):
        return "transport"
    return "attraction"


def _default_duration_minutes(activity_type: str) -> int:
    if activity_type == "transfer":
        return 30
    if activity_type == "meal":
        return 75
    if activity_type == "lodging":
        return 45
    if activity_type == "transport":
        return 90
    return 90


def _infer_start_time(text: str, fallback: str) -> str:
    value = text or ""
    match = TIME_RE.search(value)
    if match:
        return f"{int(match.group('hour')):02d}:{int(match.group('minute')):02d}"
    if "早餐" in value or "早上" in value:
        return "08:00"
    if "上午" in value:
        return "09:00"
    if "中午" in value or "午餐" in value:
        return "12:00"
    if "下午" in value:
        return "14:00"
    if "傍晚" in value:
        return "17:00"
    if "晚上" in value or "晚餐" in value:
        return "19:00"
    return fallback


def _extract_time_window(text: str, fallback_start: str, duration_minutes: int) -> Tuple[str, str]:
    value = text or ""
    range_match = TIME_RANGE_RE.search(value)
    if range_match:
        return (
            range_match.group("start").replace("：", ":"),
            range_match.group("end").replace("：", ":"),
        )
    start = _infer_start_time(value, fallback_start)
    return start, _to_hhmm(_to_minutes(start) + duration_minutes)


def _clean_activity_title(text: str) -> str:
    value = str(text or "").strip()
    value = re.sub(r"^•\s*", "", value)
    value = TIME_RANGE_RE.sub("", value, count=1)
    value = TIME_RE.sub("", value, count=1)
    value = re.sub(r"^(上午|中午|下午|傍晚|晚上|早上|早餐|午餐|晚餐)\s*", "", value)
    value = re.sub(r"^[：:\-–—/、\s]+", "", value)
    value = re.sub(r"（.*?）", "", value).strip()
    return value or extract_title_from_activity(text) or str(text or "").strip()


def resolve_availability_window(constraints: Optional[Dict[str, Any]] = None) -> Tuple[str, str]:
    """
    Convert user preference into the usable time window for one travel day.

    Supported inputs:
    - wake_style: late_start | sleep_in | early_bird | normal
    - usable_start / usable_end: explicit overrides
    - available_start / available_end: explicit overrides
    """
    constraints = constraints or {}
    wake_style = str(constraints.get("wake_style") or "normal").strip()
    start, end = WAKE_STYLE_WINDOWS.get(wake_style, WAKE_STYLE_WINDOWS["normal"])
    start = str(constraints.get("usable_start") or constraints.get("available_start") or start)
    end = str(constraints.get("usable_end") or constraints.get("available_end") or end)
    return start, end


def _is_inside_any_blocked_range(
    block_start: int,
    block_end: int,
    blocked_ranges: List[Dict[str, Any]],
) -> Optional[str]:
    for item in blocked_ranges:
        try:
            start = _to_minutes(str(item.get("start")))
            end = _to_minutes(str(item.get("end")))
        except (TypeError, ValueError):
            continue
        if _ranges_overlap(block_start, block_end, start, end):
            return str(item.get("reason") or "blocked_by_user")
    return None


def build_time_blocks(
    day: int,
    constraints: Optional[Dict[str, Any]] = None,
    date: Optional[str] = None,
    table_start: str = DEFAULT_TABLE_START,
    table_end: str = DEFAULT_TABLE_END,
    granularity_minutes: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Build the empty timetable grid for a day.

    `usable` means the slot is allowed for planning. This is intentionally
    separate from `activity_id`, because a slot can be usable but empty.
    """
    constraints = constraints or {}
    granularity = int(
        granularity_minutes
        or constraints.get("timetable_granularity_minutes")
        or DEFAULT_GRANULARITY_MINUTES
    )
    if granularity not in (30, 60):
        raise ValueError("Timetable granularity must be 30 or 60 minutes")

    available_start, available_end = resolve_availability_window(constraints)
    available_start_min = _to_minutes(available_start)
    available_end_min = _to_minutes(available_end)
    current = _to_minutes(str(constraints.get("table_start") or table_start))
    end = _to_minutes(str(constraints.get("table_end") or table_end))
    blocked_ranges = constraints.get("blocked_time_ranges") or []
    if not isinstance(blocked_ranges, list):
        blocked_ranges = []

    blocks: List[Dict[str, Any]] = []
    while current < end:
        block_end = min(current + granularity, end)
        usable = current >= available_start_min and block_end <= available_end_min
        reason = None if usable else "outside_user_available_window"
        blocked_reason = _is_inside_any_blocked_range(current, block_end, blocked_ranges)
        if blocked_reason:
            usable = False
            reason = blocked_reason

        start_label = _to_hhmm(current)
        end_label = _to_hhmm(block_end)
        blocks.append(
            {
                "slot_id": f"day{day}-{start_label.replace(':', '')}",
                "day": day,
                "date": date,
                "start": start_label,
                "end": end_label,
                "granularity_minutes": granularity,
                "usable": usable,
                "block_reason": reason,
                "activity_id": None,
                "overlap_activity_ids": [],
            }
        )
        current = block_end
    return blocks


def build_empty_timetable(
    day: int,
    constraints: Optional[Dict[str, Any]] = None,
    date: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "day": day,
        "date": date,
        "time_blocks": build_time_blocks(day=day, constraints=constraints, date=date),
        "activities": [],
    }


def activities_to_timetable(
    day: int,
    activities: List[Any],
    constraints: Optional[Dict[str, Any]] = None,
    date: Optional[str] = None,
    poi_opening_hours: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Convert legacy activity strings into a structured timetable.

    This lets the current app keep returning `activities` while the backend
    starts gaining a real slot table for validators and repair modules.
    """
    constraints = constraints or {}
    opening_hours = poi_opening_hours or {}
    timetable = build_empty_timetable(day=day, constraints=constraints, date=date)
    cursor = resolve_availability_window(constraints)[0]
    scheduled: List[Dict[str, Any]] = []

    for index, raw_activity in enumerate(activities or [], start=1):
        raw_text = str(raw_activity).strip()
        if not raw_text:
            continue

        activity_type = _infer_activity_type(raw_text)
        start, end = _extract_time_window(
            raw_text,
            fallback_start=cursor,
            duration_minutes=_default_duration_minutes(activity_type),
        )
        title = _clean_activity_title(raw_text)
        activity_id = f"day{day}-a{index}"
        activity = {
            "activity_id": activity_id,
            "day": day,
            "title": title,
            "type": activity_type,
            "start": start,
            "end": end,
            "duration_minutes": max(0, _to_minutes(end) - _to_minutes(start)),
            "raw_text": raw_text,
            "candidate_id": None,
            "source": "legacy_activity_text",
            "constraints": {
                "opening_hours_known": title in opening_hours,
                "opening_hours": opening_hours.get(title),
                "fits_user_availability": True,
                "occupied_unusable_slot_ids": [],
            },
        }
        scheduled.append(activity)
        cursor = end

    activity_by_id = {item["activity_id"]: item for item in scheduled}
    for activity in scheduled:
        activity_start = _to_minutes(activity["start"])
        activity_end = _to_minutes(activity["end"])
        for block in timetable["time_blocks"]:
            block_start = _to_minutes(block["start"])
            block_end = _to_minutes(block["end"])
            if not _ranges_overlap(block_start, block_end, activity_start, activity_end):
                continue
            if block["activity_id"] is None:
                block["activity_id"] = activity["activity_id"]
            else:
                block["overlap_activity_ids"].append(activity["activity_id"])
            if not block["usable"]:
                target = activity_by_id.get(activity["activity_id"])
                if target is not None:
                    target["constraints"]["fits_user_availability"] = False
                    target["constraints"]["occupied_unusable_slot_ids"].append(block["slot_id"])

    timetable["activities"] = scheduled
    return timetable


def attach_timetables_to_itinerary(
    itinerary: List[Dict[str, Any]],
    constraints: Optional[Dict[str, Any]] = None,
    poi_opening_hours: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Return a copy of itinerary days with a `timetable` field attached.
    """
    out: List[Dict[str, Any]] = []
    for index, item in enumerate(itinerary or [], start=1):
        if not isinstance(item, dict):
            continue
        day = int(item.get("day") or index)
        activities = item.get("activities", [])
        if not isinstance(activities, list):
            activities = []
        copied = dict(item)
        copied["timetable"] = activities_to_timetable(
            day=day,
            activities=activities,
            constraints=constraints,
            poi_opening_hours=poi_opening_hours,
        )
        out.append(copied)
    return out
