"""Deterministic validation for slot filling v2 plans."""

import re
from typing import Any, Dict, List, Tuple

from planner.slot_validation import find_meal_spacing_issues, find_transfer_buffer_issues


BLOCKING_ISSUE_TYPES = {
    "activity_time_invalid",
    "activity_overlap",
    "missing_candidate_id",
    "unknown_candidate_id",
    "unusable_slot",
    "missing_anchor",
    "full_day_too_short",
    "half_day_too_short",
    "missing_meal_break",
    "transfer_buffer_short",
}

MEAL_TYPES = {"meal", "food", "restaurant"}
PLACE_TYPES = {"attraction", "shopping"}
GENERIC_MEAL_SCOPES = {"inside_anchor", "near_anchor", "generic_break"}
MIN_FULL_DAY_MINUTES = 300
MIN_HALF_DAY_MINUTES = 180


def _to_minutes(value: Any) -> int:
    text = str(value or "").strip().replace("：", ":")
    if ":" not in text:
        return -1
    try:
        hour, minute = [int(part) for part in text.split(":", 1)]
    except (TypeError, ValueError):
        return -1
    return hour * 60 + minute


def _duration_minutes(activity: Dict[str, Any]) -> int:
    duration = activity.get("duration_minutes")
    if isinstance(duration, (int, float)) and duration > 0:
        return int(duration)
    start = _to_minutes(activity.get("start"))
    end = _to_minutes(activity.get("end"))
    return max(0, end - start) if start >= 0 and end >= 0 else 0


def _ranges_overlap(start_a: int, end_a: int, start_b: int, end_b: int) -> bool:
    return start_a < end_b and start_b < end_a


def _compact(value: Any) -> str:
    return re.sub(r"[\s　・･\-_—－~～:：,，.。()（）/／|｜]+", "", str(value or "").lower())


def _title_matches(expected: str, actual: str) -> bool:
    expected_compact = _compact(expected)
    actual_compact = _compact(actual)
    if not expected_compact:
        return True
    if expected_compact in actual_compact:
        return True
    trimmed = expected_compact
    for suffix in ("遊覽", "參觀", "探索", "行程", "之旅", "活動", "體驗"):
        suffix_compact = _compact(suffix)
        if trimmed.endswith(suffix_compact):
            trimmed = trimmed[: -len(suffix_compact)]
            break
    for prefix in ("繼續探索", "繼續參觀", "繼續遊覽", "繼續", "前往", "探索", "參觀", "遊覽"):
        prefix_compact = _compact(prefix)
        if trimmed.startswith(prefix_compact):
            trimmed = trimmed[len(prefix_compact):]
            break
    return len(trimmed) >= 2 and trimmed in actual_compact


