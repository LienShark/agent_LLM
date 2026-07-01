"""Generate an offline trace of planResult/current_plan mutation flows.

This script intentionally avoids OpenAI and external APIs. It uses a mock
PlanResponse-shaped payload, then runs the same pure data-shaping functions
that the revision backend uses so the intermediate request/response objects can
be inspected as files.
"""

from __future__ import annotations

import json
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api.services.revision_service import (
    build_proposed_plan_from_revision,
    compact_current_plan_for_revision,
    fill_missing_patch_before,
    normalize_trip_revision_payload,
)


OUTPUT_DIR = Path("outputs")
TRACE_JSON = OUTPUT_DIR / "plan_result_flow_trace.json"
TRACE_MD = OUTPUT_DIR / "plan_result_flow_trace.md"


def clone(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def json_block(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def add_step(steps: List[Dict[str, Any]], title: str, description: str, data: Any) -> None:
    steps.append(
        {
            "step": len(steps) + 1,
            "title": title,
            "description": description,
            "data": clone(data),
        }
    )


def ensure_day_activities(day_obj: Dict[str, Any]) -> None:
    if not isinstance(day_obj, dict):
        return
    if isinstance(day_obj.get("activities"), list) and day_obj["activities"]:
        return
    lines = [
        line.strip()
        for line in str(day_obj.get("content") or "").splitlines()
        if line.strip()
    ]
    day_obj["activities"] = [{"text": line, "kept": True} for line in lines]


def normalize_itinerary_activities(plan: Dict[str, Any]) -> None:
    for day in plan.get("itinerary") or []:
        ensure_day_activities(day)


def get_day_display_content(day_obj: Dict[str, Any]) -> str:
    activities = day_obj.get("activities")
    if isinstance(activities, list) and activities:
        return "\n".join(
            str(item.get("text") or "").strip()
            for item in activities
            if isinstance(item, dict)
            and item.get("kept") is not False
            and str(item.get("text") or "").strip()
        )
    return str(day_obj.get("content") or "")


def sync_day_content_from_activities(day_obj: Dict[str, Any]) -> None:
    activities = day_obj.get("activities")
    if not isinstance(activities, list):
        return
    day_obj["content"] = "\n".join(
        str(item.get("text") or "").strip()
        for item in activities
        if isinstance(item, dict)
        and item.get("kept") is not False
        and str(item.get("text") or "").strip()
    )


def build_trip_adjust_current_plan(plan: Dict[str, Any]) -> Dict[str, Any]:
    return {
        **clone(plan),
        "itinerary": [
            {
                "day": day.get("day"),
                "title": day.get("title") or "",
                "content": get_day_display_content(day),
                "leg_distances": day.get("leg_distances"),
            }
            for day in plan.get("itinerary") or []
            if isinstance(day, dict)
        ],
    }


def apply_selected_revision_days(
    plan: Dict[str, Any],
    proposal: Dict[str, Any],
    selected_days: Iterable[int],
) -> Dict[str, Any]:
    selected: Set[int] = {int(day) for day in selected_days}
    patch_by_day = {
        int(patch["day"]): patch.get("after") or {}
        for patch in proposal.get("day_patches") or []
        if isinstance(patch, dict) and int(patch.get("day", 0)) in selected
    }
    next_plan = clone(plan)
    for day_obj in next_plan.get("itinerary") or []:
        try:
            day_num = int(day_obj.get("day"))
        except Exception:
            continue
        patch = patch_by_day.get(day_num)
        if not patch:
            continue
        content = str(patch.get("content") or day_obj.get("content") or "")
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        day_obj["title"] = str(patch.get("title") or day_obj.get("title") or "")
        day_obj["content"] = content
        day_obj["activities"] = [{"text": line, "kept": True} for line in lines]
    normalize_itinerary_activities(next_plan)
    return next_plan


def drop_parking_item_on_day(
    plan: Dict[str, Any],
    parking_lot: List[Dict[str, Any]],
    parking_index: int,
    target_day: int,
    target_index: int,
) -> tuple[Dict[str, Any], List[Dict[str, Any]], Dict[int, bool]]:
    next_plan = clone(plan)
    next_parking = clone(parking_lot)
    dirty_days: Dict[int, bool] = {}
    if parking_index < 0 or parking_index >= len(next_parking):
        return next_plan, next_parking, dirty_days

    removed = next_parking.pop(parking_index)
    activity = removed.get("activity") or removed
    if isinstance(activity, str):
        normalized = {"text": activity.strip(), "kept": True}
    else:
        normalized = {
            **activity,
            "text": str(activity.get("text") or activity.get("title") or "").strip(),
            "kept": activity.get("kept") is not False,
        }
    if normalized["text"] and not normalized["text"].startswith("•"):
        normalized["text"] = f"• {normalized['text']}"

    for day_obj in next_plan.get("itinerary") or []:
        if int(day_obj.get("day") or 0) != int(target_day):
            continue
        ensure_day_activities(day_obj)
        activities = list(day_obj.get("activities") or [])
        safe_index = max(0, min(int(target_index), len(activities)))
        activities.insert(safe_index, normalized)
        day_obj["activities"] = activities
        sync_day_content_from_activities(day_obj)
        dirty_days[int(target_day)] = True
        break
    return next_plan, next_parking, dirty_days


def merge_lodging_response(plan: Dict[str, Any], lodging_response: Dict[str, Any]) -> Dict[str, Any]:
    next_plan = clone(plan)
    next_plan.update(
        {
            "hotel": lodging_response.get("hotel", next_plan.get("hotel")),
            "hotel_options": lodging_response.get("hotel_options", next_plan.get("hotel_options")),
            "hotel_segments": lodging_response.get("hotel_segments", next_plan.get("hotel_segments")),
            "lodging_mode": lodging_response.get("lodging_mode", next_plan.get("lodging_mode")),
            "lodging_summary": lodging_response.get("lodging_summary", next_plan.get("lodging_summary")),
            "total_cost": lodging_response.get("total_cost", next_plan.get("total_cost")),
            "cost_breakdown": lodging_response.get("cost_breakdown", next_plan.get("cost_breakdown")),
        }
    )
    return next_plan


def render_markdown(steps: List[Dict[str, Any]]) -> str:
    parts = [
        "# planResult / current_plan data-flow trace",
        "",
        f"Generated at: {datetime.now().isoformat(timespec='seconds')}",
        "",
        "This is an offline deterministic trace. It does not call OpenAI or external travel APIs.",
        "",
        "Key idea: current_plan is the current front-end planResult, reshaped before POST /api/trip_adjust.",
        "",
    ]
    for step in steps:
        parts.extend(
            [
                f"## {step['step']}. {step['title']}",
                "",
                step["description"],
                "",
                "```json",
                json_block(step["data"]),
                "```",
                "",
            ]
        )
    return "\n".join(parts)


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    steps: List[Dict[str, Any]] = []

    plan_response = {
        "status": "success",
        "progress": 100,
        "date_range": "2026-09-15 至 2026-09-20",
        "total_cost": 18000,
        "cost_breakdown": "來回機票 TWD 9000（住宿另於行程定稿後規劃）",
        "lodging_mode": "draft",
        "lodging_summary": "行程草案已建立；請在行程定稿後再規劃住宿。",
        "trip_scope": "international",
        "skip_flight": False,
        "skip_hotel": False,
        "flight": {"airline": "Peach", "price": 9000},
        "hotel": None,
        "hotel_options": [],
        "hotel_segments": [],
        "itinerary": [
            {
                "day": 1,
                "title": "抵達仙台",
                "content": "• 抵達仙台機場\n• 仙台站周邊散步",
                "leg_distances": None,
            },
            {
                "day": 2,
                "title": "市區密集觀光",
                "content": "• 瑞鳳殿\n• 仙台城跡\n• 大崎八幡宮\n• 仙台朝市\n• 國分町晚餐",
                "leg_distances": "瑞鳳殿 -> 仙台城跡：約 2.1 km / 12 分；仙台城跡 -> 大崎八幡宮：約 3.4 km / 18 分",
            },
        ],
        "message": "行程規劃完成",
    }
    add_step(
        steps,
        "Backend PlanResponse from /api/plan",
        "This is the initial response shape that the front end receives from planning_service.py.",
        plan_response,
    )

    plan_result = clone(plan_response)
    normalize_itinerary_activities(plan_result)
    add_step(
        steps,
        "Front-end planResult after assignment and normalization",
        "App.vue does planResult.value = mergedPlan, then normalizes content into activities for dragging/editing.",
        plan_result,
    )

    user_message = "Day 2 太滿了，幫我改輕鬆一點"
    app_request_args = {
        "message": user_message,
        "query": "我九月要跟朋友去仙台六天五夜，想安排景點和美食",
        "plan": {
            **clone(plan_result),
            "flight": plan_result.get("flight"),
            "hotel": plan_result.get("hotel"),
            "total_cost": plan_result.get("total_cost"),
        },
        "preferences": {
            "trip_scope": "international",
            "need_hotel": True,
            "transport_pref": "public",
            "pace": "normal",
            "dietary_notes": "",
            "travel_with_kids": False,
            "travel_with_seniors": False,
        },
        "history": [
            {"role": "user", "text": "我九月要跟朋友去仙台六天五夜，想安排景點和美食"},
            {"role": "assistant", "text": "已先產生行程草案；行程定稿後再安排住宿。"},
        ],
        "scope": "global",
        "day": None,
    }
    add_step(
        steps,
        "App.vue handleTripConversation requestTripRevision args",
        "These are the arguments App.vue prepares before calling useTripRevision.requestTripRevision().",
        app_request_args,
    )

    trip_adjust_body = {
        "message": app_request_args["message"],
        "query": app_request_args["query"],
        "current_plan": build_trip_adjust_current_plan(app_request_args["plan"]),
        "preferences": app_request_args["preferences"],
        "history": app_request_args["history"],
        "scope": app_request_args["scope"],
        "day": app_request_args["day"],
    }
    add_step(
        steps,
        "POST /api/trip_adjust body",
        "useTripRevision.js renames plan to current_plan and reshapes itinerary days to day/title/content/leg_distances.",
        trip_adjust_body,
    )

    compact_plan = compact_current_plan_for_revision(trip_adjust_body["current_plan"])
    add_step(
        steps,
        "Backend compact_current_plan_for_revision output",
        "revision_service.py reduces current_plan to the fields the Revision Agent needs in its prompt.",
        compact_plan,
    )

    raw_llm_payload = {
        "reply": "Day 2 的點太多，我建議保留主軸但減少移動，改成較輕鬆的市區散步節奏。",
        "intent": "day_revision",
        "comparison": None,
        "change_summary": [
            "Day 2 從五個活動降為三個主要活動",
            "移除大崎八幡宮與仙台朝市，減少跨區移動",
        ],
        "affected_days": [2],
        "day_patches": [
            {
                "day": 2,
                "after": {
                    "title": "仙台市區輕鬆散步",
                    "content": "• 上午 瑞鳳殿\n• 下午 仙台城跡與周邊散步\n• 晚上 國分町晚餐",
                },
                "reason": "降低景點密度，保留代表性景點與晚餐安排。",
            }
        ],
        "proposed_plan": None,
        "requires_confirmation": True,
    }
    add_step(
        steps,
        "Simulated LLM JSON payload",
        "This replaces the actual OpenAI call so the trace is offline and deterministic. Notice before is intentionally omitted.",
        raw_llm_payload,
    )

    proposal = normalize_trip_revision_payload(raw_llm_payload)
    proposal["day_patches"] = fill_missing_patch_before(
        trip_adjust_body["current_plan"],
        proposal.get("day_patches") or [],
    )
    if not proposal.get("affected_days") and proposal["day_patches"]:
        proposal["affected_days"] = sorted({int(patch["day"]) for patch in proposal["day_patches"]})
    proposed_plan = build_proposed_plan_from_revision(trip_adjust_body["current_plan"], proposal)
    if proposed_plan is not None:
        proposal["proposed_plan"] = proposed_plan
    add_step(
        steps,
        "TripAdjustResponse after backend normalization",
        "revision_service.py fills missing before from current_plan and builds a complete proposed_plan for confirmation.",
        proposal,
    )

    plan_after_revision = apply_selected_revision_days(plan_result, proposal, selected_days=[2])
    add_step(
        steps,
        "planResult after user applies selected revision days",
        "Only after the user confirms the proposal does the front end update planResult.",
        plan_after_revision,
    )

    parking_lot = [
        {
            "id": "park-1",
            "fromDay": None,
            "activity": {
                "text": "• 仙台媒體中心",
                "title": "仙台媒體中心",
                "kept": True,
                "source": "manual_parking",
            },
        }
    ]
    add_step(
        steps,
        "Parking lot before drag",
        "The parking lot is front-end state. Dragging from it does not call /api/trip_adjust.",
        parking_lot,
    )

    plan_after_drag, parking_after_drag, dirty_days = drop_parking_item_on_day(
        plan_after_revision,
        parking_lot,
        parking_index=0,
        target_day=2,
        target_index=1,
    )
    add_step(
        steps,
        "planResult after parking item is dropped into Day 2",
        "useDragItinerary inserts the activity, syncs Day 2 content from activities, and marks the day dirty.",
        {
            "planResult": plan_after_drag,
            "parkingLot": parking_after_drag,
            "dirtyDays": dirty_days,
        },
    )

    revalidate_message = "請檢查 Day 2 手動調整後是否合理，必要時提出一份修訂提案，但先不要直接覆蓋正式行程。"
    revalidate_body = {
        "message": revalidate_message,
        "query": app_request_args["query"],
        "current_plan": build_trip_adjust_current_plan(plan_after_drag),
        "preferences": app_request_args["preferences"],
        "history": app_request_args["history"]
        + [
            {"role": "user", "text": user_message},
            {"role": "assistant", "text": proposal["reply"]},
        ],
        "scope": "day",
        "day": 2,
    }
    add_step(
        steps,
        "POST /api/trip_adjust body after manual drag revalidation",
        "If the user asks AI to check a dirty day, the current_plan already includes the manually inserted activity.",
        revalidate_body,
    )

    lodging_response = {
        "status": "success",
        "hotel": {"name": "仙台站前飯店", "price": 2500, "rating": 4.2},
        "hotel_options": [
            {"label": "最便宜", "hotel": {"name": "仙台站前飯店", "price": 2500, "rating": 4.2}},
            {"label": "評價最好", "hotel": {"name": "仙台市中心飯店", "price": 3300, "rating": 4.6}},
        ],
        "hotel_segments": [
            {
                "segment_id": "s1",
                "start_day": 1,
                "end_day": 5,
                "nights": 5,
                "hotel": {"name": "仙台站前飯店", "price": 2500, "rating": 4.2},
                "estimated_cost": 12500,
            }
        ],
        "lodging_mode": "single_hotel",
        "lodging_summary": "單住宿段（5 晚）",
        "total_cost": 21500,
        "cost_breakdown": "航班 TWD 9000 + 住宿 TWD 12500",
        "message": "已依定稿行程產生住宿方案",
    }
    plan_after_lodging = merge_lodging_response(plan_after_drag, lodging_response)
    add_step(
        steps,
        "planResult after /api/plan_lodging is merged",
        "After the itinerary is finalized, lodging data is merged into the current front-end planResult.",
        plan_after_lodging,
    )

    trace = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "notes": [
            "Offline deterministic trace; no OpenAI or external API calls.",
            "current_plan is the current planResult reshaped by useTripRevision before POST /api/trip_adjust.",
        ],
        "steps": steps,
    }

    TRACE_JSON.write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")
    TRACE_MD.write_text(render_markdown(steps), encoding="utf-8")
    print(f"Wrote {TRACE_JSON}")
    print(f"Wrote {TRACE_MD}")


if __name__ == "__main__":
    main()
