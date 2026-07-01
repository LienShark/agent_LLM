#!/usr/bin/env python3
"""Run this project's planner and revision workflow for one TripEval case.

This sidecar runner imports the existing service functions but does not modify
the project code. It writes a live case JSON and an evaluation result JSON under
TripEval_test/results/.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from api.schemas import PlanRequest, TripAdjustRequest
from api.services.planning_service import plan_trip_response
from api.services.revision_service import trip_adjust_response
from tripeval_runner import DEFAULT_CASE_PATH, dump_json, evaluate_case, load_json, print_summary


DEFAULT_OUTPUT_CASE_PATH = ROOT / "results" / "nagoya_project_case.json"
DEFAULT_RESULT_PATH = ROOT / "results" / "nagoya_project_result.json"


def model_to_dict(model: Any) -> dict[str, Any]:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    if hasattr(model, "dict"):
        return model.dict()
    if isinstance(model, dict):
        return model
    raise TypeError(f"Unsupported model type: {type(model)!r}")


def compact_plan_response(response_dict: dict[str, Any]) -> dict[str, Any]:
    """Keep the fields that TripEval_test metrics compare."""
    return {
        "date_range": response_dict.get("date_range"),
        "total_cost": response_dict.get("total_cost"),
        "flight": response_dict.get("flight") or response_dict.get("outbound_flight") or response_dict.get("selected_transport"),
        "hotel": response_dict.get("hotel"),
        "lodging_mode": response_dict.get("lodging_mode"),
        "lodging_summary": response_dict.get("lodging_summary"),
        "cost_breakdown": response_dict.get("cost_breakdown"),
        "status": response_dict.get("status"),
        "message": response_dict.get("message"),
        "itinerary": response_dict.get("itinerary") or [],
    }


def apply_proposed_plan(initial_plan: dict[str, Any], revision_dict: dict[str, Any]) -> dict[str, Any]:
    proposed = revision_dict.get("proposed_plan")
    if isinstance(proposed, dict):
        return proposed
    return initial_plan


def build_live_case(
    case: dict[str, Any],
    initial_plan: dict[str, Any],
    revision: dict[str, Any],
    revised_plan: dict[str, Any],
) -> dict[str, Any]:
    live_case = dict(case)
    live_case["systems"] = {
        "project_live": {
            "initial_plan": initial_plan,
            "revision_proposal": revision,
            "revised_plan": revised_plan,
        }
    }
    return live_case


async def run_case(case: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    request = PlanRequest(
        query=case.get("original_query") or "",
        trip_scope=args.trip_scope,
        need_hotel=not args.skip_hotel,
        force_skip_flight=args.skip_flight,
        transport_pref=args.transport_pref,
        pace=args.pace,
        use_peer_memory=False,
    )

    print("Running project /api/plan service function...")
    plan_response = await plan_trip_response(request)
    plan_dict = model_to_dict(plan_response)
    initial_plan = compact_plan_response(plan_dict)

    if plan_dict.get("status") != "success":
        live_case = dict(case)
        live_case["systems"] = {
            "project_live": {
                "initial_plan": initial_plan,
                "revision_proposal": {
                    "requires_confirmation": False,
                    "error": plan_dict.get("message") or "planning_failed",
                },
                "revised_plan": initial_plan,
            }
        }
        return live_case

    print("Running project /api/trip_adjust service function...")
    revision_request = TripAdjustRequest(
        message=case.get("revision_instruction") or "",
        query=case.get("original_query") or "",
        current_plan=initial_plan,
        preferences=case.get("travel_eval_like_query") or {},
        history=[],
        scope="global",
    )
    revision_response = await trip_adjust_response(revision_request)
    revision_dict = model_to_dict(revision_response)
    revised_plan = apply_proposed_plan(initial_plan, revision_dict)
    return build_live_case(case, initial_plan, revision_dict, revised_plan)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run project planner/revision for one TripEval case.")
    parser.add_argument("--case", type=Path, default=DEFAULT_CASE_PATH)
    parser.add_argument("--output-case", type=Path, default=DEFAULT_OUTPUT_CASE_PATH)
    parser.add_argument("--output-result", type=Path, default=DEFAULT_RESULT_PATH)
    parser.add_argument("--trip-scope", default="international")
    parser.add_argument("--transport-pref", default="public")
    parser.add_argument("--pace", default="normal")
    parser.add_argument("--skip-flight", action="store_true")
    parser.add_argument("--skip-hotel", action="store_true")
    parser.add_argument("--plan-max-attempts", default="1")
    args = parser.parse_args()

    load_dotenv()
    os.environ.setdefault("PLAN_MAX_ATTEMPTS", args.plan_max_attempts)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit("OPENAI_API_KEY is missing. Put it in .env or export it.")

    case = load_json(args.case)
    live_case = asyncio.run(run_case(case, args))
    result = evaluate_case(live_case)
    dump_json(args.output_case, live_case)
    dump_json(args.output_result, result)
    print_summary(result)
    print(f"Wrote case: {args.output_case}")
    print(f"Wrote result: {args.output_result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
