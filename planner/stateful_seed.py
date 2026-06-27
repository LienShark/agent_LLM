import json
import re
from typing import Any, Dict, List, Optional


_MEAL_WORDS = (
    "早餐",
    "午餐",
    "晚餐",
    "餐",
    "美食",
    "料理",
    "食堂",
    "餐廳",
    "咖啡",
    "甜點",
    "拉麵",
    "壽司",
    "燒肉",
    "居酒屋",
    "小吃",
    "夜市",
    "牛舌",
    "鰻魚",
    "豬排",
)
_SHOPPING_WORDS = ("購物", "商圈", "百貨", "商店街", "市場", "伴手禮", "outlet", "Outlet", "動漫店", "玩具")
_TRANSFER_WORDS = ("移動", "交通", "前往", "抵達", "機場", "車站", "搭車", "搭機", "check-in", "入住")
_REST_WORDS = ("休息", "自由活動", "緩衝", "飯店休息")
_FULL_DAY_WORDS = (
    "整天",
    "全天",
    "一整天",
    "full day",
    "主題樂園",
    "樂園",
    "園區",
    "迪士尼",
    "環球影城",
    "吉卜力公園",
    "Ghibli Park",
    "ghibli park",
    "滑雪",
    "雪場",
)
_PLACEHOLDER_WORDS = (
    "當地餐廳",
    "在地餐廳",
    "當地美食",
    "在地美食",
    "附近餐廳",
    "附近景點",
    "小眾景點",
    "特色餐廳",
    "自由活動",
    "市區探索",
    "待確認",
    "候選",
)


def as_plain_data(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "dict"):
        return value.dict()
    return value


def _as_dict(value: Any) -> Dict[str, Any]:
    value = as_plain_data(value)
    return value if isinstance(value, dict) else {}


def _shorten(text: Any, limit: int = 180) -> str:
    value = str(text or "").strip()
    return value if len(value) <= limit else value[:limit].rstrip() + "..."


def _parse_activity_line(value: str) -> Dict[str, Any]:
    text = str(value or "").strip()
    text = re.sub(r"^[•・\-\s]*", "", text)
    time_text = ""
    title = text
    match = re.match(r"^((?:\d{1,2}[:：]\d{2}\s*[-~～]\s*\d{1,2}[:：]\d{2})|上午|中午|下午|晚上|早上|傍晚)[:：\s-]*(.+)$", text)
    if match:
        time_text = match.group(1).replace("：", ":")
        title = match.group(2).strip()
    return {
        "time": time_text,
        "title": title,
        "type": infer_seed_activity_category({"title": title, "time": time_text}),
        "location": "",
        "why": "",
        "needs_verification": [],
    }


def normalise_stateful_itinerary(raw: Any) -> Dict[str, Any]:
    """Convert demo/final itinerary variants into one compact seed shape."""
    data = _as_dict(raw)
    if not data:
        return {}

    if isinstance(data.get("final_itinerary"), dict) and not (data.get("days") or data.get("itinerary")):
        data = data["final_itinerary"]

    days_raw = data.get("days") or data.get("itinerary") or []
    if isinstance(data.get("creative_plan"), dict) and not days_raw:
        days_raw = data["creative_plan"].get("itinerary") or []
    if not isinstance(days_raw, list):
        days_raw = []

    days: List[Dict[str, Any]] = []
    for idx, day_raw in enumerate(days_raw, start=1):
        day_item = _as_dict(day_raw)
        if not day_item:
            continue
        activities_raw = day_item.get("activities") or []
        if isinstance(day_item.get("timetable"), dict) and not activities_raw:
            activities_raw = day_item["timetable"].get("activities") or []
        if not isinstance(activities_raw, list):
            activities_raw = [activities_raw]

        activities: List[Dict[str, Any]] = []
        for activity_raw in activities_raw:
            if isinstance(activity_raw, str):
                activity = _parse_activity_line(activity_raw)
            else:
                activity_item = _as_dict(activity_raw)
                if not activity_item:
                    continue
                start = str(activity_item.get("start") or "").strip()
                end = str(activity_item.get("end") or "").strip()
                time_text = str(activity_item.get("time") or "").strip()
                if start and end and not time_text:
                    time_text = f"{start}-{end}"
                activity = {
                    "time": time_text,
                    "title": _shorten(activity_item.get("title") or activity_item.get("name") or activity_item.get("location")),
                    "type": str(activity_item.get("type") or "").strip(),
                    "location": _shorten(activity_item.get("location") or activity_item.get("area")),
                    "why": _shorten(activity_item.get("why") or activity_item.get("reason")),
                    "needs_verification": activity_item.get("needs_verification") or [],
                }
            if not activity.get("type"):
                activity["type"] = infer_seed_activity_category(activity)
            if activity.get("title"):
                activities.append(activity)

        days.append(
            {
                "day": day_item.get("day") or idx,
                "theme": _shorten(day_item.get("theme") or day_item.get("title") or f"Day {idx}", 120),
                "activities": activities,
            }
        )

    if not days:
        return {}
    return {
        "title": _shorten(data.get("title"), 160),
        "summary": _shorten(data.get("summary"), 240),
        "days": days,
        "assumptions": data.get("assumptions") or [],
        "not_included": data.get("not_included") or [],
        "schema_version": "stateful_seed_v1",
    }


