"""LLM-based trip brief extractor demo.

This script is intentionally standalone: it does not modify or import the
production planner. It demonstrates what a future `PlanningState.trip_brief`
could look like when extracted by an LLM before search planning starts.

Examples:
    python scripts/trip_brief_llm_demo.py --examples
    python scripts/trip_brief_llm_demo.py "我九月要跟朋友去仙台玩七天六夜..."

Environment:
    OPENAI_API_KEY is required.
    OPENAI_TRIP_BRIEF_MODEL can override the model, defaulting to gpt-4o-mini.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from openai import OpenAI


EXAMPLE_PROMPTS = [
    "十月想要去名古屋玩，但幫我避開國慶日連假，然後我希望可以賞雪，也想去吉卜力公園逛逛，這是我第三次去名古屋，可以去一點一般遊客少去的地方",
    "我九月要跟朋友去仙台玩七天六夜，但每個人時間不定：目前敬中15號以前不方便，楷鏡19號不方便。這是我們的畢業旅行（碩士班），你可以幫我安排一下嗎",
    "我今年七月想去仙台快閃3天兩夜 想吃拉麵/壽喜燒/日式燒肉/還有好吃的甜點/牛舌，另外我很喜歡電玩，希望有可以好逛的地方，最後我喜歡寶可夢，也希望有地方能去朝聖",
    "我想去美國玩一個禮拜，我是資深棒球迷，希望除了MLB的比賽可以觀看外，也可以拜訪一些小聯盟比賽，吃的方面我預算不高，但可以為了好吃的牛排破例一餐，我打算去妞約，可以推薦行程嗎",
]


SYSTEM_PROMPT = """你是旅遊規劃系統的 Trip Brief Extractor。

你的任務不是排行程，也不是推薦景點，而是把使用者自由文字整理成後續 planner 可執行的 trip_brief。

請嚴格遵守：
1. 輸出必須是單一 JSON object，不要 Markdown，不要 ```json。
2. 不要憑空補使用者沒說的具體景點；但可以推論「規劃策略」與「需要查哪些即時資料」。
3. hard_constraints 只放必須遵守的限制，例如日期不可用、必去、預算硬限制、同行者不可用時間。
4. goals 放使用者想達成的體驗，例如美食、棒球、畢旅、寶可夢、吉卜力、賞雪。
5. soft_preferences 放偏好與風格，例如小眾、第三次去、快閃、預算敏感、年輕朋友節奏。
6. freshness_needs 放必須查即時資料的需求，例如賽程、票價、營業時間、預約票、即時交通。
7. strategy 要說明這次旅行應該用什麼規劃策略，以及搜尋時應優先/避免什麼。
8. validators_to_run 要列出後續應啟動的檢查器。可使用：
   - date_blackout
   - group_availability
   - season_feasibility
   - reservation_or_ticket_check
   - live_event_schedule
   - ticket_availability
   - goal_coverage_food
   - goal_coverage_hobby
   - route_reasonableness
   - opening_hours_if_available
   - repeat_visitor_fit
   - budget_fit
   - pace_fit
   - destination_specific_facts
   - accommodation_area_fit
9. 如果目的地、日期、天數、票務必要資訊不足，放進 open_questions。
10. 欄位可以空陣列或 null，但不要省略頂層欄位。

請輸出這個形狀：
{
  "summary": "一句話摘要",
  "destination": {
    "primary": "主要城市或區域，未知則 null",
    "country_or_region": "國家/大區，未知則 null",
    "mentioned": ["所有提到的地名"],
    "confidence": "low | medium | high"
  },
  "time": {
    "year": 數字或 null,
    "month": 數字或 null,
    "duration_days": 數字或 null,
    "duration_nights": 數字或 null,
    "preferred_windows": [],
    "avoid": [],
    "raw_time_text": "原文中的時間描述"
  },
  "travelers": {
    "group_type": null 或 "solo/friends/couple/family/group",
    "life_stage": null 或字串,
    "profiles": [],
    "named_people": []
  },
  "hard_constraints": [],
  "goals": [],
  "soft_preferences": [],
  "freshness_needs": [],
  "strategy": {
    "trip_type": "策略類型 snake_case",
    "notes": [],
    "search_priorities": [],
    "avoid_or_downrank": []
  },
  "validators_to_run": [],
  "warnings": [],
  "open_questions": [],
  "extensions": {},
  "schema_version": "trip_brief_llm_v1"
}
"""


def _strip_code_fence(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_json_object(text: str) -> Dict[str, Any]:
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


def _ensure_list(value: Any) -> List[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def normalize_brief(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Keep the demo output stable even when the model omits a field."""
    brief = dict(raw)
    brief.setdefault("summary", "")
    brief.setdefault("destination", {})
    brief.setdefault("time", {})
    brief.setdefault("travelers", {})
    brief["hard_constraints"] = _ensure_list(brief.get("hard_constraints"))
    brief["goals"] = _ensure_list(brief.get("goals"))
    brief["soft_preferences"] = _ensure_list(brief.get("soft_preferences"))
    brief["freshness_needs"] = _ensure_list(brief.get("freshness_needs"))
    brief.setdefault("strategy", {})
    brief["validators_to_run"] = _ensure_list(brief.get("validators_to_run"))
    brief["warnings"] = _ensure_list(brief.get("warnings"))
    brief["open_questions"] = _ensure_list(brief.get("open_questions"))
    brief.setdefault("extensions", {})
    brief["schema_version"] = "trip_brief_llm_v1"
    return brief


def extract_trip_brief_with_llm(
    client: OpenAI,
    prompt: str,
    *,
    model: str,
    today: date,
) -> Dict[str, Any]:
    user_payload = {
        "today": today.isoformat(),
        "user_prompt": prompt,
    }
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(user_payload, ensure_ascii=False),
            },
        ],
        temperature=0.1,
        max_tokens=2500,
        response_format={"type": "json_object"},
    )
    text = response.choices[0].message.content or "{}"
    return normalize_brief(_parse_json_object(text))


def run_examples(client: OpenAI, *, model: str, today: date, show_prompt: bool) -> int:
    for idx, prompt in enumerate(EXAMPLE_PROMPTS, start=1):
        print(f"\n===== Example {idx} =====")
        if show_prompt:
            print(prompt)
        brief = extract_trip_brief_with_llm(client, prompt, model=model, today=today)
        print(json.dumps(brief, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Extract trip_brief JSON with an LLM.")
    parser.add_argument("prompt", nargs="*", help="Free-form travel prompt. If omitted, stdin is used.")
    parser.add_argument("--examples", action="store_true", help="Run the four discussion example prompts.")
    parser.add_argument("--today", default=date.today().isoformat(), help="Reference date, YYYY-MM-DD.")
    parser.add_argument("--model", default=os.getenv("OPENAI_TRIP_BRIEF_MODEL") or "gpt-4o-mini")
    parser.add_argument("--hide-prompt", action="store_true", help="Do not print the prompt before each result.")
    args = parser.parse_args()

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("ERROR: OPENAI_API_KEY 未設定。", file=sys.stderr)
        return 2

    client = OpenAI(api_key=api_key)
    today = date.fromisoformat(args.today)

    try:
        if args.examples:
            return run_examples(client, model=args.model, today=today, show_prompt=not args.hide_prompt)

        prompt = " ".join(args.prompt).strip() or sys.stdin.read().strip()
        if not prompt:
            parser.error("Please pass a prompt, pipe stdin, or use --examples.")
        brief = extract_trip_brief_with_llm(client, prompt, model=args.model, today=today)
        print(json.dumps(brief, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
