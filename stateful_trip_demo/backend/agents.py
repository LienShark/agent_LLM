"""State-driven LLM pipeline demo.

The production project currently jumps from user query to tool/search planning.
This demo shows the intended shape:

StateBuilder -> ResearchContext -> ItineraryBuilder -> Review -> optional Repair
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import date
from typing import Any, Dict

from dotenv import load_dotenv
from openai import OpenAI

from stateful_trip_demo.backend.models import DemoPlanningState, TraceItem
from stateful_trip_demo.backend.prompts import (
    ITINERARY_SYSTEM,
    REPAIR_SYSTEM,
    RESEARCH_SYSTEM,
    REVIEW_SYSTEM,
    TRIP_BRIEF_SYSTEM,
    COMMONSENSE_CONSTRAINT_SYSTEM,
)


def _strip_code_fence(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def parse_json_object(text: str) -> Dict[str, Any]:
    cleaned = _strip_code_fence(text)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("LLM output is not a JSON object")
    return parsed


def _as_text(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False).lower()
    except (TypeError, ValueError):
        return str(value).lower()


def _append_unique(rows: list[Any], value: Any) -> None:
    if value not in rows:
        rows.append(value)


def _brief_signal_text(brief: Dict[str, Any]) -> str:
    copy = dict(brief or {})
    copy.pop("validators_to_run", None)
    copy.pop("schema_version", None)
    return _as_text(copy)


def _query_mentions_year(query: str) -> bool:
    query = query or ""
    return bool(re.search(r"(19|20)\d{2}", query)) or any(k in query for k in ("今年", "明年", "後年", "去年"))


def _has_group_signal(brief: Dict[str, Any], text: str) -> bool:
    travelers = brief.get("travelers") if isinstance(brief.get("travelers"), dict) else {}
    named_people = travelers.get("named_people") or []
    if named_people:
        return True
    return any(k in text for k in ("朋友", "同學", "畢業旅行", "畢旅", "每個人", "同行者", "一群"))


def postprocess_trip_brief(brief: Dict[str, Any], query: str = "") -> Dict[str, Any]:
    """Small guardrail layer: LLM understands, code stabilizes.

    The demo intentionally keeps this generic. It does not hard-code one test
    case; it only adds validators implied by common brief signals.
    """
    brief = dict(brief or {})
    validators = brief.get("validators_to_run")
    if not isinstance(validators, list):
        validators = []
    text = _brief_signal_text(brief)

    time_info = brief.get("time")
    if isinstance(time_info, dict) and time_info.get("year") and not _query_mentions_year(query):
        time_info["year"] = None
        warnings = brief.get("warnings")
        if not isinstance(warnings, list):
            warnings = []
        _append_unique(warnings, "使用者沒有明確說年份；demo 不自動假設年份。")
        brief["warnings"] = warnings

    if any(k in text for k in ("avoid", "避開", "不方便", "blackout", "unavailable")):
        _append_unique(validators, "date_blackout")
    has_group_signal = _has_group_signal(brief, text)
    if has_group_signal:
        _append_unique(validators, "group_availability")
    if any(k in text for k in ("賞雪", "滑雪", "雪景", "snow", "ski")):
        _append_unique(validators, "season_feasibility")
    if any(k in text for k in ("吉卜力", "ghibli", "預約", "ticket", "票務")):
        _append_unique(validators, "reservation_or_ticket_check")
        _append_unique(validators, "opening_hours_if_available")
    if any(k in text for k in ("第三次", "repeat", "小眾", "少去", "深度")):
        _append_unique(validators, "repeat_visitor_fit")
    if any(k in text for k in ("mlb", "小聯盟", "棒球", "賽程", "比賽")):
        _append_unique(validators, "live_event_schedule")
        _append_unique(validators, "ticket_availability")
    if any(k in text for k in ("拉麵", "壽喜燒", "燒肉", "甜點", "牛舌", "牛排", "美食")):
        _append_unique(validators, "goal_coverage_food")
    if any(k in text for k in ("電玩", "寶可夢", "pokemon", "遊戲")):
        _append_unique(validators, "goal_coverage_hobby")

    _append_unique(validators, "route_reasonableness")
    if not has_group_signal:
        validators = [v for v in validators if v != "group_availability"]
    brief["validators_to_run"] = validators
    return brief


class JsonAgent:
    def __init__(self, client: OpenAI, model: str):
        self.client = client
        self.model = model

    def invoke(self, *, system: str, payload: Dict[str, Any], max_tokens: int = 3000) -> Dict[str, Any]:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            temperature=0.15,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        return parse_json_object(response.choices[0].message.content or "{}")


def _trace(state: DemoPlanningState, step: str, output: Dict[str, Any], summary: str = "") -> None:
    state.trace.append(TraceItem(step=step, summary=summary, output=output))


def _has_repairable_issues(review: Dict[str, Any]) -> bool:
    status = str(review.get("overall_status") or "").lower()
    if status in {"needs_repair", "blocked"}:
        return True
    for issue in review.get("issues") or []:
        if isinstance(issue, dict) and str(issue.get("severity") or "").lower() in {"blocking", "warning"}:
            return True
    return False

def print_state_checkpoint(label: str, state: DemoPlanningState) -> None:
    print(f"\n========== {label} ==========")
    print("user_query:", state.user_query)
    print("trip_brief:", state.trip_brief)
    print("================================\n", flush=True)

def run_stateful_demo_pipeline(
    query: str,
    *,
    model: str | None = None,
    auto_repair: bool = True,
    today: date | None = None,
) -> DemoPlanningState:
    """Run the isolated state-driven demo pipeline."""
    start = time.perf_counter()
    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY 未設定，無法執行 LLM demo。")

    today = today or date.today()
    resolved_model = model or os.getenv("OPENAI_STATEFUL_DEMO_MODEL") or "gpt-4o-mini"
    agent = JsonAgent(OpenAI(api_key=api_key), resolved_model)
    state = DemoPlanningState(user_query=query)

    trip_brief = agent.invoke(
        system=TRIP_BRIEF_SYSTEM,
        payload={"today": today.isoformat(), "user_query": query},
        max_tokens=3000,
    )
    # state.trip_brief = postprocess_trip_brief(trip_brief, query=query)
    state.trip_brief = trip_brief
    _trace(state, "StateBuilderAgent", state.trip_brief, state.trip_brief.get("summary", ""))

    print_state_checkpoint("After StateBuilderAgent" , state)

    commonsense_context = agent.invoke(
        system= COMMONSENSE_CONSTRAINT_SYSTEM,
        payload={
            "user_query": query,
            "trip_brief": state.trip_brief,
            "demo_limits": ["no_flight_search", "no_hotel_search", "no_external_search"],
        },
        max_tokens=3000,
    )
    state.trip_brief = commonsense_context
    _trace(state , "CommonsenseAgent" , commonsense_context , commonsense_context.get("summary",""))

    print_state_checkpoint("After CommenSense Agent" , state)

    research_context = agent.invoke(
        system=RESEARCH_SYSTEM,
        payload={
            "user_query": query,
            "trip_brief": state.trip_brief,
            "demo_limits": ["no_flight_search", "no_hotel_search", "no_external_search"],
        },
        max_tokens=3000,
    )
    state.research_context = research_context
    _trace(state, "ResearchAgent", research_context, research_context.get("research_summary", ""))

    print_state_checkpoint("After Research Agent" , state)

    itinerary = agent.invoke(
        system=ITINERARY_SYSTEM,
        payload={
            "user_query": query,
            "trip_brief": state.trip_brief,
            "research_context": state.research_context,
        },
        max_tokens=4500,
    )
    state.draft_itinerary = itinerary
    _trace(state, "ItineraryBuilderAgent", itinerary, itinerary.get("summary", ""))

    print_state_checkpoint("After Itinerary Agent" , state)

    review = agent.invoke(
        system=REVIEW_SYSTEM,
        payload={
            "user_query": query,
            "trip_brief": state.trip_brief,
            "research_context": state.research_context,
            "draft_itinerary": state.draft_itinerary,
        },
        max_tokens=3500,
    )
    state.review = review
    _trace(state, "ReviewAgent", review, review.get("summary", ""))

    print_state_checkpoint("After Review Agent" , state)

    if auto_repair and _has_repairable_issues(review):
        repaired = agent.invoke(
            system=REPAIR_SYSTEM,
            payload={
                "user_query": query,
                "trip_brief": state.trip_brief,
                "research_context": state.research_context,
                "draft_itinerary": state.draft_itinerary,
                "review": state.review,
            },
            max_tokens=4500,
        )
        state.final_itinerary = repaired
        _trace(state, "RepairAgent", repaired, repaired.get("summary", ""))
    else:
        state.final_itinerary = state.draft_itinerary

    end = time.perf_counter()
    print(f"整個 agent pipeline 花費時間：{end - start:.2f} 秒", flush=True)

    print(f"\n========== 最終結果 ==========")
    print("user_query:", state.user_query)
    print(f"\n=======================")
    print("trip_brief:", state.trip_brief)
    print(f"\n=======================")
    print("research_context:", state.research_context)
    print(f"\n=======================")
    print("draft_itinerary:", state.draft_itinerary)
    print(f"\n=======================")
    print("review:", state.review)
    print(f"\n=======================")
    print("final_itinerary:", state.final_itinerary)
    print("================================\n", flush=True)

    return state
