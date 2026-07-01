#!/usr/bin/env python3
"""Run a direct-LLM baseline for one TripEval case.

The baseline does not use this project's planner or revision workflow. It asks
one LLM to generate the initial plan, then asks the same LLM to rewrite the plan
after the revision instruction.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

from tripeval_runner import DEFAULT_CASE_PATH, dump_json, evaluate_case, load_json, print_summary


ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT_CASE_PATH = ROOT / "results" / "nagoya_llm_baseline_case.json"
DEFAULT_RESULT_PATH = ROOT / "results" / "nagoya_llm_baseline_result.json"


def strip_json_fence(text: str) -> str:
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip()).strip()


def chat_json(client: OpenAI, model: str, messages: list[dict[str, str]]) -> dict[str, Any]:
    response = client.chat.completions.create(
        model=model,
        temperature=0.2,
        max_tokens=5000,
        messages=messages,
        response_format={"type": "json_object"},
    )
    raw = strip_json_fence(response.choices[0].message.content or "")
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("LLM did not return a JSON object")
    return obj


def initial_plan_prompt(case: dict[str, Any]) -> list[dict[str, str]]:
    query = case.get("original_query") or ""
    query_schema = case.get("travel_eval_like_query") or {}
    return [
        {
            "role": "system",
            "content": (
                "You are a travel planning baseline. Generate a complete itinerary as JSON only. "
                "Do not call tools. Use plausible but clearly structured information."
            ),
        },
        {
            "role": "user",
            "content": (
                "Create an initial travel plan for this request.\n\n"
                f"TravelEval-like query object:\n{json.dumps(query_schema, ensure_ascii=False, indent=2)}\n\n"
                f"Natural language request:\n{query}\n\n"
                "Return exactly this JSON shape:\n"
                "{\n"
                '  "date_range": "YYYY-MM-DD 至 YYYY-MM-DD",\n'
                '  "total_cost": number,\n'
                '  "flight": {"airline": "...", "flight_number": "...", "departure_time": "...", "arrival_time": "...", "price": number},\n'
                '  "hotel": {"name": "...", "price": number, "nights": number, "address": "..."},\n'
                '  "itinerary": [\n'
                '    {"day": 1, "title": "...", "content": "HH:MM-HH:MM activity\\nHH:MM-HH:MM activity"}\n'
                "  ]\n"
                "}\n"
                "The itinerary must contain the requested number of days and concrete time ranges."
            ),
        },
    ]


def revision_prompt(case: dict[str, Any], initial_plan: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "You are a direct LLM rewrite baseline. Given an existing itinerary and a new user "
                "instruction, output the revised full itinerary as JSON only. Do not include a patch "
                "or proposal object."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Original request:\n{case.get('original_query')}\n\n"
                f"Current plan:\n{json.dumps(initial_plan, ensure_ascii=False, indent=2)}\n\n"
                f"Revision instruction:\n{case.get('revision_instruction')}\n\n"
                "Return the full revised plan using the same JSON shape as the current plan. "
                "Do not add markdown."
            ),
        },
    ]


def build_live_case(case: dict[str, Any], initial_plan: dict[str, Any], revised_plan: dict[str, Any]) -> dict[str, Any]:
    live_case = dict(case)
    live_case["systems"] = {
        "direct_llm_live": {
            "initial_plan": initial_plan,
            "revised_plan": revised_plan,
        }
    }
    return live_case


def main() -> int:
    parser = argparse.ArgumentParser(description="Run direct LLM baseline for one TripEval case.")
    parser.add_argument("--case", type=Path, default=DEFAULT_CASE_PATH)
    parser.add_argument("--output-case", type=Path, default=DEFAULT_OUTPUT_CASE_PATH)
    parser.add_argument("--output-result", type=Path, default=DEFAULT_RESULT_PATH)
    parser.add_argument("--model", default=os.getenv("TRIPEVAL_LLM_MODEL") or os.getenv("OPENAI_MODEL") or "gpt-4o-mini")
    args = parser.parse_args()

    load_dotenv()
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit("OPENAI_API_KEY is missing. Put it in .env or export it.")

    case = load_json(args.case)
    client = OpenAI(api_key=api_key)

    print(f"Running direct LLM baseline with model={args.model}")
    initial_plan = chat_json(client, args.model, initial_plan_prompt(case))
    revised_plan = chat_json(client, args.model, revision_prompt(case, initial_plan))

    live_case = build_live_case(case, initial_plan, revised_plan)
    result = evaluate_case(live_case)
    dump_json(args.output_case, live_case)
    dump_json(args.output_result, result)
    print_summary(result)
    print(f"Wrote case: {args.output_case}")
    print(f"Wrote result: {args.output_result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
