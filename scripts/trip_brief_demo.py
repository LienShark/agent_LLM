"""Standalone trip brief extractor demo.

This file intentionally does not integrate with the production planner yet.
Run it with a free-form travel prompt to see how a future `state.trip_brief`
could look before search planning starts.

Examples:
    python scripts/trip_brief_demo.py "十月想要去名古屋玩..."
    python scripts/trip_brief_demo.py --examples
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from typing import Any, Dict, Iterable, List, Optional


CN_NUM = {
    "一": 1,
    "二": 2,
    "兩": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}

DESTINATION_ALIASES = {
    "名古屋": "名古屋",
    "仙台": "仙台",
    "東京": "東京",
    "大阪": "大阪",
    "京都": "京都",
    "紐約": "紐約",
    "妞約": "紐約",
    "纽约": "紐約",
    "new york": "紐約",
    "美國": "美國",
    "日本": "日本",
}

FOOD_TERMS = [
    "拉麵",
    "壽喜燒",
    "日式燒肉",
    "燒肉",
    "甜點",
    "牛舌",
    "牛排",
    "咖啡",
    "海鮮",
    "美食",
]

HOBBY_TERMS = ["電玩", "寶可夢", "Pokemon", "Pokémon", "任天堂", "動漫", "遊戲"]
SNOW_TERMS = ["賞雪", "看雪", "滑雪", "雪景", "雪"]
BASEBALL_TERMS = ["棒球", "MLB", "MiLB", "小聯盟", "大聯盟", "球賽", "比賽"]
REPEAT_VISIT_TERMS = ["第二次", "第三次", "第四次", "第2次", "第3次", "第4次"]
LESS_TOURISTY_TERMS = ["小眾", "一般遊客少去", "少去的地方", "秘境", "深度"]


EXAMPLE_PROMPTS = [
    "十月想要去名古屋玩，但幫我避開國慶日連假，然後我希望可以賞雪，也想去吉卜力公園逛逛，這是我第三次去名古屋，可以去一點一般遊客少去的地方",
    "我九月要跟朋友去仙台玩七天六夜，但每個人時間不定：目前敬中15號以前不方便，楷鏡19號不方便。這是我們的畢業旅行（碩士班），你可以幫我安排一下嗎",
    "我今年七月想去仙台快閃3天兩夜 想吃拉麵/壽喜燒/日式燒肉/還有好吃的甜點/牛舌，另外我很喜歡電玩，希望有可以好逛的地方，最後我喜歡寶可夢，也希望有地方能去朝聖",
    "我想去美國玩一個禮拜，我是資深棒球迷，希望除了MLB的比賽可以觀看外，也可以拜訪一些小聯盟比賽，吃的方面我預算不高，但可以為了好吃的牛排破例一餐，我打算去妞約，可以推薦行程嗎",
]


def _contains_any(text: str, terms: Iterable[str]) -> bool:
    low = text.lower()
    return any(term.lower() in low for term in terms)


def _matched_terms(text: str, terms: Iterable[str]) -> List[str]:
    low = text.lower()
    out = []
    for term in terms:
        if term.lower() in low and term not in out:
            out.append(term)
    return out


def _cn_or_int(value: str) -> Optional[int]:
    value = (value or "").strip()
    if value.isdigit():
        return int(value)
    if value in CN_NUM:
        return CN_NUM[value]
    if len(value) == 2 and value[0] == "十" and value[1] in CN_NUM:
        return 10 + CN_NUM[value[1]]
    if len(value) == 2 and value[1] == "十" and value[0] in CN_NUM:
        return CN_NUM[value[0]] * 10
    return None


def _date_text(year: Optional[int], month: Optional[int], day: int) -> str:
    if year and month:
        return f"{year:04d}-{month:02d}-{day:02d}"
    if month:
        return f"{month}月{day}日"
    return f"{day}日"


def _clean_person_name(value: str) -> str:
    return re.sub(r"^(目前|現在|然後|另外|但|，|。)+", "", value or "").strip()


def extract_destination(prompt: str) -> Dict[str, Any]:
    low = prompt.lower()
    hits = []
    for alias, normalized in DESTINATION_ALIASES.items():
        if alias.lower() in low and normalized not in hits:
            hits.append(normalized)

    primary = None
    if "紐約" in hits:
        primary = "紐約"
    elif "妞約" in prompt:
        primary = "紐約"
    elif hits:
        primary = hits[0]

    return {
        "primary": primary,
        "mentioned": hits,
        "confidence": "medium" if primary else "low",
    }


def extract_time(prompt: str, today: date) -> Dict[str, Any]:
    year = today.year if "今年" in prompt else None
    month = None
    month_match = re.search(r"(\d{1,2}|[一二三四五六七八九十])月", prompt)
    if month_match:
        month = _cn_or_int(month_match.group(1))

    days = nights = None
    dur_match = re.search(
        r"(\d+|[一二三四五六七八九十兩]+)天(\d+|[一二三四五六七八九十兩]+)夜",
        prompt,
    )
    if dur_match:
        days = _cn_or_int(dur_match.group(1))
        nights = _cn_or_int(dur_match.group(2))
    elif "一個禮拜" in prompt or "一週" in prompt or "一周" in prompt:
        days = 7
        nights = 6

    avoid = []
    if _contains_any(prompt, ["國慶", "雙十"]):
        avoid.append(
            {
                "type": "holiday_blackout",
                "label": "台灣國慶日連假",
                "date_hint": f"{year or today.year}-10-10 附近",
                "source_text": "國慶日連假/雙十",
            }
        )

    return {
        "year": year,
        "month": month,
        "duration_days": days,
        "duration_nights": nights,
        "avoid": avoid,
        "raw_time_text": _extract_timeish_text(prompt),
    }


def _extract_timeish_text(prompt: str) -> str:
    chunks = []
    for pat in [r"今年[一二三四五六七八九十\d]{1,2}月", r"[一二三四五六七八九十\d]{1,2}月", r"[一二三四五六七八九十兩\d]+天[一二三四五六七八九十兩\d]+夜", r"一個禮拜"]:
        for m in re.finditer(pat, prompt):
            chunks.append(m.group(0))
    return "、".join(dict.fromkeys(chunks))


def extract_people_and_constraints(prompt: str, time_info: Dict[str, Any]) -> tuple[Dict[str, Any], List[Dict[str, Any]]]:
    travelers: Dict[str, Any] = {
        "group_type": None,
        "life_stage": None,
        "profiles": [],
    }
    hard_constraints: List[Dict[str, Any]] = []

    if "朋友" in prompt:
        travelers["group_type"] = "friends"
    if "畢業旅行" in prompt or "畢旅" in prompt:
        travelers["life_stage"] = "graduation_trip"
    if "碩士" in prompt:
        travelers["profiles"].append("master_students")
    if "資深棒球迷" in prompt:
        travelers["profiles"].append("serious_baseball_fan")

    year = time_info.get("year")
    month = time_info.get("month")

    for m in re.finditer(r"(?P<name>[\u4e00-\u9fff]{1,4})(?P<day>\d{1,2})號以前不方便", prompt):
        day = int(m.group("day"))
        person = _clean_person_name(m.group("name"))
        hard_constraints.append(
            {
                "type": "person_unavailable_before",
                "person": person,
                "before_or_on": _date_text(year, month, day),
                "source_text": m.group(0),
            }
        )

    for m in re.finditer(r"(?P<name>[\u4e00-\u9fff]{1,4})(?P<day>\d{1,2})號不方便", prompt):
        day = int(m.group("day"))
        person = _clean_person_name(m.group("name"))
        hard_constraints.append(
            {
                "type": "person_unavailable_on",
                "person": person,
                "date": _date_text(year, month, day),
                "source_text": m.group(0),
            }
        )

    return travelers, hard_constraints


def extract_goals(prompt: str) -> List[Dict[str, Any]]:
    goals: List[Dict[str, Any]] = []

    if "吉卜力" in prompt:
        goals.append(
            {
                "type": "must_visit",
                "items": ["吉卜力公園"],
                "priority": "high",
                "planning_notes": ["需要檢查預約、營業時間與園區分區；通常適合排半天到一天。"],
            }
        )

    food_items = _matched_terms(prompt, FOOD_TERMS)
    if food_items:
        goals.append(
            {
                "type": "food",
                "items": food_items,
                "priority": "high" if len(food_items) >= 3 else "medium",
                "planning_notes": ["需要檢查餐期分配，不要把所有想吃的塞在同一天。"],
            }
        )

    hobby_items = _matched_terms(prompt, HOBBY_TERMS)
    if hobby_items:
        goals.append(
            {
                "type": "hobby_shopping_or_pilgrimage",
                "items": hobby_items,
                "priority": "high" if "寶可夢" in hobby_items else "medium",
                "planning_notes": ["需要找具體店鋪/朝聖點，而不是泛稱商圈。"],
            }
        )

    if _contains_any(prompt, SNOW_TERMS):
        goals.append(
            {
                "type": "season_sensitive_experience",
                "items": _matched_terms(prompt, SNOW_TERMS),
                "priority": "medium",
                "planning_notes": ["需要檢查月份、地點與活動季節是否可行。"],
            }
        )

    if _contains_any(prompt, BASEBALL_TERMS):
        goals.append(
            {
                "type": "live_sports",
                "items": _matched_terms(prompt, BASEBALL_TERMS),
                "priority": "high",
                "planning_notes": ["需要即時賽程、票價、球場位置與比賽日當 anchor。"],
            }
        )

    if "畢業旅行" in prompt or "畢旅" in prompt:
        goals.append(
            {
                "type": "graduation_trip",
                "items": ["朋友同行", "紀念性", "聚餐/拍照"],
                "priority": "high",
                "planning_notes": ["行程應有紀念感與朋友同行節奏，避免太家庭或太長輩取向。"],
            }
        )

    return goals


def extract_soft_preferences(prompt: str) -> List[Dict[str, Any]]:
    prefs: List[Dict[str, Any]] = []
    repeat_count = _extract_repeat_count(prompt)
    if repeat_count:
        prefs.append(
            {
                "type": "repeat_visitor",
                "value": repeat_count,
                "priority": "high",
                "notes": "不宜過度安排初訪型景點。",
            }
        )
    if _contains_any(prompt, LESS_TOURISTY_TERMS):
        prefs.append(
            {
                "type": "avoid_overly_touristy",
                "priority": "high",
                "notes": "搜尋與排序應提高深度/小眾地點權重。",
            }
        )
    if "快閃" in prompt:
        prefs.append(
            {
                "type": "compact_trip",
                "priority": "high",
                "notes": "少跨區，重點密集，保留交通緩衝。",
            }
        )
    if "預算不高" in prompt or "預算低" in prompt:
        prefs.append(
            {
                "type": "budget_sensitive",
                "priority": "high",
                "notes": "餐飲與住宿偏省，但可允許明確例外。",
            }
        )
    if "破例" in prompt and "牛排" in prompt:
        prefs.append(
            {
                "type": "budget_exception",
                "item": "牛排",
                "priority": "medium",
                "notes": "可安排一餐較高預算，其餘餐食維持低預算。",
            }
        )
    return prefs


def _extract_repeat_count(prompt: str) -> Optional[int]:
    match = re.search(r"第([二三四五六七八九十2-9])次", prompt)
    if not match:
        return None
    return _cn_or_int(match.group(1))


def derive_freshness_needs(goals: List[Dict[str, Any]], prompt: str) -> List[Dict[str, Any]]:
    needs = []
    goal_types = {g.get("type") for g in goals}
    if "live_sports" in goal_types:
        needs.extend(
            [
                {"type": "sports_schedule", "priority": "high", "reason": "需要知道 MLB/MiLB 哪天有比賽。"},
                {"type": "ticket_availability", "priority": "high", "reason": "比賽票價和剩餘座位會變動。"},
                {"type": "venue_location", "priority": "medium", "reason": "球場位置會影響每日動線。"},
            ]
        )
    if "吉卜力" in prompt:
        needs.append(
            {"type": "reservation_or_ticket_calendar", "priority": "high", "reason": "吉卜力公園需要預約與時段確認。"}
        )
    if _contains_any(prompt, ["機票", "飯店", "票價", "比價"]):
        needs.append({"type": "live_price", "priority": "high", "reason": "價格會變動，不能只靠模型常識。"})
    return needs


def choose_strategy(
    goals: List[Dict[str, Any]],
    travelers: Dict[str, Any],
    soft_preferences: List[Dict[str, Any]],
    time_info: Dict[str, Any],
) -> Dict[str, Any]:
    goal_types = {g.get("type") for g in goals}
    pref_types = {p.get("type") for p in soft_preferences}

    if "live_sports" in goal_types:
        return {
            "trip_type": "live_event_anchor_trip",
            "notes": [
                "先查比賽日程與票價，再用比賽作為每日 anchor。",
                "景點搜尋要服務球場動線，而不是先排景點。",
            ],
        }
    if travelers.get("life_stage") == "graduation_trip":
        return {
            "trip_type": "group_graduation_trip",
            "notes": [
                "先找所有人的共同可出發日期。",
                "行程要有朋友同行、拍照、聚餐與代表性體驗。",
            ],
        }
    if "compact_trip" in pref_types and ("food" in goal_types or "hobby_shopping_or_pilgrimage" in goal_types):
        return {
            "trip_type": "compact_food_hobby_trip",
            "notes": [
                "短天數不要跨太遠，優先覆蓋食物與興趣目標。",
                "每天安排 1-2 個主題，不要貪多。",
            ],
        }
    if "repeat_visitor" in pref_types or "avoid_overly_touristy" in pref_types:
        return {
            "trip_type": "repeat_visitor_depth_trip",
            "notes": [
                "降低初訪景點權重，改找近郊、主題性或較小眾地點。",
                "若有季節性需求，先檢查可行性，再決定替代方案。",
            ],
        }
    if time_info.get("duration_days") and time_info["duration_days"] <= 3:
        return {
            "trip_type": "short_city_break",
            "notes": ["短天數以少換宿、少跨區、明確主題為優先。"],
        }
    return {
        "trip_type": "general_trip",
        "notes": ["先確認目的地、天數、交通住宿需求，再展開搜尋。"],
    }


def derive_validators(
    time_info: Dict[str, Any],
    hard_constraints: List[Dict[str, Any]],
    goals: List[Dict[str, Any]],
    soft_preferences: List[Dict[str, Any]],
    freshness_needs: List[Dict[str, Any]],
) -> List[str]:
    validators = ["route_reasonableness", "opening_hours_if_available"]
    if time_info.get("avoid") or hard_constraints:
        validators.append("date_blackout")
    if any(str(c.get("type", "")).startswith("person_unavailable") for c in hard_constraints):
        validators.append("group_availability")
    if any(g.get("type") == "season_sensitive_experience" for g in goals):
        validators.append("season_feasibility")
    if any(g.get("type") == "food" for g in goals):
        validators.append("goal_coverage_food")
    if any(g.get("type") == "hobby_shopping_or_pilgrimage" for g in goals):
        validators.append("goal_coverage_hobby")
    if any(g.get("type") == "live_sports" for g in goals):
        validators.append("live_event_schedule")
    if any(p.get("type") == "repeat_visitor" for p in soft_preferences):
        validators.append("repeat_visitor_fit")
    if any(n.get("type") in ("ticket_availability", "reservation_or_ticket_calendar") for n in freshness_needs):
        validators.append("reservation_or_ticket_check")
    return list(dict.fromkeys(validators))


def derive_warnings(destination: Dict[str, Any], time_info: Dict[str, Any], goals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    warnings = []
    destination_name = destination.get("primary") or ""
    month = time_info.get("month")
    has_snow_goal = any(g.get("type") == "season_sensitive_experience" for g in goals)
    if has_snow_goal and month in {7, 8, 9, 10}:
        warnings.append(
            {
                "type": "season_feasibility_uncertain",
                "message": f"{month}月在{destination_name or '目的地'}安排賞雪/滑雪需要特別驗證，可能要改成高山區或替代體驗。",
            }
        )
    if destination_name == "美國":
        warnings.append(
            {
                "type": "destination_too_broad",
                "message": "目的地只有國家層級，應再確認城市；若 prompt 有紐約，應把紐約視為 primary city。",
            }
        )
    return warnings


def extract_trip_brief(prompt: str, *, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or date.today()
    destination = extract_destination(prompt)
    time_info = extract_time(prompt, today)
    travelers, person_constraints = extract_people_and_constraints(prompt, time_info)
    goals = extract_goals(prompt)
    soft_preferences = extract_soft_preferences(prompt)
    freshness_needs = derive_freshness_needs(goals, prompt)
    strategy = choose_strategy(goals, travelers, soft_preferences, time_info)
    hard_constraints = [*time_info.get("avoid", []), *person_constraints]
    warnings = derive_warnings(destination, time_info, goals)

    return {
        "summary": build_summary(destination, time_info, strategy),
        "destination": destination,
        "time": time_info,
        "travelers": travelers,
        "hard_constraints": hard_constraints,
        "goals": goals,
        "soft_preferences": soft_preferences,
        "freshness_needs": freshness_needs,
        "strategy": strategy,
        "validators_to_run": derive_validators(time_info, hard_constraints, goals, soft_preferences, freshness_needs),
        "warnings": warnings,
        "open_questions": derive_open_questions(destination, time_info, goals),
        "extensions": {},
        "schema_version": "trip_brief_demo_v1",
    }


def build_summary(destination: Dict[str, Any], time_info: Dict[str, Any], strategy: Dict[str, Any]) -> str:
    parts = []
    if time_info.get("month"):
        parts.append(f"{time_info['month']}月")
    if destination.get("primary"):
        parts.append(destination["primary"])
    if time_info.get("duration_days"):
        parts.append(f"{time_info['duration_days']}天{time_info.get('duration_nights') or ''}夜")
    parts.append(strategy.get("trip_type", "general_trip"))
    return " / ".join(str(p) for p in parts if p)


def derive_open_questions(destination: Dict[str, Any], time_info: Dict[str, Any], goals: List[Dict[str, Any]]) -> List[str]:
    questions = []
    if not destination.get("primary"):
        questions.append("目的地不夠明確，需要詢問主要城市或區域。")
    if not time_info.get("duration_days"):
        questions.append("天數不明確，需要詢問旅行天數。")
    if any(g.get("type") == "live_sports" for g in goals) and not time_info.get("month"):
        questions.append("需要確定月份或日期範圍，才能查比賽賽程。")
    return questions


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract a demo trip_brief from a travel prompt.")
    parser.add_argument("prompt", nargs="*", help="Free-form travel prompt. If omitted, stdin is used.")
    parser.add_argument("--examples", action="store_true", help="Run built-in example prompts.")
    parser.add_argument("--today", default=date.today().isoformat(), help="Reference date, YYYY-MM-DD.")
    args = parser.parse_args()

    today = date.fromisoformat(args.today)
    prompts = EXAMPLE_PROMPTS if args.examples else [" ".join(args.prompt).strip() or sys.stdin.read().strip()]
    if not prompts or not prompts[0]:
        parser.error("Please pass a prompt, pipe stdin, or use --examples.")

    for idx, prompt in enumerate(prompts, start=1):
        if len(prompts) > 1:
            print(f"\n===== Example {idx} =====")
            print(prompt)
        brief = extract_trip_brief(prompt, today=today)
        print(json.dumps(brief, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
