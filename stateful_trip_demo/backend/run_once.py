"""CLI runner for the stateful trip demo pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.append(str(Path(__file__).resolve().parents[2]))

from stateful_trip_demo.backend.agents import run_stateful_demo_pipeline

EXAMPLES = [
    "十月想要去名古屋玩，但幫我避開國慶日連假，然後我希望可以賞雪，也想去吉卜力公園逛逛，這是我第三次去名古屋，可以去一點一般遊客少去的地方",
    "我九月要跟朋友去仙台玩七天六夜，但每個人時間不定：目前敬中15號以前不方便，楷鏡19號不方便。這是我們的畢業旅行（碩士班），你可以幫我安排一下嗎",
    "我今年七月想去仙台快閃3天兩夜 想吃拉麵/壽喜燒/日式燒肉/還有好吃的甜點/牛舌，另外我很喜歡電玩，希望有可以好逛的地方，最後我喜歡寶可夢，也希望有地方能去朝聖",
    "我想去美國玩一個禮拜，我是資深棒球迷，希望除了MLB的比賽可以觀看外，也可以拜訪一些小聯盟比賽，吃的方面我預算不高，但可以為了好吃的牛排破例一餐，我打算去妞約，可以推薦行程嗎",
]


def build_summary(state) -> dict:
    brief = state.trip_brief or {}
    review = state.review or {}
    final_itinerary = state.final_itinerary or {}
    issues = review.get("issues") or []
    days = final_itinerary.get("days") or []

    return {
        "brief_summary": brief.get("summary"),
        "destination": brief.get("destination"),
        "time": brief.get("time"),
        "validators_to_run": brief.get("validators_to_run"),
        "research_risks": state.research_context.get("feasibility_risks"),
        "must_verify": state.research_context.get("must_verify"),
        "review_status": review.get("overall_status"),
        "review_issues": [
            {
                "severity": issue.get("severity"),
                "code": issue.get("code"),
                "day": issue.get("day"),
                "message": issue.get("message"),
            }
            for issue in issues
            if isinstance(issue, dict)
        ],
        "final_title": final_itinerary.get("title"),
        "final_day_count": len(days),
        "repair_notes": final_itinerary.get("repair_notes"),
        "trace_steps": [item.step for item in state.trace],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one stateful trip demo pipeline.")
    parser.add_argument("prompt", nargs="*", help="Prompt text. Uses example 1 if omitted.")
    parser.add_argument("--example", type=int, choices=range(1, len(EXAMPLES) + 1))
    parser.add_argument("--model", default=None)
    parser.add_argument("--no-repair", action="store_true")
    parser.add_argument("--summary", action="store_true", help="Print a compact state summary.")
    args = parser.parse_args()

    if args.example:
        prompt = EXAMPLES[args.example - 1]
    else:
        prompt = " ".join(args.prompt).strip() or EXAMPLES[0]

    state = run_stateful_demo_pipeline(prompt, model=args.model, auto_repair=not args.no_repair)
    payload = build_summary(state) if args.summary else state.model_dump(mode="json")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