def stateful_seed_for_state(state: Any) -> Dict[str, Any]:
    constraints = getattr(state, "constraints", None) or {}
    seed = constraints.get("stateful_seed_itinerary")
    if seed:
        return normalise_stateful_itinerary(seed)
    draft = getattr(state, "draft_itinerary", None)
    if draft:
        return normalise_stateful_itinerary(draft)
    return {}


def stateful_seed_json_for_state(state: Any, limit: int = 7000) -> str:
    seed = stateful_seed_for_state(state)
    if not seed:
        return "null"
    text = json.dumps(seed, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit].rstrip() + "...(truncated)"


def infer_days_from_stateful_seed(state: Any) -> int:
    seed = stateful_seed_for_state(state)
    days = seed.get("days") if isinstance(seed, dict) else []
    return len(days) if isinstance(days, list) else 0


def seed_activity_text(activity: Dict[str, Any]) -> str:
    return " ".join(
        str(activity.get(key) or "")
        for key in ("time", "title", "type", "location", "why")
    )


def is_placeholder_seed_activity(activity: Dict[str, Any]) -> bool:
    text = seed_activity_text(activity)
    title = str(activity.get("title") or "").strip()
    if any(word in text for word in _PLACEHOLDER_WORDS):
        return True
    return bool(re.fullmatch(r"(早餐|午餐|晚餐|用餐|餐廳|當地.+|附近.+|市區.+)", title))


def is_full_day_seed_activity(activity: Dict[str, Any]) -> bool:
    text = seed_activity_text(activity)
    return any(word.lower() in text.lower() for word in _FULL_DAY_WORDS)


def infer_seed_activity_category(activity: Dict[str, Any]) -> str:
    text = seed_activity_text(activity)
    raw_type = str(activity.get("type") or "").strip().lower()
    if raw_type in {"meal", "restaurant", "food"} or any(word in text for word in _MEAL_WORDS):
        return "meal"
    if raw_type in {"shopping", "shop"} or any(word in text for word in _SHOPPING_WORDS):
        return "shopping"
    if raw_type in {"transfer", "transport"} or any(word in text for word in _TRANSFER_WORDS):
        return "transport"
    if raw_type == "rest" or any(word in text for word in _REST_WORDS):
        return "backup"
    return "attraction"


