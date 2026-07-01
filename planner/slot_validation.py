"""Validation helpers for generated timetable slot plans."""

from typing import Any, Dict, List


BLOCKING_ALIGNMENT_ISSUE_TYPES = {"missing_anchor", "missing_seed_day"}
MIN_MEAL_START_GAP_MINUTES = 180
MIN_TRANSFER_BUFFER_MINUTES = 5


def _time_to_minutes(value: Any) -> int:
    text = str(value or "").strip().replace("：", ":")
    if ":" not in text:
        return -1
    try:
        hour, minute = [int(part) for part in text.split(":", 1)]
    except (TypeError, ValueError):
        return -1
    return hour * 60 + minute


def _activity_text(activity: Dict[str, Any]) -> str:
    return " ".join(
        str(activity.get(key) or "")
        for key in ("title", "reason", "user_intent", "description", "source_query")
    )


def _is_meal_activity(activity: Dict[str, Any]) -> bool:
    return str(activity.get("type") or "").lower() == "meal"


def _is_light_meal(activity: Dict[str, Any]) -> bool:
    text = _activity_text(activity).lower()
    return any(
        keyword in text
        for keyword in ("下午茶", "甜點", "咖啡", "cafe", "café", "和菓子", "點心")
    )


def _meal_duration_minutes(activity: Dict[str, Any]) -> int:
    duration = activity.get("duration_minutes")
    if isinstance(duration, (int, float)) and duration > 0:
        return int(duration)
    start = _time_to_minutes(activity.get("start"))
    end = _time_to_minutes(activity.get("end"))
    return max(0, end - start) if start >= 0 and end >= 0 else 0


def _allow_light_meal_after_lunch(activity: Dict[str, Any]) -> bool:
    start = _time_to_minutes(activity.get("start"))
    return _is_light_meal(activity) and start >= 14 * 60 + 30 and _meal_duration_minutes(activity) <= 90


def find_meal_spacing_issues(rendered_days: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Flag back-to-back substantial meal slots inside the same day."""
    issues: List[Dict[str, Any]] = []
    for day_item in rendered_days:
        day = int(day_item.get("day") or 0)
        activities = day_item.get("timetable", {}).get("activities") or []
        meals = []
        for activity in activities:
            if not isinstance(activity, dict) or not _is_meal_activity(activity):
                continue
            start = _time_to_minutes(activity.get("start"))
            if start < 0:
                continue
            meals.append((start, activity))
        meals.sort(key=lambda item: item[0])

        for previous, current in zip(meals, meals[1:]):
            previous_start, previous_activity = previous
            current_start, current_activity = current
            if current_start - previous_start >= MIN_MEAL_START_GAP_MINUTES:
                continue
            if _allow_light_meal_after_lunch(current_activity):
                continue
            issues.append(
                {
                    "type": "meal_spacing",
                    "day": day,
                    "previous_title": previous_activity.get("title"),
                    "previous_start": previous_activity.get("start"),
                    "current_title": current_activity.get("title"),
                    "current_start": current_activity.get("start"),
                    "min_start_gap_minutes": MIN_MEAL_START_GAP_MINUTES,
                    "message": "同一天兩個正餐時段距離太近，容易形成連續用餐。",
                }
            )
    return issues


def _activities_by_id(day_item: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    activities = day_item.get("timetable", {}).get("activities") or []
    return {
        str(activity.get("activity_id")): activity
        for activity in activities
        if isinstance(activity, dict) and activity.get("activity_id")
    }


def find_transfer_buffer_issues(rendered_days: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Flag route legs that do not fit in the scheduled gap between places."""
    issues: List[Dict[str, Any]] = []
    for day_item in rendered_days or []:
        day = int(day_item.get("day") or 0)
        by_id = _activities_by_id(day_item)
        for activity in day_item.get("timetable", {}).get("activities") or []:
            if not isinstance(activity, dict):
                continue
            leg = activity.get("next_route_leg")
            if not isinstance(leg, dict) or not leg.get("ok"):
                continue
            dest = by_id.get(str(leg.get("to_activity_id") or ""))
            if not dest:
                continue
            source_end = _time_to_minutes(activity.get("end"))
            dest_start = _time_to_minutes(dest.get("start"))
            route_min = int(leg.get("duration_min") or 0)
            if source_end < 0 or dest_start < 0 or route_min <= 0:
                continue
            scheduled_gap = dest_start - source_end
            required_gap = route_min + MIN_TRANSFER_BUFFER_MINUTES
            if scheduled_gap < required_gap:
                issues.append(
                    {
                        "type": "transfer_buffer_short",
                        "day": day,
                        "from_title": activity.get("title"),
                        "to_title": dest.get("title"),
                        "from_end": activity.get("end"),
                        "to_start": dest.get("start"),
                        "scheduled_gap_minutes": scheduled_gap,
                        "route_minutes": route_min,
                        "required_gap_minutes": required_gap,
                        "message": "兩個地點之間的排程空檔短於預估交通時間。",
                    }
                )
    return issues


def blocking_alignment_issues(alignment: Dict[str, Any]) -> List[Dict[str, Any]]:
    issues = alignment.get("issues") if isinstance(alignment, dict) else []
    if not isinstance(issues, list):
        return []
    return [
        issue
        for issue in issues
        if isinstance(issue, dict) and issue.get("type") in BLOCKING_ALIGNMENT_ISSUE_TYPES
    ]


def find_blocking_slot_quality_issues(
    rendered_days: List[Dict[str, Any]],
    alignment: Dict[str, Any],
) -> List[Dict[str, Any]]:
    return (
        blocking_alignment_issues(alignment)
        + find_meal_spacing_issues(rendered_days)
        + find_transfer_buffer_issues(rendered_days)
    )


def slot_quality_warning(reason: str, issues: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "reason": reason,
        "issues": issues,
        "blocking": bool(issues),
    }
