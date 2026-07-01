"""LLM-first timetable slot filling v2.

V2 keeps the LLM responsible for flexible itinerary layout while deterministic
validators enforce grounding, durations, meals, and timetable correctness.
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from planner.route_legs import annotate_creative_plan_route_legs
from planner.slot_constraints_v2 import slot_warning_v2, validate_slot_plan_v2
from planner.slot_filling import (
    _build_candidate_pool as build_candidate_pool_v1,
    _candidate_pool_limit as candidate_pool_limit_v1,
    _extract_json_object,
)
from planner.stateful_seed import stateful_seed_for_state
from planner.timetable_v2 import build_timetable_skeleton_v2_for_state
from state.model import PlanningState


FULL_DAY_HINTS = (
    "主題樂園",
    "遊樂園",
    "樂園",
    "大型園區",
    "影城",
    "滑雪",
    "雪場",
    "雪上",
    "themepark",
    "amusementpark",
    "resort",
    "skiresort",
    "snowpark",
    "legoland",
    "disney",
    "universalstudios",
    "ghiblipark",
)
HALF_DAY_HINTS = (
    "水族館",
    "動物園",
    "博物館",
    "美術館",
    "科學館",
    "展覽館",
    "展覽",
    "植物園",
    "outlet",
)
ANCHOR_ALIAS_GROUPS = (
    ("吉卜力公園", "吉卜力", "ghibli park", "ghibli", "ジブリパーク", "ジブリ"),
    ("樂高樂園", "legoland", "lego land"),
)
MEAL_HINTS = ("早餐", "午餐", "晚餐", "餐廳", "料理", "拉麵", "燒肉", "咖啡", "甜點", "food", "restaurant")


def _compact(value: Any) -> str:
    return re.sub(r"[\s　・･\-_—－~～:：,，.。()（）/／|｜]+", "", str(value or "").lower())


def _time_to_minutes(value: Any) -> int:
    text = str(value or "").strip().replace("：", ":")
    if ":" not in text:
        return -1
    try:
        hour, minute = [int(part) for part in text.split(":", 1)]
    except (TypeError, ValueError):
        return -1
    return hour * 60 + minute


def _ranges_overlap(start_a: int, end_a: int, start_b: int, end_b: int) -> bool:
    return start_a < end_b and start_b < end_a


def _candidate_text(candidate: Dict[str, Any]) -> str:
    return " ".join(
        str(candidate.get(key) or "")
        for key in ("title", "type", "interest", "category", "source_query", "user_intent", "snippet", "address")
    )


def _duration_profile_for_text(text: str, category: str = "") -> Dict[str, Any]:
    compact = _compact(text)
    category = str(category or "").lower()
    if category == "meal" or any(_compact(word) in compact for word in MEAL_HINTS):
        return {
            "duration_profile": "meal",
            "min_minutes": 45,
            "preferred_minutes": 75,
            "max_minutes": 120,
            "requires_meal_break": False,
        }
    if any(_compact(word) in compact for word in FULL_DAY_HINTS):
        return {
            "duration_profile": "full_day",
            "min_minutes": 300,
            "preferred_minutes": 390,
            "max_minutes": 540,
            "requires_meal_break": True,
        }
    if any(_compact(word) in compact for word in HALF_DAY_HINTS):
        return {
            "duration_profile": "half_day",
            "min_minutes": 180,
            "preferred_minutes": 240,
            "max_minutes": 360,
            "requires_meal_break": False,
        }
    if category == "shopping":
        return {
            "duration_profile": "standard",
            "min_minutes": 60,
            "preferred_minutes": 120,
            "max_minutes": 180,
            "requires_meal_break": False,
        }
    return {
        "duration_profile": "standard",
        "min_minutes": 60,
        "preferred_minutes": 90,
        "max_minutes": 180,
        "requires_meal_break": False,
    }


def _duration_profile_for_seed(seed_activity: Dict[str, Any]) -> Dict[str, Any]:
    if seed_activity.get("full_day_anchor"):
        return {
            "duration_profile": "full_day",
            "min_minutes": 300,
            "preferred_minutes": 390,
            "max_minutes": 540,
            "requires_meal_break": True,
        }
    return _duration_profile_for_text(
        " ".join(str(seed_activity.get(key) or "") for key in ("title", "type", "location", "why", "match_text")),
        str(seed_activity.get("type") or ""),
    )


def _anchor_terms(value: Any) -> List[str]:
    compact = _compact(value)
    if not compact:
        return []
    terms = [compact]
    for suffix in ("遊覽", "參觀", "探索", "行程", "之旅", "活動", "體驗"):
        suffix_compact = _compact(suffix)
        if compact.endswith(suffix_compact):
            trimmed = compact[: -len(suffix_compact)]
            if len(trimmed) >= 2:
                terms.append(trimmed)
    for prefix in ("繼續探索", "繼續參觀", "繼續遊覽", "繼續", "前往", "探索", "參觀", "遊覽"):
        prefix_compact = _compact(prefix)
        if compact.startswith(prefix_compact):
            trimmed = compact[len(prefix_compact):]
            if len(trimmed) >= 2:
                terms.append(trimmed)
    for group in ANCHOR_ALIAS_GROUPS:
        aliases = [_compact(alias) for alias in group]
        if any(alias and alias in compact for alias in aliases):
            terms.extend(alias for alias in aliases if alias)
    return list(dict.fromkeys(term for term in terms if len(term) >= 2))


def _candidate_matches_seed(candidate: Dict[str, Any], seed_activity: Dict[str, Any]) -> bool:
    text = _compact(_candidate_text(candidate))
    seed_text = " ".join(str(seed_activity.get(key) or "") for key in ("title", "location", "match_text"))
    return any(term in text for term in _anchor_terms(seed_text))


def _seed_activity_profiles_by_day(skeletons: List[Dict[str, Any]]) -> Dict[int, List[Dict[str, Any]]]:
    out: Dict[int, List[Dict[str, Any]]] = {}
    for skeleton in skeletons or []:
        if not isinstance(skeleton, dict):
            continue
        day = int(skeleton.get("day") or 0)
        rows = []
        for activity in skeleton.get("seed_activities") or []:
            if not isinstance(activity, dict):
                continue
            profiled = dict(activity)
            profiled.update(_duration_profile_for_seed(activity))
            rows.append(profiled)
        out[day] = rows
    return out


def _enrich_candidates_for_v2(
    candidates: List[Dict[str, Any]],
    skeletons: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    seed_activities = [
        activity
        for rows in _seed_activity_profiles_by_day(skeletons).values()
        for activity in rows
        if isinstance(activity, dict) and activity.get("lock_level") == "anchor"
    ]
    enriched: List[Dict[str, Any]] = []
    for candidate in candidates or []:
        if not isinstance(candidate, dict):
            continue
        item = dict(candidate)
        profile = _duration_profile_for_text(_candidate_text(candidate), str(candidate.get("type") or ""))
        matched_seed_ids = [
            str(seed.get("seed_activity_id"))
            for seed in seed_activities
            if seed.get("seed_activity_id") and _candidate_matches_seed(candidate, seed)
        ]
        if matched_seed_ids:
            full_day_seed = next(
                (seed for seed in seed_activities if seed.get("seed_activity_id") in matched_seed_ids and seed.get("duration_profile") == "full_day"),
                None,
            )
            if full_day_seed:
                profile = _duration_profile_for_seed(full_day_seed)
        item.update(profile)
        item["matched_seed_activity_ids"] = matched_seed_ids
        enriched.append(item)
    return enriched


def _slot_ids_for_activity(blocks: List[Dict[str, Any]], start: str, end: str) -> List[str]:
    start_min = _time_to_minutes(start)
    end_min = _time_to_minutes(end)
    if start_min < 0 or end_min <= start_min:
        return []
    slot_ids: List[str] = []
    for block in blocks or []:
        block_start = _time_to_minutes(block.get("start"))
        block_end = _time_to_minutes(block.get("end"))
        if block_start >= 0 and block_end > block_start and _ranges_overlap(start_min, end_min, block_start, block_end):
            slot_ids.append(str(block.get("slot_id")))
    return slot_ids


def _attach_activities_to_blocks(
    blocks: List[Dict[str, Any]],
    activities: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    out = [dict(block) for block in blocks or []]
    for activity in activities:
        activity_id = str(activity.get("activity_id") or "")
        for block in out:
            if block.get("slot_id") not in set(activity.get("occupied_slot_ids") or []):
                continue
            if block.get("activity_id") is None:
                block["activity_id"] = activity_id
            else:
                overlaps = block.setdefault("overlap_activity_ids", [])
                if activity_id not in overlaps:
                    overlaps.append(activity_id)
    return out


def _candidate_payload(candidate: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not candidate:
        return None
    keys = (
        "candidate_id",
        "title",
        "type",
        "address",
        "rating",
        "reviews",
        "opening_hours",
        "open_state",
        "latitude",
        "longitude",
        "place_id",
        "link",
        "thumbnail",
        "duration_profile",
        "preferred_minutes",
    )
    return {key: candidate.get(key) for key in keys if candidate.get(key) is not None}


def _normalise_llm_activity(
    *,
    raw: Dict[str, Any],
    day: int,
    index: int,
    blocks: List[Dict[str, Any]],
    candidates_by_id: Dict[str, Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    start = str(raw.get("start") or "").strip().replace("：", ":")
    end = str(raw.get("end") or "").strip().replace("：", ":")
    if _time_to_minutes(start) < 0 or _time_to_minutes(end) <= _time_to_minutes(start):
        return None
    candidate_id = str(raw.get("candidate_id") or "").strip()
    candidate = candidates_by_id.get(candidate_id) if candidate_id else None
    title = str(raw.get("title") or (candidate or {}).get("title") or "").strip()
    if not title:
        return None
    activity_type = str(raw.get("type") or (candidate or {}).get("type") or "attraction").strip()
    occupied_slot_ids = _slot_ids_for_activity(blocks, start, end)
    occupied_blocks = [block for block in blocks if block.get("slot_id") in occupied_slot_ids]
    unusable = [block.get("slot_id") for block in occupied_blocks if not block.get("usable")]
    seed_ids = raw.get("seed_activity_ids")
    if not isinstance(seed_ids, list):
        seed_ids = [raw.get("seed_activity_id")] if raw.get("seed_activity_id") else []
    matched_seed_ids = list(seed_ids)
    if candidate and isinstance(candidate.get("matched_seed_activity_ids"), list):
        matched_seed_ids.extend(candidate.get("matched_seed_activity_ids") or [])
    matched_seed_ids = list(dict.fromkeys(str(item) for item in matched_seed_ids if str(item or "").strip()))
    duration_profile = str(raw.get("duration_profile") or (candidate or {}).get("duration_profile") or "standard")
    return {
        "activity_id": str(raw.get("activity_id") or f"day{day}-a{index}"),
        "day": day,
        "candidate_id": candidate_id or None,
        "title": title,
        "type": activity_type,
        "start": start,
        "end": end,
        "duration_minutes": _time_to_minutes(end) - _time_to_minutes(start),
        "occupied_slot_ids": occupied_slot_ids,
        "source": "llm_slot_filling_v2",
        "reason": str(raw.get("reason") or "").strip(),
        "duration_profile": duration_profile,
        "seed_activity_ids": matched_seed_ids,
        "matched_seed_activity_ids": matched_seed_ids,
        "meal_scope": raw.get("meal_scope"),
        "candidate": _candidate_payload(candidate),
        "address": (candidate or {}).get("address"),
        "rating": (candidate or {}).get("rating"),
        "reviews": (candidate or {}).get("reviews"),
        "review_summary": raw.get("review_summary"),
        "latitude": (candidate or {}).get("latitude"),
        "longitude": (candidate or {}).get("longitude"),
        "place_id": (candidate or {}).get("place_id"),
        "source_query": (candidate or {}).get("source_query"),
        "user_intent": (candidate or {}).get("user_intent"),
        "thumbnail": (candidate or {}).get("thumbnail"),
        "description": str(raw.get("description") or (candidate or {}).get("snippet") or "").strip() or None,
        "constraints": {
            "fits_user_availability": not bool(unusable),
            "occupied_unusable_slot_ids": unusable,
            "opening_hours_known": bool((candidate or {}).get("opening_hours")),
            "opening_hours": (candidate or {}).get("opening_hours"),
        },
    }


def _legacy_lines(activities: List[Dict[str, Any]]) -> List[str]:
    return [
        f"{activity.get('start')}-{activity.get('end')} {activity.get('title')}"
        for activity in activities
        if activity.get("start") and activity.get("end") and activity.get("title")
    ]


def _render_creative_plan_v2(
    *,
    current_state: PlanningState,
    llm_plan: Dict[str, Any],
    skeletons: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    candidates_by_id = {
        str(candidate.get("candidate_id")): candidate
        for candidate in candidates
        if isinstance(candidate, dict) and candidate.get("candidate_id")
    }
    plan_days = llm_plan.get("itinerary") if isinstance(llm_plan.get("itinerary"), list) else []
    plan_by_day: Dict[int, Dict[str, Any]] = {}
    for index, item in enumerate(plan_days, start=1):
        if not isinstance(item, dict):
            continue
        try:
            day = int(item.get("day") or index)
        except (TypeError, ValueError):
            day = index
        plan_by_day[day] = item

    rendered_days: List[Dict[str, Any]] = []
    for skeleton in skeletons:
        day = int(skeleton.get("day") or len(rendered_days) + 1)
        source_day = plan_by_day.get(day) or {}
        raw_activities = source_day.get("activities") if isinstance(source_day.get("activities"), list) else []
        activities: List[Dict[str, Any]] = []
        for index, raw_activity in enumerate(raw_activities, start=1):
            if not isinstance(raw_activity, dict):
                continue
            activity = _normalise_llm_activity(
                raw=raw_activity,
                day=day,
                index=index,
                blocks=skeleton.get("time_blocks") or [],
                candidates_by_id=candidates_by_id,
            )
            if activity:
                activities.append(activity)
        activities.sort(key=lambda item: _time_to_minutes(item.get("start")))
        rendered_days.append(
            {
                "day": day,
                "theme": str(source_day.get("theme") or skeleton.get("seed_theme") or f"Day {day}"),
                "activities": _legacy_lines(activities),
                "timetable": {
                    "day": day,
                    "date": skeleton.get("date"),
                    "time_blocks": _attach_activities_to_blocks(skeleton.get("time_blocks") or [], activities),
                    "activities": activities,
                },
            }
        )

    creative_plan = {
        "title": str(llm_plan.get("title") or "依 V2 時程表產生的旅遊行程"),
        "summary": str(llm_plan.get("summary") or "V2 使用 stateful seed、候選池與 duration profile 填入時程表。"),
        "chosen_option": {
            "date_range": (current_state.final_itinerary or {}).get("date_range"),
            "total_cost": (current_state.final_itinerary or {}).get("total_cost"),
            "currency": (current_state.final_itinerary or {}).get("currency"),
        },
        "itinerary": rendered_days,
        "tips": str(llm_plan.get("tips") or ""),
        "warnings": llm_plan.get("warnings") if isinstance(llm_plan.get("warnings"), list) else [],
        "schema_version": "slot_filling_v2",
    }
    annotated = annotate_creative_plan_route_legs(
        creative_plan,
        transport_pref=str((current_state.constraints or {}).get("transport_pref") or "public"),
    )
    validation = validate_slot_plan_v2(annotated.get("itinerary") or [], skeletons, candidates)
    alignment_issues = [
        issue
        for issue in validation.get("issues") or []
        if isinstance(issue, dict) and issue.get("type") in {"missing_anchor"}
    ]
    annotated["stateful_seed_alignment"] = {
        "status": "ok" if not alignment_issues else "needs_review",
        "issues": alignment_issues,
        "schema_version": "stateful_seed_alignment_v2",
    }
    annotated["slot_filling_validation"] = validation
    annotated["slot_filling_warnings"] = list(annotated.get("warnings") or [])
    if validation.get("issues"):
        annotated["slot_filling_warnings"].append(slot_warning_v2("v2_validation", validation))
    return (None if validation.get("blocking") else annotated), validation


def _prompt_payload(
    current_state: PlanningState,
    skeletons: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    previous_plan: Optional[Dict[str, Any]] = None,
    validation: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    candidate_fields = (
        "candidate_id",
        "title",
        "type",
        "category",
        "user_intent",
        "source_query",
        "snippet",
        "address",
        "rating",
        "reviews",
        "opening_hours",
        "open_state",
        "duration_profile",
        "min_minutes",
        "preferred_minutes",
        "max_minutes",
        "requires_meal_break",
        "matched_seed_activity_ids",
    )
    compact_candidates = [
        {key: candidate.get(key) for key in candidate_fields if candidate.get(key) not in (None, "", [])}
        for candidate in candidates
    ]
    return {
        "user_query": current_state.user_query,
        "best_option": current_state.final_itinerary,
        "stateful_seed": stateful_seed_for_state(current_state) or None,
        "trip_options": {
            "transport_pref": (current_state.constraints or {}).get("transport_pref", "public"),
            "pace": (current_state.constraints or {}).get("pace", "normal"),
            "dietary_notes": (current_state.constraints or {}).get("dietary_notes") or "",
            "travel_with_kids": bool((current_state.constraints or {}).get("travel_with_kids")),
            "travel_with_seniors": bool((current_state.constraints or {}).get("travel_with_seniors")),
        },
        "time_tables": [
            {
                "day": skeleton.get("day"),
                "day_role": skeleton.get("day_role"),
                "seed_theme": skeleton.get("seed_theme"),
                "availability": skeleton.get("availability"),
                "meal_windows": skeleton.get("meal_windows") or [],
                "seed_activities": skeleton.get("seed_activities") or [],
                "time_blocks": [
                    {
                        "slot_id": block.get("slot_id"),
                        "start": block.get("start"),
                        "end": block.get("end"),
                        "usable": block.get("usable"),
                        "block_reason": block.get("block_reason"),
                    }
                    for block in skeleton.get("time_blocks") or []
                ],
            }
            for skeleton in skeletons
        ],
        "candidate_pool": compact_candidates,
        "duration_policy": {
            "short_visit": "45-75 分鐘，適合路過、小景點或單一拍照點。",
            "standard": "60-180 分鐘，一般景點、購物或街區散步。",
            "half_day": "至少 180 分鐘，水族館、動物園、大型博物館或展覽。",
            "full_day": "至少 300 分鐘，主題樂園、遊樂園、雪場、大型園區；跨中午必須安排午餐。",
            "meal": "45-120 分鐘，需落在合理餐期；若沒有真實餐廳候選，可用園區內/附近午餐但不可捏造店名。",
        },
        "previous_plan": previous_plan,
        "validation_issues": (validation or {}).get("blocking_issues") or [],
    }


SLOT_FILLING_SYSTEM_PROMPT_V2 = """你是 travel timetable slot filling v2 agent。你的工作是把 stateful seed 和 candidate_pool 填入時程表，而不是重新發明行程。

