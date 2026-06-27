from typing import Any, Dict, List

from planner.utils import extract_title_from_activity


def find_abnormal_days(itinerary: List[Dict[str, Any]]) -> List[int]:
    """
    Find days worth regenerating after a full itinerary pass.

    Current criteria:
    - too few activities
    - duplicated POI titles across days
    """
    if not isinstance(itinerary, list):
        return []
    seen: Dict[str, int] = {}
    bad: set[int] = set()
    for item in itinerary:
        try:
            day = int(item.get("day", 0))
        except (TypeError, ValueError):
            continue
        acts = item.get("activities", [])
        if not isinstance(acts, list):
            acts = []
        if len([a for a in acts if str(a).strip()]) < 2:
            if day > 0:
                bad.add(day)
        for a in acts:
            title = extract_title_from_activity(str(a))
            if not title:
                continue
            if title in seen and seen[title] != day:
                if day > 0:
                    bad.add(day)
                if seen[title] > 0:
                    bad.add(seen[title])
            else:
                seen[title] = day
    return sorted(d for d in bad if d > 0)


def validate_day_plan(
    day_plan: Dict[str, Any],
    memory: Dict[str, Any],
    leg_total_km: float = 0.0,
    transport_pref: str = "public",
) -> List[str]:
    issues: List[str] = []
    activities = day_plan.get("activities", [])
    if not isinstance(activities, list):
        return ["activities 必須是陣列"]

    visited_names = {v.get("name") for v in memory.get("visited_pois", []) if isinstance(v, dict)}
    day_titles = [extract_title_from_activity(a) for a in activities if isinstance(a, str)]
    day_titles = [t for t in day_titles if t]

    duplicates = sorted({t for t in day_titles if t in visited_names})
    if duplicates:
        issues.append(f"和前幾天重複景點：{', '.join(duplicates[:3])}")
    if len(activities) < 2:
        issues.append("活動過少（<2）")
    if len(activities) > 6:
        issues.append("活動過多（>6），體力負擔過高")

    travel_heavy_keywords = ["機場", "搭車", "轉乘", "移動", "前往"]
    travel_heavy_count = sum(1 for a in activities if any(k in str(a) for k in travel_heavy_keywords))
    if travel_heavy_count >= 4:
        issues.append("移動段落過多，可能動線不佳")

    if transport_pref == "public" and leg_total_km and leg_total_km > 85:
        issues.append(
            f"連續景點路程估算合計約 {leg_total_km:.0f} km，大眾運輸可能過勞，請縮小單日範圍或改排鄰近點"
        )
    if transport_pref == "drive" and leg_total_km and leg_total_km > 200:
        issues.append(f"單日駕車估算路程約 {leg_total_km:.0f} km，請考慮拆成兩天或減少點數")

    return issues


def update_memory_with_day(day: int, day_plan: Dict[str, Any], memory: Dict[str, Any]) -> None:
    activities = day_plan.get("activities", []) if isinstance(day_plan, dict) else []
    for activity in activities:
        title = extract_title_from_activity(activity)
        if not title:
            continue
        memory.setdefault("visited_pois", []).append({"name": title, "day": day})
        if any(k in title for k in ["餐", "食", "咖啡", "市場", "居酒屋", "拉麵", "燒肉"]):
            memory.setdefault("used_restaurants", []).append({"name": title, "day": day})

    memory.setdefault("day_summaries", {})[str(day)] = {
        "theme": day_plan.get("theme", f"Day {day}"),
        "scheduled_pois": [
            extract_title_from_activity(a)
            for a in activities
            if extract_title_from_activity(a)
        ],
        "raw_activities": activities,
    }

