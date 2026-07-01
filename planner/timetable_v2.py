"""Timetable skeleton builder for the stateful slot filling v2 flow."""

import re
from typing import Any, Dict, List

from planner.stateful_seed import (
    infer_days_from_stateful_seed,
    infer_seed_activity_category,
    is_full_day_seed_activity,
    is_placeholder_seed_activity,
    seed_activity_slot_hint,
    seed_activity_text,
    stateful_seed_for_state,
)
from planner.timetable import build_time_blocks, resolve_availability_window
from state.model import PlanningState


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
    "十": 10,
}


def _to_minutes(value: Any) -> int:
    text = str(value or "").strip().replace("：", ":")
    if ":" not in text:
        return -1
    try:
        hour, minute = [int(part) for part in text.split(":", 1)]
    except (TypeError, ValueError):
        return -1
    return hour * 60 + minute


def _inside_window(start: str, end: str, window_start: str, window_end: str) -> bool:
    start_min = _to_minutes(start)
    end_min = _to_minutes(end)
    win_start = _to_minutes(window_start)
    win_end = _to_minutes(window_end)
    return start_min >= win_start and end_min <= win_end


def _parse_number_token(token: str) -> int:
    token = str(token or "").strip()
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


def infer_trip_days_v2(current_state: PlanningState, default: int = 5) -> int:
    constraints = current_state.constraints or {}
    for key in ("duration_days", "trip_days", "total_days", "num_days", "days"):
        value = constraints.get(key)
        if isinstance(value, int) and value > 0:
            return max(1, min(value, 14))

    query = current_state.user_query or ""
    for pattern in (
        r"(\d+)\s*天(?:\s*(\d+)\s*夜)?",
        r"([一二兩俩三四五六七八九十]+)\s*天(?:\s*([一二兩俩三四五六七八九十]+)\s*夜)?",
    ):
        match = re.search(pattern, query)
        if match:
            days = _parse_number_token(match.group(1))
            if days > 0:
                return max(1, min(days, 14))

    for pattern in (r"(\d+)\s*夜", r"([一二兩俩三四五六七八九十]+)\s*夜"):
        match = re.search(pattern, query)
        if match:
            nights = _parse_number_token(match.group(1))
            if nights > 0:
                return max(1, min(nights + 1, 14))

    return default


def _seed_days_by_number(seed: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    days = seed.get("days") if isinstance(seed, dict) else []
    by_day: Dict[int, Dict[str, Any]] = {}
    if not isinstance(days, list):
        return by_day
    for index, day_item in enumerate(days, start=1):
        if not isinstance(day_item, dict):
            continue
        try:
            day_num = int(day_item.get("day") or index)
        except (TypeError, ValueError):
            day_num = index
        by_day[day_num] = day_item
    return by_day


def _meal_windows_for_day(available_start: str, available_end: str) -> List[Dict[str, str]]:
    candidates = [
        ("breakfast", "08:00", "09:30"),
        ("lunch", "11:30", "13:30"),
        ("dinner", "17:30", "19:30"),
    ]
    windows: List[Dict[str, str]] = []
    for label, start, end in candidates:
        if _inside_window(start, end, available_start, available_end):
            windows.append({"label": label, "start": start, "end": end})
    return windows


def _normalise_seed_activity(day: int, activity: Dict[str, Any], index: int) -> Dict[str, Any]:
    category = infer_seed_activity_category(activity)
    placeholder = is_placeholder_seed_activity(activity)
    full_day = is_full_day_seed_activity(activity)
    title = str(activity.get("title") or "").strip()
    return {
        "seed_activity_id": f"seed-d{day}-a{index}",
        "day": day,
        "time": str(activity.get("time") or "").strip(),
        "title": title,
        "type": category,
        "slot_hint": seed_activity_slot_hint(activity),
        "location": str(activity.get("location") or "").strip(),
        "why": str(activity.get("why") or "").strip(),
        "placeholder": placeholder,
        "full_day_anchor": full_day,
        "lock_level": "placeholder" if placeholder else ("supporting" if category in {"transport", "backup"} else "anchor"),
        "match_text": seed_activity_text(activity),
    }


def build_timetable_skeleton_v2_for_state(agent: Any, current_state: PlanningState) -> PlanningState:
    """Build v2 day skeletons without mutating the legacy v1 skeleton keys."""
    seed = stateful_seed_for_state(current_state)
    seed_days = _seed_days_by_number(seed)
    total_days = infer_days_from_stateful_seed(current_state) or infer_trip_days_v2(current_state)
    constraints = current_state.constraints or {}
    granularity = int(
        constraints.get("timetable_v2_granularity_minutes")
        or constraints.get("timetable_granularity_minutes")
        or 30
    )
    if granularity not in (30, 60):
        granularity = 30

    available_start, available_end = resolve_availability_window(constraints)
    skeletons: List[Dict[str, Any]] = []
    for day in range(1, total_days + 1):
        day_constraints = dict(constraints)
        day_constraints["timetable_granularity_minutes"] = granularity
        seed_day = seed_days.get(day) or {}
        raw_seed_activities = seed_day.get("activities") if isinstance(seed_day.get("activities"), list) else []
        seed_activities = [
            _normalise_seed_activity(day, activity, index)
            for index, activity in enumerate(raw_seed_activities, start=1)
            if isinstance(activity, dict)
        ]
        skeletons.append(
            {
                "schema_version": "timetable_skeleton_v2",
                "day": day,
                "date": seed_day.get("date"),
                "day_role": "arrival" if day == 1 and total_days > 1 else ("departure" if day == total_days and total_days > 1 else "full"),
                "seed_theme": str(seed_day.get("theme") or f"Day {day}"),
                "seed_activities": seed_activities,
                "availability": {"start": available_start, "end": available_end},
                "meal_windows": _meal_windows_for_day(available_start, available_end),
                "time_blocks": build_time_blocks(
                    day=day,
                    constraints=day_constraints,
                    date=seed_day.get("date"),
                    granularity_minutes=granularity,
                ),
            }
        )

    current_state.constraints["timetable_skeleton_v2"] = skeletons
    current_state.constraints["slot_filling_meta_v2"] = {
        "status": "skeleton_ready",
        "schema_version": "slot_filling_v2",
        "total_days": total_days,
        "stateful_seed_days": len(seed_days),
        "granularity_minutes": granularity,
    }
    return current_state