def seed_activity_slot_hint(activity: Dict[str, Any]) -> str:
    text = seed_activity_text(activity)
    if "早餐" in text:
        return "breakfast"
    if "午餐" in text or "中午" in text:
        return "lunch"
    if "晚餐" in text:
        return "dinner"
    if any(word in text for word in ("晚上", "傍晚", "夜")):
        return "evening"
    if any(word in text for word in ("上午", "早上")):
        return "morning"
    if "下午" in text:
        return "afternoon"
    match = re.search(r"(\d{1,2}):(\d{2})", text)
    if match:
        hour = int(match.group(1))
        if hour < 10:
            return "breakfast"
        if hour < 12:
            return "morning"
        if hour < 14:
            return "lunch"
        if hour < 17:
            return "afternoon"
        if hour < 20:
            return "dinner"
        return "evening"
    return "any"


def _slot_hint_label(slot_hint: str) -> str:
    labels = {
        "breakfast": "早餐",
        "morning": "上午",
        "lunch": "午餐",
        "afternoon": "下午",
        "dinner": "晚餐",
        "evening": "晚上",
        "night": "夜間",
        "any": "",
    }
    return labels.get(str(slot_hint or "any"), "")


def seed_activity_keywords(activity: Dict[str, Any]) -> List[str]:
    text = seed_activity_text(activity)
    title = str(activity.get("title") or "").strip()
    keywords: List[str] = []
    if title and not is_placeholder_seed_activity(activity):
        keywords.append(title)
    for word in _MEAL_WORDS + _SHOPPING_WORDS + _FULL_DAY_WORDS:
        if word in text and word not in keywords:
            keywords.append(word)
    for token in re.split(r"[\s,，、/／｜|:：()（）]+", text):
        token = token.strip()
        if 2 <= len(token) <= 24 and token not in keywords and not any(p in token for p in _PLACEHOLDER_WORDS):
            keywords.append(token)
        if len(keywords) >= 6:
            break
    return keywords[:6]


def build_stateful_seed_search_topics(
    destination: str,
    seed: Any,
    max_topics: int = 8,
) -> List[Dict[str, Any]]:
    normalised = normalise_stateful_itinerary(seed)
    if not normalised:
        return []
    destination = str(destination or "").strip()
    topics: List[Dict[str, Any]] = []
    seen = set()

    for day in normalised.get("days") or []:
        day_num = day.get("day")
        for activity in day.get("activities") or []:
            if not isinstance(activity, dict):
                continue
            category = infer_seed_activity_category(activity)
            if category in {"transport", "backup"}:
                continue
            slot_hint = seed_activity_slot_hint(activity)
            title = str(activity.get("title") or "").strip()
            keywords = seed_activity_keywords(activity)
            if not keywords and not title:
                continue

            placeholder = is_placeholder_seed_activity(activity)
            if category == "meal":
                if placeholder:
                    food_terms = [k for k in keywords if any(word in k for word in _MEAL_WORDS)]
                    base = food_terms[0] if food_terms else "在地美食"
                    slot_label = _slot_hint_label(slot_hint)
                    queries = [
                        f"{destination} {base} 餐廳 推薦".strip(),
                        f"{destination} {slot_label} 餐廳".strip(),
                    ]
                else:
                    queries = [
                        f"{destination} {title}".strip(),
                        f"{title} {destination} 餐廳".strip(),
                    ]
            else:
                main_keyword = keywords[0] if keywords else title
                if placeholder:
                    queries = [
                        f"{destination} {main_keyword} 景點".strip(),
                        f"{destination} {main_keyword} 推薦".strip(),
                    ]
                else:
                    queries = [
                        f"{destination} {main_keyword}".strip(),
                        f"{main_keyword} {destination}".strip(),
                    ]

            cleaned_queries: List[str] = []
            for query in queries:
                query = re.sub(r"\s+", " ", query).strip()
                if not query or query in seen:
                    continue
                seen.add(query)
                cleaned_queries.append(query)
            if not cleaned_queries:
                continue
            topics.append(
                {
                    "queries": cleaned_queries[:3],
                    "category": category if category in {"attraction", "meal", "shopping"} else "attraction",
                    "slot_hint": slot_hint,
                    "user_intent": f"stateful 草稿第 {day_num} 天「{title}」需要查證或具體化。",
                    "priority": 5 if not placeholder else 4,
                }
            )
            if len(topics) >= max_topics:
                return topics
    return topics