核心原則：
- stateful seed 的 anchor 要優先保留在同一天；placeholder 才能用候選池替換。
- attraction/shopping 必須使用 candidate_pool 裡的 candidate_id，不可捏造景點。
- meal 優先使用 candidate_pool 的餐廳；若大型園區或雪場跨中午但沒有合適餐廳候選，可以新增 generic 午餐，title 必須像「園區內午餐（需現場確認）」或「附近午餐（需查證）」，candidate_id=null，meal_scope=inside_anchor 或 near_anchor。
- duration_profile 是強提示，但你可以依常識微調；若 candidate 或 seed 是 full_day，請拆成前段、午餐、後段，不要只給單一長活動。
- full_day 至少 300 分鐘，half_day 至少 180 分鐘。主題樂園、遊樂園、雪場、大型園區通常不能只排 90 分鐘。
- 活動只能放在 usable=true 的 time_blocks。避免重疊，並在地點之間保留合理交通緩衝。
- 請充分運用 LLM 彈性：可調整順序、插入午餐/休息/交通，但不得讓 anchor 消失。

輸出純 JSON，不含 Markdown。格式：
{{
  "title": "...",
  "summary": "...",
  "itinerary": [
    {{
      "day": 1,
      "theme": "...",
      "activities": [
        {{
          "activity_id": "day1-a1",
          "candidate_id": "attraction_001",
          "seed_activity_ids": ["seed-d1-a1"],
          "title": "候選池中的名稱或園區內午餐（需現場確認）",
          "type": "attraction",
          "duration_profile": "standard|half_day|full_day|meal",
          "meal_scope": null,
          "start": "10:00",
          "end": "12:00",
          "reason": "對應哪個需求、為什麼這樣安排"
        }}
      ]
    }}
  ],
  "tips": "...",
  "warnings": []
}}"""


def _invoke_llm_plan(
    agent: Any,
    payload: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", SLOT_FILLING_SYSTEM_PROMPT_V2),
            ("human", "{input_json}"),
        ]
    )
    text_llm = getattr(agent, "text_llm", getattr(agent, "llm", None))
    if text_llm is None:
        return None
    raw = (prompt | text_llm | StrOutputParser()).invoke(
        {"input_json": json.dumps(payload, ensure_ascii=False)}
    )
    return _extract_json_object(raw)


def fill_timetable_slots_v2_for_state(agent: Any, current_state: PlanningState) -> PlanningState:
    if "error" in (current_state.final_itinerary or {}):
        return current_state

    skeletons = current_state.constraints.get("timetable_skeleton_v2")
    if not isinstance(skeletons, list) or not skeletons:
        current_state = build_timetable_skeleton_v2_for_state(agent, current_state)
        skeletons = current_state.constraints.get("timetable_skeleton_v2", [])

    candidate_limit = candidate_pool_limit_v1(len(skeletons))
    raw_candidates = build_candidate_pool_v1(current_state, limit=candidate_limit)
    candidates = _enrich_candidates_for_v2(raw_candidates, skeletons)
    current_state.constraints["candidate_pool_v2"] = candidates
    if not candidates:
        current_state.constraints.setdefault("slot_filling_warnings", []).append(
            {
                "reason": "slot_filling_v2_no_candidates",
                "message": "candidate_pool_v2 為空，planning_service 可 fallback 到 V1。",
            }
        )
        return current_state

    try:
        payload = _prompt_payload(current_state, skeletons, candidates)
        parsed = _invoke_llm_plan(agent, payload)
        if not parsed:
            current_state.constraints.setdefault("slot_filling_warnings", []).append(
                {
                    "reason": "slot_filling_v2_invalid_json",
                    "message": "V2 LLM 未回傳有效 JSON，planning_service 可 fallback 到 V1。",
                }
            )
            return current_state

        creative_plan, validation = _render_creative_plan_v2(
            current_state=current_state,
            llm_plan=parsed,
            skeletons=skeletons,
            candidates=candidates,
        )
        if creative_plan is None and validation.get("blocking"):
            repair_payload = _prompt_payload(
                current_state,
                skeletons,
                candidates,
                previous_plan=parsed,
                validation=validation,
            )
            repaired = _invoke_llm_plan(agent, repair_payload)
            if repaired:
                creative_plan, validation = _render_creative_plan_v2(
                    current_state=current_state,
                    llm_plan=repaired,
                    skeletons=skeletons,
                    candidates=candidates,
                )

        if creative_plan:
            current_state.final_itinerary["creative_plan"] = creative_plan
            current_state.constraints["slot_filling_meta_v2"] = {
                **current_state.constraints.get("slot_filling_meta_v2", {}),
                "status": "filled",
                "candidate_count": len(candidates),
                "candidate_pool_limit": candidate_limit,
                "validation_status": (creative_plan.get("slot_filling_validation") or {}).get("status"),
            }
            if isinstance(creative_plan.get("slot_filling_warnings"), list):
                current_state.constraints["slot_filling_warnings"] = creative_plan["slot_filling_warnings"]
            if isinstance(creative_plan.get("stateful_seed_alignment"), dict):
                current_state.constraints["stateful_seed_alignment"] = creative_plan["stateful_seed_alignment"]
            return current_state

        current_state.constraints.setdefault("slot_filling_warnings", []).append(
            slot_warning_v2("slot_filling_v2_failed_validation", validation)
        )
        current_state.constraints["slot_filling_meta_v2"] = {
            **current_state.constraints.get("slot_filling_meta_v2", {}),
            "status": "failed_validation",
            "candidate_count": len(candidates),
            "candidate_pool_limit": candidate_limit,
        }
    except Exception as exc:
        current_state.constraints.setdefault("slot_filling_warnings", []).append(
            {
                "reason": "slot_filling_v2_exception",
                "message": str(exc),
            }
        )
        current_state.constraints["slot_filling_meta_v2"] = {
            **current_state.constraints.get("slot_filling_meta_v2", {}),
            "status": "exception",
            "candidate_count": len(candidates),
            "candidate_pool_limit": candidate_limit,
        }

    return current_state