def _skeleton_by_day(skeletons: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    rows: Dict[int, Dict[str, Any]] = {}
    for index, item in enumerate(skeletons or [], start=1):
        if not isinstance(item, dict):
            continue
        try:
            day = int(item.get("day") or index)
        except (TypeError, ValueError):
            day = index
        rows[day] = item
    return rows


def _candidate_by_id(candidates: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {
        str(item.get("candidate_id")): item
        for item in candidates or []
        if isinstance(item, dict) and item.get("candidate_id")
    }


def _day_activities(day_item: Dict[str, Any]) -> List[Dict[str, Any]]:
    timetable = day_item.get("timetable") if isinstance(day_item.get("timetable"), dict) else {}
    return [item for item in timetable.get("activities") or [] if isinstance(item, dict)]


def _activity_text(activity: Dict[str, Any]) -> str:
    return " ".join(
        str(activity.get(key) or "")
        for key in ("title", "reason", "description", "source_query", "user_intent")
    )


def _is_meal(activity: Dict[str, Any]) -> bool:
    atype = str(activity.get("type") or "").lower()
    text = _activity_text(activity)
    return atype in MEAL_TYPES or any(word in text for word in ("早餐", "午餐", "晚餐", "用餐", "餐廳"))


def _has_lunch_break(activities: List[Dict[str, Any]]) -> bool:
    for activity in activities:
        if not _is_meal(activity):
            continue
        start = _to_minutes(activity.get("start"))
        end = _to_minutes(activity.get("end"))
        if start < 0 or end <= start:
            continue
        if _ranges_overlap(start, end, 11 * 60 + 30, 14 * 60):
            return True
    return False


def _seed_ids(activity: Dict[str, Any]) -> List[str]:
    raw = activity.get("seed_activity_ids")
    if isinstance(raw, list):
        return [str(item) for item in raw if str(item).strip()]
    raw = activity.get("seed_activity_id")
    return [str(raw)] if raw else []


def _matched_seed_ids(activity: Dict[str, Any]) -> List[str]:
    ids = _seed_ids(activity)
    raw = activity.get("matched_seed_activity_ids")
    if isinstance(raw, list):
        ids.extend(str(item) for item in raw if str(item).strip())
    return list(dict.fromkeys(ids))


def _anchor_matched(anchor: Dict[str, Any], activity: Dict[str, Any]) -> bool:
    anchor_id = str(anchor.get("seed_activity_id") or "")
    if anchor_id and anchor_id in _matched_seed_ids(activity):
        return True
    title = str(anchor.get("title") or "")
    return bool(title and _title_matches(title, _activity_text(activity)))


def _block_lookup(skeleton: Dict[str, Any]) -> List[Tuple[int, int, Dict[str, Any]]]:
    blocks: List[Tuple[int, int, Dict[str, Any]]] = []
    for block in skeleton.get("time_blocks") or []:
        if not isinstance(block, dict):
            continue
        start = _to_minutes(block.get("start"))
        end = _to_minutes(block.get("end"))
        if start >= 0 and end > start:
            blocks.append((start, end, block))
    return blocks


def _validate_time_and_slots(
    day: int,
    activities: List[Dict[str, Any]],
    skeleton: Dict[str, Any],
) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    blocks = _block_lookup(skeleton)
    intervals: List[Tuple[int, int, Dict[str, Any]]] = []
    for activity in activities:
        start = _to_minutes(activity.get("start"))
        end = _to_minutes(activity.get("end"))
        if start < 0 or end <= start:
            issues.append(
                {
                    "type": "activity_time_invalid",
                    "day": day,
                    "title": activity.get("title"),
                    "start": activity.get("start"),
                    "end": activity.get("end"),
                    "message": "活動時間格式錯誤或結束時間早於開始時間。",
                }
            )
            continue
        intervals.append((start, end, activity))
        overlapped = [block for block_start, block_end, block in blocks if _ranges_overlap(start, end, block_start, block_end)]
        unusable = [block.get("slot_id") for block in overlapped if not block.get("usable")]
        if unusable:
            issues.append(
                {
                    "type": "unusable_slot",
                    "day": day,
                    "title": activity.get("title"),
                    "occupied_unusable_slot_ids": unusable,
                    "message": "活動使用到不可用時段。",
                }
            )

    intervals.sort(key=lambda item: (item[0], item[1]))
    for previous, current in zip(intervals, intervals[1:]):
        prev_start, prev_end, prev_activity = previous
        cur_start, cur_end, cur_activity = current
        if _ranges_overlap(prev_start, prev_end, cur_start, cur_end):
            issues.append(
                {
                    "type": "activity_overlap",
                    "day": day,
                    "previous_title": prev_activity.get("title"),
                    "current_title": cur_activity.get("title"),
                    "message": "同一天活動時段重疊。",
                }
            )
    return issues


def _validate_candidate_usage(
    day: int,
    activities: List[Dict[str, Any]],
    candidates_by_id: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    for activity in activities:
        atype = str(activity.get("type") or "").lower()
        candidate_id = str(activity.get("candidate_id") or "").strip()
        if candidate_id and candidate_id not in candidates_by_id:
            issues.append(
                {
                    "type": "unknown_candidate_id",
                    "day": day,
                    "title": activity.get("title"),
                    "candidate_id": candidate_id,
                    "message": "活動使用了候選池不存在的 candidate_id。",
                }
            )
            continue
        if atype in PLACE_TYPES and not candidate_id:
            issues.append(
                {
                    "type": "missing_candidate_id",
                    "day": day,
                    "title": activity.get("title"),
                    "message": "景點或購物活動必須對應候選池 candidate_id。",
                }
            )
        if atype == "meal" and not candidate_id and str(activity.get("meal_scope") or "") not in GENERIC_MEAL_SCOPES:
            issues.append(
                {
                    "type": "missing_candidate_id",
                    "day": day,
                    "title": activity.get("title"),
                    "message": "餐食若未對應候選池，必須標示為園區內、附近或通用休息餐。",
                }
            )
    return issues


def _anchor_activities_for_day(skeleton: Dict[str, Any]) -> List[Dict[str, Any]]:
    anchors: List[Dict[str, Any]] = []
    for activity in skeleton.get("seed_activities") or []:
        if not isinstance(activity, dict):
            continue
        if activity.get("lock_level") != "anchor":
            continue
        if str(activity.get("type") or "") not in {"attraction", "meal", "shopping"}:
            continue
        anchors.append(activity)
    return anchors


def _validate_anchors_and_duration(
    day: int,
    activities: List[Dict[str, Any]],
    skeleton: Dict[str, Any],
    candidates_by_id: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    for anchor in _anchor_activities_for_day(skeleton):
        matched = [activity for activity in activities if _anchor_matched(anchor, activity)]
        if not matched:
            issues.append(
                {
                    "type": "missing_anchor",
                    "day": day,
                    "seed_activity_id": anchor.get("seed_activity_id"),
                    "title": anchor.get("title"),
                    "message": "stateful seed 的 anchor 沒有落地到時程表。",
                }
            )
            continue
        if anchor.get("full_day_anchor"):
            duration = sum(_duration_minutes(activity) for activity in matched if not _is_meal(activity))
            if duration < MIN_FULL_DAY_MINUTES:
                issues.append(
                    {
                        "type": "full_day_too_short",
                        "day": day,
                        "seed_activity_id": anchor.get("seed_activity_id"),
                        "title": anchor.get("title"),
                        "scheduled_minutes": duration,
                        "min_minutes": MIN_FULL_DAY_MINUTES,
                        "message": "整天型 anchor 的安排時間不足。",
                    }
                )
            if not _has_lunch_break(activities):
                issues.append(
                    {
                        "type": "missing_meal_break",
                        "day": day,
                        "seed_activity_id": anchor.get("seed_activity_id"),
                        "title": anchor.get("title"),
                        "message": "整天型 anchor 橫跨中午，但沒有安排午餐或園區內用餐。",
                    }
                )

    grouped_by_candidate: Dict[str, List[Dict[str, Any]]] = {}
    for activity in activities:
        candidate_id = str(activity.get("candidate_id") or "")
        if candidate_id:
            grouped_by_candidate.setdefault(candidate_id, []).append(activity)

    full_day_seed_ids = {
        str(anchor.get("seed_activity_id"))
        for anchor in _anchor_activities_for_day(skeleton)
        if anchor.get("full_day_anchor") and anchor.get("seed_activity_id")
    }
    for candidate_id, grouped in grouped_by_candidate.items():
        candidate = candidates_by_id.get(candidate_id) or {}
        candidate_seed_ids = {
            str(seed_id)
            for seed_id in candidate.get("matched_seed_activity_ids") or []
            if str(seed_id).strip()
        }
        if full_day_seed_ids.intersection(candidate_seed_ids):
            continue
        profile = str(candidate.get("duration_profile") or "")
        if profile not in {"full_day", "half_day"}:
            continue
        duration = sum(_duration_minutes(activity) for activity in grouped if not _is_meal(activity))
        min_minutes = MIN_FULL_DAY_MINUTES if profile == "full_day" else MIN_HALF_DAY_MINUTES
        if duration < min_minutes:
            issues.append(
                {
                    "type": "full_day_too_short" if profile == "full_day" else "half_day_too_short",
                    "day": day,
                    "candidate_id": candidate_id,
                    "title": candidate.get("title"),
                    "scheduled_minutes": duration,
                    "min_minutes": min_minutes,
                    "message": "大型候選地點的安排時間不足。",
                }
            )
        requires_meal = bool(candidate.get("requires_meal_break"))
        if requires_meal and duration >= MIN_HALF_DAY_MINUTES and not _has_lunch_break(activities):
            issues.append(
                {
                    "type": "missing_meal_break",
                    "day": day,
                    "candidate_id": candidate_id,
                    "title": candidate.get("title"),
                    "message": "大型候選地點橫跨中午，但沒有安排午餐。",
                }
            )
    return issues


def validate_slot_plan_v2(
    rendered_days: List[Dict[str, Any]],
    skeletons: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
) -> Dict[str, Any]:
    issues: List[Dict[str, Any]] = []
    skeleton_by_day = _skeleton_by_day(skeletons)
    candidates_by_id = _candidate_by_id(candidates)

    for day_item in rendered_days or []:
        if not isinstance(day_item, dict):
            continue
        try:
            day = int(day_item.get("day") or 0)
        except (TypeError, ValueError):
            day = 0
        skeleton = skeleton_by_day.get(day) or {}
        activities = _day_activities(day_item)
        issues.extend(_validate_time_and_slots(day, activities, skeleton))
        issues.extend(_validate_candidate_usage(day, activities, candidates_by_id))
        issues.extend(_validate_anchors_and_duration(day, activities, skeleton, candidates_by_id))

    issues.extend(find_meal_spacing_issues(rendered_days))
    issues.extend(find_transfer_buffer_issues(rendered_days))
    blocking = [issue for issue in issues if issue.get("type") in BLOCKING_ISSUE_TYPES]
    return {
        "status": "ok" if not blocking else "needs_repair",
        "blocking": bool(blocking),
        "issues": issues,
        "blocking_issues": blocking,
    }


def slot_warning_v2(reason: str, validation: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "reason": reason,
        "schema_version": "slot_filling_v2",
        "blocking": bool(validation.get("blocking")),
        "issues": validation.get("issues") or [],
    }
