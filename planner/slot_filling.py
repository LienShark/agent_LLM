import json
import re
from datetime import date
from typing import Any, Dict, List, Optional

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from planner.route_legs import annotate_creative_plan_route_legs
from planner.stateful_seed import (
    infer_days_from_stateful_seed,
    infer_seed_activity_category,
    is_full_day_seed_activity,
    is_placeholder_seed_activity,
    seed_activity_slot_hint,
    seed_activity_text,
    stateful_seed_for_state,
)
from planner.slot_validation import (
    find_transfer_buffer_issues,
    find_blocking_slot_quality_issues,
    slot_quality_warning,
)
from planner.timetable import build_empty_timetable
from state.model import PlanningState


_CN_NUM = {
    "一": 1,
    "二": 2,
    "兩": 2,
    "俩": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

_MEAL_KEYWORDS = ("美食", "早餐", "午餐", "晚餐", "餐", "食", "咖啡", "甜點", "拉麵", "燒肉", "夜市", "鰻魚", "豬排", "烏龍")
_MEAL_PLACE_HINTS = (
    "餐廳", "食堂", "料理", "居酒屋", "咖啡", "café", "cafe", "拉麵", "壽司", "燒肉", "海鮮",
    "酒吧", "bistro", "restaurant",
)
_NON_MEAL_PLACE_HINTS = (
    "農場", "公園", "博物館", "美術館", "神社", "寺", "展望", "觀景", "塔", "滑雪", "雪場",
    "遊樂", "動物園", "纜車", "花田", "薰衣草", "瀑布", "城跡", "遺跡", "植物園", "水族館",
)
_SHOPPING_KEYWORDS = ("購物", "商圈", "百貨", "商店街", "地下街", "Outlet", "outlet", "市場")
_NON_PLACEHOLDER_TYPES = {"attraction", "meal", "shopping", "transport", "lodging"}
_PLACEHOLDER_KEYWORDS = ("自由活動", "休息", "市區探索", "市區自由", "自行安排")
_ARTICLE_TITLE_HINTS = ("攻略", "推薦", "完整", "指南", "一篇", "懶人包", "彙整", "Top", "TOP", "必去", "必逛", "前十大", "選")
_CRITICAL_ANCHOR_KEYWORDS = ("吉卜力", "ghibli", "賞雪", "滑雪", "雪場", "雪景", "snow", "ski")
_ANCHOR_SUFFIXES = ("遊覽", "參觀", "探索", "行程", "之旅", "活動", "體驗")
_ANCHOR_PREFIXES = (
    "繼續探索",
    "繼續參觀",
    "繼續遊覽",
    "繼續",
    "續逛",
    "再次",
    "深入",
    "完整",
    "全天",
    "整天",
    "前往",
    "探索",
    "參觀",
    "遊覽",
    "逛逛",
    "逛",
)
_ANCHOR_ALIAS_GROUPS = (
    ("吉卜力公園", "吉卜力", "ghibli park", "ghibli", "ジブリパーク", "ジブリ"),
    ("賞雪", "雪景", "雪場", "滑雪", "snow", "ski", "ski resort"),
)
MIN_FULL_DAY_ANCHOR_MINUTES = 240


def _parse_number_token(token: str) -> int:
    token = (token or "").strip()
    if not token:
        return 0
    if token.isdigit():
        return int(token)
    if token == "十":
        return 10
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_NUM.get(token, 0)


def _infer_days_from_date_range(query: str) -> int:
    value = str(query or "")
    year_match = re.search(r"(20\d{2})", value)
    default_year = int(year_match.group(1)) if year_match else 2000

    patterns = (
        r"(?:(20\d{2})\s*[年/-]?\s*)?(\d{1,2})[月/.-](\d{1,2})\s*(?:~|～|至|到|－|—)\s*(?:(20\d{2})\s*[年/-]?\s*)?(\d{1,2})[月/.-](\d{1,2})",
        r"(20\d{2})-(\d{1,2})-(\d{1,2})\s*(?:~|～|至|到|－|—)\s*(?:(20\d{2})-)?(\d{1,2})-(\d{1,2})",
    )
    for pattern in patterns:
        match = re.search(pattern, value)
        if not match:
            continue
        groups = match.groups()
        if len(groups) != 6:
            continue
        start_year = int(groups[0] or default_year)
        start_month = int(groups[1])
        start_day = int(groups[2])
        end_year = int(groups[3] or start_year)
        end_month = int(groups[4])
        end_day = int(groups[5])
        try:
            start = date(start_year, start_month, start_day)
            end = date(end_year, end_month, end_day)
            if end < start and not groups[3]:
                end = date(start_year + 1, end_month, end_day)
            days = (end - start).days + 1
            if days > 0:
                return max(1, min(days, 14))
        except ValueError:
            continue
    return 0


def _infer_trip_days(current_state: PlanningState, default: int = 5) -> int:
    constraints = current_state.constraints or {}
    for key in ("duration_days", "trip_days", "total_days", "num_days", "days"):
        value = constraints.get(key)
        if isinstance(value, int) and value > 0:
            return max(1, min(value, 14))

    query = current_state.user_query or ""
    range_days = _infer_days_from_date_range(query)
    if range_days:
        return range_days

    for pattern in (
        r"(\d+)\s*天(?:\s*(\d+)\s*夜)?",
        r"([一二兩俩三四五六七八九十]+)\s*天(?:\s*([一二兩俩三四五六七八九十]+)\s*夜)?",
    ):
        match = re.search(pattern, query)
        if match:
            days = _parse_number_token(match.group(1))
            if days > 0:
                return max(1, min(days, 14))

    for pattern in (r"(\d+)\s*夜", r"([一二兩俩三四五六七八九十]+)\s*夜"):
        match = re.search(pattern, query)
        if match:
            nights = _parse_number_token(match.group(1))
            if nights > 0:
                return max(1, min(nights + 1, 14))

    return default


def _shorten(value: Any, limit: int = 140) -> str:
    text = str(value or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def _min_real_activities_for_day(day: int, total_days: int, pace: str = "normal") -> int:
    if total_days <= 1:
        return 3
    if day == 1 or day == total_days:
        return 2 if pace != "packed" else 3
    if pace == "relaxed":
        return 3
    if pace == "packed":
        return 5
    return 4


def _candidate_pool_limit(total_days: int) -> int:
    days = max(1, int(total_days or 1))
    return min(100, max(32, 4 + days * 12))


def _seed_activity_payload(activity: Dict[str, Any], index: int) -> Dict[str, Any]:
    category = infer_seed_activity_category(activity)
    placeholder = is_placeholder_seed_activity(activity)
    full_day = is_full_day_seed_activity(activity)
    title = str(activity.get("title") or "").strip()
    return {
        "seed_activity_id": f"seed-a{index}",
        "time": str(activity.get("time") or "").strip(),
        "title": title,
        "type": category,
        "slot_hint": seed_activity_slot_hint(activity),
        "location": _shorten(activity.get("location"), 100),
        "why": _shorten(activity.get("why"), 180),
        "needs_verification": activity.get("needs_verification") or [],
        "placeholder": placeholder,
        "full_day_anchor": full_day,
        "lock_level": "placeholder" if placeholder else ("supporting" if category in {"transport", "backup"} else "anchor"),
        "match_text": _shorten(seed_activity_text(activity), 220),
    }


def _seed_day_payload(day: Dict[str, Any]) -> Dict[str, Any]:
    activities = day.get("activities") if isinstance(day.get("activities"), list) else []
    return {
        "day": day.get("day"),
        "theme": _shorten(day.get("theme"), 120),
        "activities": [
            _seed_activity_payload(activity, index)
            for index, activity in enumerate(activities, start=1)
            if isinstance(activity, dict)
        ],
    }


def _seed_days_by_number(seed: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    days = seed.get("days") if isinstance(seed, dict) else []
    by_day: Dict[int, Dict[str, Any]] = {}
    if not isinstance(days, list):
        return by_day
    for index, day in enumerate(days, start=1):
        if not isinstance(day, dict):
            continue
        try:
            day_num = int(day.get("day") or index)
        except (TypeError, ValueError):
            day_num = index
        by_day[day_num] = _seed_day_payload({**day, "day": day_num})
    return by_day


def _has_stateful_seed(current_state: PlanningState) -> bool:
    return bool(stateful_seed_for_state(current_state))


def _append_seed_fallback_warning(current_state: PlanningState, reason: str) -> None:
    if not _has_stateful_seed(current_state):
        return
    current_state.constraints.setdefault("slot_filling_warnings", []).append(
        {
            "reason": "stateful_seed_programmatic_fallback",
            "message": reason,
        }
    )


def _local_place_text(title: str, snippet: str = "") -> str:
    return f"{title} {snippet}".strip()


def _is_non_meal_place(text: str) -> bool:
    return any(hint in (text or "") for hint in _NON_MEAL_PLACE_HINTS)


def _has_meal_place_signal(text: str) -> bool:
    return any(hint in (text or "") for hint in _MEAL_PLACE_HINTS)


def looks_like_template_description(text: str, title: str = "") -> bool:
    value = str(text or "").strip()
    if not value:
        return True
    markers = (
        "可作為用餐候選",
        "值得在這個時段停下來好好逛",
        "是這次行程的候選地點",
        "適合穿插在戶外景觀",
        "是這次可考慮的滑雪",
        "目前資料顯示 Google 評分",
    )
    if any(marker in value for marker in markers):
        return True
    if title and value.startswith(title) and "目前資料顯示" in value:
        return True
    return False


def _resolve_candidate_type(
    *,
    title: str,
    snippet: str = "",
    spot_category: str = "",
    search_category: str = "",
) -> str:
    local = _local_place_text(title, snippet)
    if _is_non_meal_place(local):
        if any(k in local for k in _SHOPPING_KEYWORDS):
            return "shopping"
        return "attraction"
    if _has_meal_place_signal(local):
        return "meal"
    if any(k in local for k in _SHOPPING_KEYWORDS):
        return "shopping"
    if spot_category in ("meal", "shopping"):
        return str(spot_category)
    if search_category in ("meal", "shopping") and _has_meal_place_signal(local):
        return str(search_category)
    return "attraction"


def _candidate_type(interest: str, title: str, snippet: str = "") -> str:
    return _resolve_candidate_type(
        title=title,
        snippet=snippet,
        spot_category="",
        search_category=str(interest or ""),
    )


def _looks_like_article_title(title: str) -> bool:
    text = title or ""
    return any(k in text for k in _ARTICLE_TITLE_HINTS) or bool(re.search(r"\d+\s*(個|大|選)", text))


def _clean_candidate_title(value: str) -> str:
    text = str(value or "").strip()
    text = re.sub(r"^[•・\-\s]*", "", text)
    text = re.sub(r"^\d+\s*[.．、:：]?\s*", "", text)
    text = re.sub(r"^第[一二三四五六七八九十\d]+[名站點家：:\s]*", "", text)
    text = re.sub(r"[。．.,，;；]+$", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if "：" in text and len(text.split("：", 1)[0]) <= 8:
        text = text.split("：", 1)[-1].strip()
    if ":" in text and len(text.split(":", 1)[0]) <= 12:
        text = text.split(":", 1)[-1].strip()
    return text


def _is_probably_real_candidate(title: str) -> bool:
    text = _clean_candidate_title(title)
    if len(text) < 2 or len(text) > 32:
        return False
    if _looks_like_article_title(text):
        return False
    reject_words = ("相關", "資料", "交通", "地圖", "一次看", "總整理", "怎麼去", "完整介紹", "熱門景點", "經典景點")
    return not any(word in text for word in reject_words)


def _extract_candidate_names_from_text(text: str) -> List[str]:
    value = str(text or "")
    if not value:
        return []
    normalized = re.sub(r"[\n\r]+", "；", value)
    normalized = re.sub(r"\s*[·｜|]\s*", "；", normalized)
    normalized = re.sub(r"(?<=\D)(\d+)[.．、]\s*", r"；\1. ", normalized)
    raw_parts = re.split(r"[；;。]", normalized)
    names: List[str] = []
    for part in raw_parts:
        cleaned = _clean_candidate_title(part)
        if not cleaned:
            continue
        if "，" in cleaned and len(cleaned) > 16:
            cleaned = cleaned.split("，", 1)[0].strip()
        if "、" in cleaned and len(cleaned) > 16:
            for sub in cleaned.split("、"):
                sub = _clean_candidate_title(sub)
                if _is_probably_real_candidate(sub) and sub not in names:
                    names.append(sub)
            continue
        if _is_probably_real_candidate(cleaned) and cleaned not in names:
            names.append(cleaned)
    return names[:6]


def _candidate_seed_titles(spot: Dict[str, Any]) -> List[str]:
    title = str(spot.get("title") or "").strip()
    snippet = str(spot.get("snippet") or "").strip()
    seeds: List[str] = []
    if title and not _looks_like_article_title(title) and _is_probably_real_candidate(title):
        seeds.append(_clean_candidate_title(title))
    if seeds and spot.get("source") == "google_maps":
        return seeds[:1]
    for name in _extract_candidate_names_from_text(snippet):
        if name not in seeds:
            seeds.append(name)
    if not seeds and title:
        cleaned = _clean_candidate_title(title)
        if _is_probably_real_candidate(cleaned):
            seeds.append(cleaned)
    return seeds[:5]


def _balanced_candidate_sample(rows: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    """
    Keep the candidate pool diverse across search intents.

    Google Maps often returns many results for the first query. If we truncate
    directly, one topic such as "ramen" can fill the whole pool and starve later
    explicit user needs such as Pokemon or desserts. Round-robin by user intent
    keeps the pool broad while still preserving ranking within each query group.
    """
    groups: Dict[str, List[Dict[str, Any]]] = {}
    group_order: List[str] = []
    for row in rows:
        key = str(row.get("user_intent") or row.get("source_query") or row.get("category") or row.get("type") or "misc")
        if key not in groups:
            groups[key] = []
            group_order.append(key)
        groups[key].append(row)

    sampled: List[Dict[str, Any]] = []
    while len(sampled) < limit:
        progressed = False
        for key in group_order:
            bucket = groups.get(key) or []
            if not bucket:
                continue
            sampled.append(bucket.pop(0))
            progressed = True
            if len(sampled) >= limit:
                break
        if not progressed:
            break
    return sampled[:limit]


def _build_candidate_pool(current_state: PlanningState, limit: int = 32) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    seen_titles = set()

    for results in (current_state.search_results or {}).values():
        if not isinstance(results, list):
            continue
        for item in results:
            if item.get("tool") not in ("search_attractions", "search_attractions_v2") or "result" not in item:
                continue
            params = item.get("params") or {}
            interest = str(params.get("interest") or params.get("category") or "")
            param_queries = params.get("queries") if isinstance(params.get("queries"), list) else []
            raw = item.get("result")
            if isinstance(raw, dict) and raw.get("error"):
                continue
            if not isinstance(raw, list):
                continue
            for spot in raw:
                if not isinstance(spot, dict):
                    continue
                for title in _candidate_seed_titles(spot):
                    if not title or title in seen_titles:
                        continue
                    seen_titles.add(title)
                    snippet_raw = str(spot.get("snippet") or "")
                    ctype = _resolve_candidate_type(
                        title=title,
                        snippet=snippet_raw,
                        spot_category=str(spot.get("category") or ""),
                        search_category=str(params.get("category") or ""),
                    )
                    candidates.append(
                        {
                            "title": title,
                            "type": ctype,
                            "interest": interest,
                            "source_query": spot.get("source_query") or (param_queries[0] if param_queries else ""),
                            "category": spot.get("category") or params.get("category"),
                            "slot_hint": spot.get("slot_hint") or params.get("slot_hint"),
                            "user_intent": spot.get("user_intent") or params.get("user_intent"),
                            "snippet": _shorten(spot.get("snippet"), 120),
                            "address": _shorten(spot.get("address"), 100),
                            "rating": spot.get("rating"),
                            "reviews": spot.get("reviews"),
                            "opening_hours": spot.get("hours") or spot.get("opening_hours"),
                            "open_state": spot.get("open_state"),
                            "latitude": spot.get("latitude"),
                            "longitude": spot.get("longitude"),
                            "place_id": spot.get("place_id"),
                            "data_id": spot.get("data_id"),
                            "data_cid": spot.get("data_cid"),
                            "place_enriched": spot.get("place_enriched"),
                            "source": spot.get("source") or item.get("tool") or "search_attractions",
                            "source_title": spot.get("title"),
                            "link": spot.get("link"),
                            "thumbnail": spot.get("thumbnail"),
                            "snippet_full": spot.get("snippet"),
                        }
                    )

    sampled = _balanced_candidate_sample(candidates, limit)
    for idx, item in enumerate(sampled, start=1):
        ctype = str(item.get("type") or "attraction")
        item["candidate_id"] = f"{ctype}_{idx:03d}"
    return sampled


def build_timetable_skeleton_for_state(agent: Any, current_state: PlanningState) -> PlanningState:
    seed = stateful_seed_for_state(current_state)
    seed_days = _seed_days_by_number(seed)
    total_days = infer_days_from_stateful_seed(current_state) or _infer_trip_days(current_state)
    skeletons: List[Dict[str, Any]] = []
    for day in range(1, total_days + 1):
        skeleton = build_empty_timetable(day=day, constraints=current_state.constraints)
        seed_day = seed_days.get(day)
        if seed_day:
            skeleton["seed_theme"] = seed_day.get("theme")
            skeleton["seed_activities"] = seed_day.get("activities") or []
            skeleton["seed_policy"] = {
                "source": "stateful_seed",
                "respect_day": True,
                "anchor_rule": "non-placeholder attraction/meal/shopping activities should stay on this day unless impossible",
                "placeholder_rule": "placeholder activities should be replaced with real candidate_pool items",
            }
        skeletons.append(skeleton)

    if seed:
        current_state.constraints["stateful_seed_normalized"] = seed
    current_state.constraints["timetable_skeleton"] = skeletons
    current_state.constraints["slot_filling_meta"] = {
        "total_days": total_days,
        "status": "skeleton_ready",
        "stateful_seed_days": len(seed_days),
    }
    return current_state


def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _time_to_minutes(value: str) -> int:
    hour, minute = [int(x) for x in str(value).replace("：", ":").split(":", 1)]
    return hour * 60 + minute


def _overlaps(start_a: int, end_a: int, start_b: int, end_b: int) -> bool:
    return start_a < end_b and start_b < end_a


def _slot_ids_for_activity(time_blocks: List[Dict[str, Any]], start: str, end: str) -> List[str]:
    try:
        activity_start = _time_to_minutes(start)
        activity_end = _time_to_minutes(end)
    except Exception:
        return []
    slot_ids = []
    for block in time_blocks:
        try:
            block_start = _time_to_minutes(block.get("start"))
            block_end = _time_to_minutes(block.get("end"))
        except Exception:
            continue
        if _overlaps(block_start, block_end, activity_start, activity_end):
            slot_ids.append(str(block.get("slot_id")))
    return slot_ids


_SNOW_WORDS = ("滑雪", "滑學", "雪場", "雪上", "snow", "ski", "resort")
_NATURE_WORDS = ("自然", "公園", "溫泉", "湖", "山", "景觀", "青池", "運河")
_CULTURE_WORDS = ("文化", "歷史", "神宮", "寺", "博物館", "鐘樓", "美術館")


def _candidate_text(candidate: Dict[str, Any]) -> str:
    return " ".join(
        str(candidate.get(key) or "")
        for key in ("title", "type", "interest", "category", "source_query", "user_intent", "snippet", "address")
    ).lower()


def _is_snow_candidate(candidate: Dict[str, Any]) -> bool:
    text = _candidate_text(candidate)
    return any(word.lower() in text for word in _SNOW_WORDS)


def _candidate_family(candidate: Dict[str, Any]) -> str:
    title = str(candidate.get("title") or "")
    local = _local_place_text(title, str(candidate.get("snippet") or ""))
    ctype = str(candidate.get("type") or "").lower()
    if _is_snow_candidate(candidate):
        return "snow"
    if ctype == "shopping":
        return "shopping"
    if ctype == "meal" and _has_meal_place_signal(local) and not _is_non_meal_place(local):
        return "meal"
    if _is_non_meal_place(local) or "農場" in title:
        return "nature"
    if any(word in local for word in _NATURE_WORDS):
        return "nature"
    if any(word in local for word in _CULTURE_WORDS):
        return "culture"
    return ctype or "attraction"


def _friendly_intent(candidate: Dict[str, Any]) -> str:
    raw = str(candidate.get("user_intent") or "").strip()
    raw = re.sub(r"^(程式保底|系統保底)\s*[：:]\s*", "", raw)
    raw = raw.replace("使用者", "你")
    if raw:
        return raw
    if _is_snow_candidate(candidate):
        return "你提到想滑雪，這個候選適合拿來安排滑雪日。"
    return ""


def _review_text(candidate: Dict[str, Any]) -> str:
    rating = candidate.get("rating")
    reviews = candidate.get("reviews")
    if rating and reviews:
        return f"Google 評分 {rating}（{reviews} 則評論）"
    if rating:
        return f"Google 評分 {rating}"
    if reviews:
        return f"{reviews} 則評論"
    return ""


def _candidate_description(candidate: Dict[str, Any]) -> str:
    title = str(candidate.get("title") or "這個地點")
    family = _candidate_family(candidate)
    snippet = str(candidate.get("snippet_full") or candidate.get("snippet") or "").strip()
    if (
        snippet
        and len(snippet) >= 28
        and not looks_like_template_description(snippet, title)
        and title not in snippet[:20]
    ):
        return snippet[:180].rstrip("。") + "。"

    if "農場" in title:
        base = (
            f"{title} 以花田與農場風景為主，適合拍照散步；"
            "園內可能有甜點或乳製品小舖，但通常不能取代一頓正餐（尤其海鮮餐）。"
        )
    elif family == "snow":
        base = f"{title} 是滑雪／雪場體驗，這段時間適合實際上雪，不是路過看一眼而已。"
    elif family == "meal":
        base = f"{title} 是餐飲類候選，適合安排成正餐時段。"
    elif family == "shopping":
        base = f"{title} 適合逛街、買伴手禮或順路採買。"
    elif family == "culture":
        base = f"{title} 偏重文化、歷史或市區探索，節奏可以走慢一點。"
    elif family == "nature":
        base = f"{title} 以戶外景觀與放鬆散步為主，適合穿插在行程中段喘口氣。"
    elif "巧克力" in title or "白色戀人" in title:
        base = f"{title} 結合工廠參觀與甜點體驗，適合喜歡拍照、買伴手禮的人。"
    else:
        base = f"{title} 是這趟行程的景點候選，建議預留時間慢慢逛。"

    review = _review_text(candidate)
    if review:
        base += f"（{review}）"
    return base


def _candidate_display_reason(candidate: Optional[Dict[str, Any]], fallback: str = "") -> str:
    if not candidate:
        return fallback.replace("系統補上的", "安排").strip()
    intent = _friendly_intent(candidate)
    desc = _candidate_description(candidate)
    if intent:
        return f"{intent} {desc}"
    return desc


def _candidate_pros_cons(candidate: Dict[str, Any]) -> Dict[str, List[str]]:
    pros: List[str] = []
    cons: List[str] = []
    review = _review_text(candidate)
    if review:
        pros.append(review)
    else:
        cons.append("目前沒有評分資料，建議再人工確認")
    intent = _friendly_intent(candidate)
    if intent:
        pros.append(intent)
    if candidate.get("address"):
        pros.append(f"有地址資料：{candidate.get('address')}")
    else:
        cons.append("地址資料不足")
    if candidate.get("opening_hours"):
        pros.append("有營業時間資料")
    else:
        cons.append("營業時間待確認")
    if candidate.get("source_query"):
        pros.append(f"由搜尋「{candidate.get('source_query')}」找到")
    return {"pros": pros[:3], "cons": cons[:2]}


def _alternative_payload(candidate: Dict[str, Any], selected: bool = False) -> Dict[str, Any]:
    pros_cons = _candidate_pros_cons(candidate)
    return {
        "candidate_id": candidate.get("candidate_id"),
        "title": candidate.get("title"),
        "type": candidate.get("type"),
        "family": _candidate_family(candidate),
        "interest": candidate.get("interest"),
        "address": candidate.get("address"),
        "rating": candidate.get("rating"),
        "reviews": candidate.get("reviews"),
        "opening_hours": candidate.get("opening_hours"),
        "source_query": candidate.get("source_query"),
        "user_intent": _friendly_intent(candidate),
        "link": candidate.get("link"),
        "selected": selected,
        "reason": "目前排入" if selected else "同類型候選，可讓使用者改選",
        "description": _candidate_description(candidate),
        "review_summary": _review_text(candidate),
        "thumbnail": candidate.get("thumbnail"),
        "pros": pros_cons["pros"],
        "cons": pros_cons["cons"],
    }


def _alternatives_for_candidate(
    candidate: Optional[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    limit: int = 3,
    exclude_ids: Optional[set] = None,
) -> List[Dict[str, Any]]:
    if not candidate:
        return []
    excluded = {str(item) for item in (exclude_ids or set()) if str(item).strip()}
    ctype = str(candidate.get("type") or "attraction")
    interest = candidate.get("interest")
    selected_id = str(candidate.get("candidate_id") or "")
    ranked = [candidate]

    def _eligible(item: Dict[str, Any]) -> bool:
        cid = str(item.get("candidate_id") or "")
        if cid == selected_id or cid in excluded:
            return False
        local = _local_place_text(str(item.get("title") or ""), str(item.get("snippet") or ""))
        if ctype == "meal":
            if str(item.get("type") or "") != "meal":
                return False
            if _is_non_meal_place(local):
                return False
            return _has_meal_place_signal(local)
        if ctype == "shopping":
            return str(item.get("type") or "") == "shopping"
        return _candidate_family(item) == _candidate_family(candidate)

    peers = [item for item in candidates if _eligible(item)]
    if ctype not in ("meal", "shopping"):
        same_interest = [
            item for item in peers
            if bool(interest)
            and item.get("interest") == interest
            and item not in ranked
        ]
        ranked.extend(same_interest)
        ranked.extend(item for item in peers if item not in ranked)
    else:
        ranked.extend(peers)
    return [_alternative_payload(item, selected=(idx == 0)) for idx, item in enumerate(ranked[:limit])]


def _normalise_activity(
    raw: Dict[str, Any],
    day: int,
    index: int,
    candidate_by_id: Dict[str, Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    time_blocks: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None

    candidate_id = raw.get("candidate_id")
    ctype = str(raw.get("type") or "").strip() or "attraction"
    candidate = candidate_by_id.get(str(candidate_id)) if candidate_id else None
    if ctype in ("attraction", "meal", "shopping") and not candidate:
        return None

    title = str(raw.get("title") or (candidate or {}).get("title") or "").strip()
    start = str(raw.get("start") or "").strip()
    end = str(raw.get("end") or "").strip()
    if not title or not start or not end:
        return None

    occupied_slot_ids = raw.get("occupied_slot_ids")
    if not isinstance(occupied_slot_ids, list) or not occupied_slot_ids:
        occupied_slot_ids = _slot_ids_for_activity(time_blocks, start, end)
    occupied_slot_ids = [str(x) for x in occupied_slot_ids if str(x).strip()]

    occupied_blocks = [b for b in time_blocks if b.get("slot_id") in occupied_slot_ids]
    unusable = [b.get("slot_id") for b in occupied_blocks if not b.get("usable")]

    candidate_payload = _alternative_payload(candidate, selected=True) if candidate else None
    return {
        "activity_id": str(raw.get("activity_id") or f"day{day}-a{index}"),
        "day": day,
        "candidate_id": str(candidate_id) if candidate_id else None,
        "title": title,
        "type": ctype,
        "start": start,
        "end": end,
        "duration_minutes": max(0, _time_to_minutes(end) - _time_to_minutes(start)),
        "occupied_slot_ids": occupied_slot_ids,
        "source": "llm_slot_filling",
        "reason": _shorten(_candidate_display_reason(candidate, str(raw.get("reason") or "")), 220),
        "candidate": candidate_payload,
        "address": (candidate or {}).get("address"),
        "rating": (candidate or {}).get("rating"),
        "reviews": (candidate or {}).get("reviews"),
        "review_summary": _review_text(candidate or {}),
        "latitude": (candidate or {}).get("latitude"),
        "longitude": (candidate or {}).get("longitude"),
        "place_id": (candidate or {}).get("place_id"),
        "source_query": (candidate or {}).get("source_query"),
        "user_intent": _friendly_intent(candidate or {}),
        "thumbnail": (candidate or {}).get("thumbnail"),
        "description": _candidate_description(candidate) if candidate else None,
        "alternatives": _alternatives_for_candidate(candidate, candidates),
        "constraints": {
            "fits_user_availability": not bool(unusable),
            "occupied_unusable_slot_ids": unusable,
            "opening_hours_known": bool((candidate or {}).get("opening_hours")),
            "opening_hours": (candidate or {}).get("opening_hours"),
        },
    }


def _attach_activities_to_blocks(
    time_blocks: List[Dict[str, Any]],
    activities: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    blocks = [dict(block, activity_id=None, overlap_activity_ids=[]) for block in time_blocks]
    block_by_id = {str(block.get("slot_id")): block for block in blocks}
    for activity in activities:
        for slot_id in activity.get("occupied_slot_ids") or []:
            block = block_by_id.get(str(slot_id))
            if not block:
                continue
            if block["activity_id"] is None:
                block["activity_id"] = activity["activity_id"]
            else:
                block["overlap_activity_ids"].append(activity["activity_id"])
    return blocks


def _refresh_alternatives_for_rendered_days(
    rendered_days: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
) -> None:
    candidate_by_id = {str(item.get("candidate_id")): item for item in candidates}
    scheduled_ids = {
        str(activity.get("candidate_id"))
        for day_item in rendered_days
        for activity in (day_item.get("timetable", {}).get("activities") or [])
        if isinstance(activity, dict) and activity.get("candidate_id")
    }

    for day_item in rendered_days:
        for activity in day_item.get("timetable", {}).get("activities") or []:
            if not isinstance(activity, dict):
                continue
            candidate_id = str(activity.get("candidate_id") or "")
            candidate = candidate_by_id.get(candidate_id)
            if not candidate:
                activity["alternatives"] = []
                continue
            activity["alternatives"] = _alternatives_for_candidate(
                candidate,
                candidates,
                exclude_ids=scheduled_ids - {candidate_id},
            )


def _is_placeholder_activity(activity: Dict[str, Any]) -> bool:
    title = str(activity.get("title") or "")
    return any(keyword in title for keyword in _PLACEHOLDER_KEYWORDS)


def _real_activity_count(day_item: Dict[str, Any]) -> int:
    activities = day_item.get("timetable", {}).get("activities") or []
    count = 0
    for activity in activities:
        if not isinstance(activity, dict):
            continue
        if activity.get("type") not in _NON_PLACEHOLDER_TYPES:
            continue
        if _is_placeholder_activity(activity):
            continue
        count += 1
    return count


def _has_overlong_sparse_activity(day_item: Dict[str, Any]) -> bool:
    activities = day_item.get("timetable", {}).get("activities") or []
    real_count = _real_activity_count(day_item)
    for activity in activities:
        if not isinstance(activity, dict):
            continue
        if activity.get("type") in ("transfer", "rest"):
            continue
        duration = activity.get("duration_minutes") or 0
        if duration >= 240 and real_count <= 2:
            return True
    return False


def _sparse_day_issues(
    rendered_days: List[Dict[str, Any]],
    pace: str,
    current_state: Optional[PlanningState] = None,
) -> List[Dict[str, Any]]:
    total_days = len(rendered_days)
    issues: List[Dict[str, Any]] = []
    for item in rendered_days:
        day = int(item.get("day") or 0)
        full_day_status = _full_day_anchor_status(current_state, item)
        if full_day_status and full_day_status.get("matched"):
            total_duration = int(full_day_status.get("total_duration") or 0)
            if total_duration >= MIN_FULL_DAY_ANCHOR_MINUTES:
                continue
            issues.append(
                {
                    "day": day,
                    "reason": "full_day_anchor_too_short",
                    "titles": full_day_status.get("titles") or [],
                    "duration_minutes": total_duration,
                    "required_minutes": MIN_FULL_DAY_ANCHOR_MINUTES,
                    "message": "整天型 anchor 已出現在行程中，但安排時間太短。",
                }
            )
            continue
        real_count = _real_activity_count(item)
        required = _min_real_activities_for_day(day, total_days, pace)
        if real_count < required:
            issues.append(
                {
                    "day": day,
                    "reason": "too_few_real_activities",
                    "real_count": real_count,
                    "required": required,
                }
            )
        if _has_overlong_sparse_activity(item):
            issues.append(
                {
                    "day": day,
                    "reason": "overlong_single_activity",
                    "message": "單一活動時間過長且缺少午餐/周邊景點/休息以外的安排",
                }
            )
    return issues


def _compact_match_text(value: Any) -> str:
    return re.sub(r"[\s　・･\-_—－~～:：,，.。()（）/／|｜]+", "", str(value or "").lower())


def _anchor_core_terms(value: Any) -> List[str]:
    compact = _compact_match_text(value)
    if not compact:
        return []

    terms: List[str] = []
    queue: List[str] = []
    prefixes = sorted((_compact_match_text(item) for item in _ANCHOR_PREFIXES), key=len, reverse=True)
    suffixes = sorted((_compact_match_text(item) for item in _ANCHOR_SUFFIXES), key=len, reverse=True)

    def add(term: str) -> None:
        if len(term) >= 2 and term not in terms:
            terms.append(term)
            queue.append(term)

    add(compact)
    index = 0
    while index < len(queue):
        term = queue[index]
        index += 1
        for prefix in prefixes:
            if prefix and term.startswith(prefix):
                add(term[len(prefix):])
        for suffix in suffixes:
            if suffix and term.endswith(suffix):
                add(term[: -len(suffix)])

    for group in _ANCHOR_ALIAS_GROUPS:
        aliases = [_compact_match_text(alias) for alias in group]
        if any(alias and alias in compact for alias in aliases):
            for alias in aliases:
                add(alias)

    return terms


def _seed_title_matches_day(title: str, day_text: str) -> bool:
    compact_day = _compact_match_text(day_text)
    core_terms = _anchor_core_terms(title)
    if not core_terms:
        return True
    if any(term in compact_day for term in core_terms):
        return True
    tokens = [
        _compact_match_text(token)
        for token in re.split(r"[\s,，、/／｜|:：()（）]+", title)
        if len(_compact_match_text(token)) >= 3
    ]
    return bool(tokens and any(token in compact_day for token in tokens))


def _full_day_anchor_titles_by_day(current_state: PlanningState) -> Dict[int, List[str]]:
    seed = stateful_seed_for_state(current_state)
    seed_days = _seed_days_by_number(seed)
    by_day: Dict[int, List[str]] = {}
    for day_num, seed_day in seed_days.items():
        titles = []
        for activity in seed_day.get("activities") or []:
            if not isinstance(activity, dict):
                continue
            if activity.get("lock_level") != "anchor" or not activity.get("full_day_anchor"):
                continue
            title = str(activity.get("title") or "").strip()
            if title:
                titles.append(title)
        if titles:
            by_day[day_num] = titles
    return by_day


def _full_day_anchor_status(
    current_state: Optional[PlanningState],
    day_item: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    if current_state is None:
        return None
    try:
        day_num = int(day_item.get("day") or 0)
    except (TypeError, ValueError):
        return None
    titles = _full_day_anchor_titles_by_day(current_state).get(day_num, [])
    if not titles:
        return None

    day_text = _rendered_activity_text(day_item)
    matched_titles = [title for title in titles if _seed_title_matches_day(title, day_text)]
    if not matched_titles:
        return {"has_anchor": True, "matched": False, "total_duration": 0, "titles": titles}

    total_duration = 0
    for activity in day_item.get("timetable", {}).get("activities") or []:
        if not isinstance(activity, dict):
            continue
        text = _rendered_day_text({"activities": [], "timetable": {"activities": [activity]}})
        if any(_seed_title_matches_day(title, text) for title in matched_titles):
            duration = activity.get("duration_minutes") or 0
            if isinstance(duration, (int, float)):
                total_duration += int(duration)
    return {
        "has_anchor": True,
        "matched": True,
        "total_duration": total_duration,
        "titles": matched_titles,
    }


def _critical_missing_anchor_issues(issues: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for issue in issues or []:
        if not isinstance(issue, dict) or issue.get("type") != "missing_anchor":
            continue
        text = " ".join(str(issue.get(key) or "") for key in ("title", "message")).lower()
        if any(keyword in text for keyword in _CRITICAL_ANCHOR_KEYWORDS):
            rows.append(issue)
    return rows


def _safe_time_to_minutes(value: Any) -> int:
    try:
        return _time_to_minutes(str(value or ""))
    except Exception:
        return -1


def _template_activity_types(template: Dict[str, Any]) -> set[str]:
    types = template.get("types")
    if isinstance(types, list):
        return {str(item) for item in types if str(item).strip()}
    one_type = str(template.get("type") or "").strip()
    return {one_type} if one_type else set()


def _slot_hint_matches_start(slot_hint: str, start: str) -> bool:
    hint = str(slot_hint or "any").lower()
    if hint == "any":
        return True
    minutes = _safe_time_to_minutes(start)
    if minutes < 0:
        return True
    hour = minutes // 60
    return (
        (hint == "breakfast" and hour < 10)
        or (hint == "morning" and 9 <= hour < 12)
        or (hint == "lunch" and 11 <= hour < 14)
        or (hint == "afternoon" and 13 <= hour < 17)
        or (hint == "dinner" and 17 <= hour < 20)
        or (hint in {"evening", "night"} and hour >= 17)
    )


def _seed_anchor_keywords(activity: Dict[str, Any]) -> List[str]:
    title = str(activity.get("title") or "").strip()
    if not title:
        return []
    keywords = list(_anchor_core_terms(title))
    for token in re.split(r"[\s,，、/／｜|:：()（）]+", title):
        cleaned = _compact_match_text(token)
        if len(cleaned) >= 2 and cleaned not in keywords:
            keywords.append(cleaned)
    return keywords[:8]


def _seed_anchor_keywords_for_template(
    skeleton: Dict[str, Any],
    template: Dict[str, Any],
) -> List[str]:
    template_types = _template_activity_types(template)
    if not template_types:
        return []
    keywords: List[str] = []
    for activity in skeleton.get("seed_activities") or []:
        if not isinstance(activity, dict):
            continue
        if activity.get("lock_level") != "anchor":
            continue
        category = str(activity.get("type") or "")
        if category not in template_types:
            continue
        if not activity.get("full_day_anchor") and not _slot_hint_matches_start(
            str(activity.get("slot_hint") or "any"),
            str(template.get("start") or ""),
        ):
            continue
        for keyword in _seed_anchor_keywords(activity):
            if keyword not in keywords:
                keywords.append(keyword)
    return keywords[:8]


def _rendered_day_text(day_item: Dict[str, Any]) -> str:
    rows: List[str] = []
    rows.append(str(day_item.get("theme") or ""))
    rows.append(_rendered_activity_text(day_item))
    return " ".join(rows)


def _rendered_activity_text(day_item: Dict[str, Any]) -> str:
    rows: List[str] = []
    for line in day_item.get("activities") or []:
        rows.append(str(line))
    for activity in day_item.get("timetable", {}).get("activities") or []:
        if not isinstance(activity, dict):
            continue
        rows.extend(
            str(activity.get(key) or "")
            for key in ("title", "type", "reason", "source_query", "user_intent", "description")
        )
    return " ".join(rows)


def _stateful_seed_alignment_review(
    current_state: PlanningState,
    rendered_days: List[Dict[str, Any]],
) -> Dict[str, Any]:
    seed = stateful_seed_for_state(current_state)
    seed_days = _seed_days_by_number(seed)
    if not seed_days:
        return {"status": "not_applicable", "issues": []}

    rendered_by_day = {
        int(item.get("day") or index): item
        for index, item in enumerate(rendered_days, start=1)
        if isinstance(item, dict)
    }
    issues: List[Dict[str, Any]] = []
    placeholder_terms = ("當地餐廳", "在地餐廳", "當地美食", "在地美食", "附近景點", "小眾景點")

    for day_num, seed_day in seed_days.items():
        rendered = rendered_by_day.get(day_num)
        day_text = _rendered_activity_text(rendered or {})
        if not rendered:
            issues.append({"type": "missing_seed_day", "day": day_num})
            continue

        for activity in seed_day.get("activities") or []:
            if not isinstance(activity, dict):
                continue
            title = str(activity.get("title") or "").strip()
            category = str(activity.get("type") or "")
            if activity.get("lock_level") == "anchor" and category in {"attraction", "meal", "shopping"}:
                if title and not _seed_title_matches_day(title, day_text):
                    issues.append(
                        {
                            "type": "missing_anchor",
                            "day": day_num,
                            "title": title,
                            "slot_hint": activity.get("slot_hint"),
                        }
                    )

        if any(term in day_text for term in placeholder_terms):
            issues.append(
                {
                    "type": "placeholder_unfilled",
                    "day": day_num,
                    "message": "輸出仍含 placeholder 字眼，應替換成真實候選。",
                }
            )

    return {
        "status": "ok" if not issues else "needs_review",
        "issues": issues,
    }


def _legacy_activity_lines(activities: List[Dict[str, Any]]) -> List[str]:
    lines = []
    for item in activities:
        start = item.get("start")
        end = item.get("end")
        title = item.get("title")
        if start and end and title:
            lines.append(f"{start}-{end} {title}")
    return lines


def _append_slot_quality_warning(
    current_state: PlanningState,
    reason: str,
    issues: List[Dict[str, Any]],
) -> None:
    if not issues:
        return
    current_state.constraints.setdefault("slot_filling_warnings", []).append(
        slot_quality_warning(reason, issues)
    )


def _slot_filling_warnings(
    current_state: PlanningState,
    extra: Optional[List[Any]] = None,
) -> List[Any]:
    rows: List[Any] = []
    if isinstance(extra, list):
        rows.extend(extra)
    existing = current_state.constraints.get("slot_filling_warnings")
    if isinstance(existing, list):
        rows.extend(existing)
    elif existing:
        rows.append(existing)
    return rows


def _annotate_plan_and_collect_transfer_issues(
    creative_plan: Dict[str, Any],
    current_state: PlanningState,
) -> tuple[Dict[str, Any], List[Dict[str, Any]]]:
    annotated = annotate_creative_plan_route_legs(
        creative_plan,
        transport_pref=str((current_state.constraints or {}).get("transport_pref") or "public"),
    )
    transfer_issues = find_transfer_buffer_issues(annotated.get("itinerary") or [])
    if transfer_issues:
        warning = slot_quality_warning("transfer_buffer_short", transfer_issues)
        current_state.constraints.setdefault("slot_filling_warnings", []).append(warning)
        warnings = annotated.get("slot_filling_warnings")
        if not isinstance(warnings, list):
            warnings = []
        annotated["slot_filling_warnings"] = warnings + [warning]
    return annotated, transfer_issues


def _candidate_groups(candidates: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    groups: Dict[str, List[Dict[str, Any]]] = {"attraction": [], "meal": [], "shopping": []}
    for item in candidates:
        ctype = str(item.get("type") or "attraction")
        groups.setdefault(ctype, []).append(item)
    return groups


def _pick_candidate(
    groups: Dict[str, List[Dict[str, Any]]],
    preferred_types: List[str],
    used_ids: set,
    preferred_families: Optional[List[str]] = None,
    avoid_families: Optional[set] = None,
    preferred_keywords: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    preferred_families = preferred_families or []
    avoid_families = {str(item) for item in (avoid_families or set())}
    preferred_keywords = [str(item).lower() for item in (preferred_keywords or []) if str(item).strip()]
    preferred_compact_keywords = [_compact_match_text(item) for item in preferred_keywords]

    def allowed(item: Dict[str, Any]) -> bool:
        cid = item.get("candidate_id")
        if cid in used_ids:
            return False
        return _candidate_family(item) not in avoid_families

    if preferred_families:
        for family in preferred_families:
            for rows in groups.values():
                for item in rows:
                    if allowed(item) and _candidate_family(item) == family:
                        used_ids.add(item.get("candidate_id"))
                        return item

    if preferred_keywords:
        for ctype in preferred_types:
            for item in groups.get(ctype, []):
                text = _candidate_text(item)
                compact_text = _compact_match_text(text)
                if allowed(item) and any(
                    keyword in text or (compact_keyword and compact_keyword in compact_text)
                    for keyword, compact_keyword in zip(preferred_keywords, preferred_compact_keywords)
                ):
                    used_ids.add(item.get("candidate_id"))
                    return item

    for ctype in preferred_types:
        for item in groups.get(ctype, []):
            cid = item.get("candidate_id")
            if allowed(item):
                used_ids.add(cid)
                return item
    for rows in groups.values():
        for item in rows:
            cid = item.get("candidate_id")
            if allowed(item):
                used_ids.add(cid)
                return item
    return None


def _full_day_anchor_activity_for_skeleton(skeleton: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    for activity in skeleton.get("seed_activities") or []:
        if not isinstance(activity, dict):
            continue
        if activity.get("lock_level") == "anchor" and activity.get("full_day_anchor"):
            return activity
    return None


def _candidate_matches_anchor(candidate: Dict[str, Any], seed_activity: Dict[str, Any]) -> bool:
    text = _candidate_text(candidate)
    compact_text = _compact_match_text(text)
    for keyword in _seed_anchor_keywords(seed_activity):
        compact_keyword = _compact_match_text(keyword)
        if keyword.lower() in text or (compact_keyword and compact_keyword in compact_text):
            return True
    return False


def _pick_full_day_anchor_candidate(
    groups: Dict[str, List[Dict[str, Any]]],
    seed_activity: Dict[str, Any],
    used_ids: set,
) -> Optional[Dict[str, Any]]:
    preferred_type = str(seed_activity.get("type") or "attraction")
    preferred_types = [preferred_type] if preferred_type in groups else ["attraction", "shopping"]
    for ctype in preferred_types + [key for key in groups.keys() if key not in preferred_types]:
        for candidate in groups.get(ctype, []):
            cid = candidate.get("candidate_id")
            if cid in used_ids:
                continue
            if _candidate_matches_anchor(candidate, seed_activity):
                used_ids.add(cid)
                return candidate
    return None


def _make_full_day_anchor_activity(
    *,
    day: int,
    time_blocks: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    candidate: Dict[str, Any],
    seed_activity: Dict[str, Any],
) -> Dict[str, Any]:
    title = str(candidate.get("title") or seed_activity.get("title") or "整天活動")
    return _make_structured_activity(
        day=day,
        index=1,
        start="10:00",
        end="16:30",
        activity_type=str(candidate.get("type") or seed_activity.get("type") or "attraction"),
        time_blocks=time_blocks,
        candidates=candidates,
        candidate=candidate,
        title=title,
        reason="這是 stateful seed 標示的整天型 anchor，先鎖定主要時段，避免被一般 90 分鐘模板壓縮。",
    )


def _make_structured_activity(
    *,
    day: int,
    index: int,
    start: str,
    end: str,
    activity_type: str,
    time_blocks: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    candidate: Optional[Dict[str, Any]] = None,
    title: Optional[str] = None,
    reason: str = "",
) -> Dict[str, Any]:
    occupied_slot_ids = _slot_ids_for_activity(time_blocks, start, end)
    occupied_blocks = [b for b in time_blocks if b.get("slot_id") in occupied_slot_ids]
    unusable = [b.get("slot_id") for b in occupied_blocks if not b.get("usable")]
    resolved_title = title or (candidate or {}).get("title") or activity_type
    candidate_payload = _alternative_payload(candidate, selected=True) if candidate else None
    return {
        "activity_id": f"day{day}-a{index}",
        "day": day,
        "candidate_id": (candidate or {}).get("candidate_id"),
        "title": resolved_title,
        "type": activity_type,
        "start": start,
        "end": end,
        "duration_minutes": max(0, _time_to_minutes(end) - _time_to_minutes(start)),
        "occupied_slot_ids": occupied_slot_ids,
        "source": "programmatic_slot_filling",
        "reason": _shorten(_candidate_display_reason(candidate, reason), 220),
        "candidate": candidate_payload,
        "address": (candidate or {}).get("address"),
        "rating": (candidate or {}).get("rating"),
        "reviews": (candidate or {}).get("reviews"),
        "review_summary": _review_text(candidate or {}),
        "latitude": (candidate or {}).get("latitude"),
        "longitude": (candidate or {}).get("longitude"),
        "place_id": (candidate or {}).get("place_id"),
        "source_query": (candidate or {}).get("source_query"),
        "user_intent": _friendly_intent(candidate or {}),
        "thumbnail": (candidate or {}).get("thumbnail"),
        "description": _candidate_description(candidate) if candidate else None,
        "alternatives": _alternatives_for_candidate(candidate, candidates),
        "constraints": {
            "fits_user_availability": not bool(unusable),
            "occupied_unusable_slot_ids": unusable,
            "opening_hours_known": bool((candidate or {}).get("opening_hours")),
            "opening_hours": (candidate or {}).get("opening_hours"),
        },
    }


def _programmatic_day_template(day: int, total_days: int) -> List[Dict[str, Any]]:
    if day == 1:
        return [
            {"start": "13:30", "end": "14:30", "type": "transport", "label": "抵達後前往市區"},
            {"start": "15:00", "end": "16:30", "types": ["shopping", "attraction"], "keywords": ["寶可夢", "pokemon", "pokémon", "ポケモン", "電玩", "遊戲"]},
            {"start": "18:00", "end": "19:30", "types": ["meal"], "keywords": ["拉麵"]},
        ]
    if day == total_days:
        return [
            {"start": "10:00", "end": "11:30", "types": ["shopping", "attraction"], "keywords": ["電玩", "遊戲", "動漫", "寶可夢", "pokemon", "pokémon", "ポケモン"]},
            {"start": "12:00", "end": "13:15", "types": ["meal"], "keywords": ["牛舌"]},
            {"start": "14:00", "end": "15:00", "type": "transport", "label": "前往機場／車站"},
        ]
    return [
        {"start": "10:00", "end": "11:30", "types": ["attraction", "shopping"], "keywords": ["寶可夢", "pokemon", "pokémon", "ポケモン", "電玩", "遊戲"]},
        {"start": "11:30", "end": "12:00", "type": "transfer", "label": "移動與緩衝"},
        {"start": "12:00", "end": "13:30", "types": ["meal"], "keywords": ["壽喜燒", "牛舌"]},
        {"start": "14:00", "end": "16:00", "types": ["shopping", "attraction"], "keywords": ["商店街", "文化", "公園", "博物館"]},
        {"start": "16:00", "end": "16:30", "type": "transfer", "label": "移動與休息"},
        {"start": "16:30", "end": "18:00", "types": ["shopping", "attraction"], "keywords": ["電玩", "遊戲", "動漫"]},
        {"start": "18:30", "end": "20:00", "types": ["meal"], "keywords": ["燒肉", "日式燒肉"]},
    ]


def _build_programmatic_creative_plan(
    current_state: PlanningState,
    skeletons: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    note: str,
) -> Optional[Dict[str, Any]]:
    if not candidates:
        return None
    groups = _candidate_groups(candidates)
    used_ids: set = set()
    total_days = len(skeletons)
    rendered_days: List[Dict[str, Any]] = []
    wants_snow = any(word in str(current_state.user_query or "").lower() for word in _SNOW_WORDS)
    snow_limit = 2 if total_days >= 5 else 1
    snow_days = {2}
    if total_days >= 6:
        snow_days.add(5)
    snow_used = 0

    for skeleton in skeletons:
        day = int(skeleton.get("day") or len(rendered_days) + 1)
        time_blocks = skeleton.get("time_blocks") or []
        activities: List[Dict[str, Any]] = []
        day_has_snow = False
        full_day_seed_activity = _full_day_anchor_activity_for_skeleton(skeleton)
        if full_day_seed_activity:
            full_day_candidate = _pick_full_day_anchor_candidate(
                groups,
                full_day_seed_activity,
                used_ids,
            )
            if full_day_candidate:
                activities.append(
                    _make_full_day_anchor_activity(
                        day=day,
                        time_blocks=time_blocks,
                        candidates=candidates,
                        candidate=full_day_candidate,
                        seed_activity=full_day_seed_activity,
                    )
                )
                blocks = _attach_activities_to_blocks(time_blocks, activities)
                rendered_days.append(
                    {
                        "day": day,
                        "theme": str(skeleton.get("seed_theme") or full_day_candidate.get("title") or f"Day {day}"),
                        "activities": _legacy_activity_lines(activities),
                        "timetable": {
                            "day": day,
                            "date": skeleton.get("date"),
                            "time_blocks": blocks,
                            "activities": activities,
                        },
                    }
                )
                continue
        for template in _programmatic_day_template(day, total_days):
            idx = len(activities) + 1
            if template.get("type") in ("transfer", "transport", "rest"):
                activities.append(
                    _make_structured_activity(
                        day=day,
                        index=idx,
                        start=template["start"],
                        end=template["end"],
                        activity_type=template["type"],
                        time_blocks=time_blocks,
                        candidates=candidates,
                        title=template.get("label"),
                        reason="系統補上的交通／緩衝時段",
                    )
                )
                continue
            preferred_families: List[str] = []
            avoid_families: set = set()
            is_first_main_slot = str(template.get("start")) in ("10:00", "15:00")
            if wants_snow and day in snow_days and not day_has_snow and snow_used < snow_limit and is_first_main_slot:
                preferred_families = ["snow"]
            else:
                avoid_families.add("snow")

            candidate = _pick_candidate(
                groups,
                template.get("types") or ["attraction"],
                used_ids,
                preferred_families=preferred_families,
                avoid_families=avoid_families,
                preferred_keywords=(
                    _seed_anchor_keywords_for_template(skeleton, template)
                    + list(template.get("keywords") or [])
                ),
            )
            if not candidate:
                continue
            if _is_snow_candidate(candidate):
                day_has_snow = True
                snow_used += 1
            activities.append(
                _make_structured_activity(
                    day=day,
                    index=idx,
                    start=template["start"],
                    end=template["end"],
                    activity_type=str(candidate.get("type") or "attraction"),
                    time_blocks=time_blocks,
                    candidates=candidates,
                    candidate=candidate,
                    reason="根據候選資料安排此時段",
                )
            )

        blocks = _attach_activities_to_blocks(time_blocks, activities)
        first_real = next((a for a in activities if a.get("candidate_id")), None)
        rendered_days.append(
            {
                "day": day,
                "theme": str(skeleton.get("seed_theme") or (first_real.get("title") if first_real else f"Day {day}")),
                "activities": _legacy_activity_lines(activities),
                "timetable": {
                    "day": day,
                    "date": skeleton.get("date"),
                    "time_blocks": blocks,
                    "activities": activities,
                },
            }
        )

    if not rendered_days or any(not day.get("timetable", {}).get("activities") for day in rendered_days):
        return None
    _refresh_alternatives_for_rendered_days(rendered_days, candidates)
    alignment = _stateful_seed_alignment_review(current_state, rendered_days)
    current_state.constraints["stateful_seed_alignment"] = alignment
    quality_issues = find_blocking_slot_quality_issues(rendered_days, alignment)
    _append_slot_quality_warning(
        current_state,
        "programmatic_slot_plan_needs_review",
        quality_issues,
    )
    critical_missing = _critical_missing_anchor_issues(quality_issues)
    if critical_missing:
        current_state.final_itinerary["error"] = (
            "關鍵行程需求未能落地到候選池："
            + "、".join(str(issue.get("title") or "未命名 anchor") for issue in critical_missing)
        )
        return None
    if any(issue.get("type") == "meal_spacing" for issue in quality_issues):
        return None
    best = current_state.final_itinerary or {}
    creative_plan = {
        "title": "依候選池與時間表產生的旅遊行程",
        "summary": "系統先萃取真實景點／餐廳候選，再填入可用時段；可在前端改選 alternatives。",
        "chosen_option": {
            "date_range": best.get("date_range"),
            "total_cost": best.get("total_cost"),
            "flight": best.get("flight"),
            "hotel": best.get("hotel"),
        },
        "itinerary": rendered_days,
        "tips": note,
        "slot_filling_warnings": _slot_filling_warnings(current_state),
        "stateful_seed_alignment": alignment,
        "schema_version": "slot_filling_v1_programmatic",
    }
    annotated, _transfer_issues = _annotate_plan_and_collect_transfer_issues(
        creative_plan,
        current_state,
    )
    return annotated


def _render_creative_plan_from_slots(
    current_state: PlanningState,
    llm_plan: Dict[str, Any],
    skeletons: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    candidate_by_id = {str(item.get("candidate_id")): item for item in candidates}
    days_by_num = {
        int(item.get("day")): item
        for item in llm_plan.get("itinerary", [])
        if isinstance(item, dict) and item.get("day")
    }

    rendered_days: List[Dict[str, Any]] = []
    for skeleton in skeletons:
        day = int(skeleton.get("day") or len(rendered_days) + 1)
        raw_day = days_by_num.get(day, {})
        raw_activities = raw_day.get("activities") or []
        if not isinstance(raw_activities, list):
            raw_activities = []

        activities: List[Dict[str, Any]] = []
        for index, raw in enumerate(raw_activities, start=1):
            item = _normalise_activity(
                raw=raw,
                day=day,
                index=index,
                candidate_by_id=candidate_by_id,
                candidates=candidates,
                time_blocks=skeleton.get("time_blocks") or [],
            )
            if item:
                activities.append(item)

        blocks = _attach_activities_to_blocks(skeleton.get("time_blocks") or [], activities)
        rendered_days.append(
            {
                "day": day,
                "theme": str(raw_day.get("theme") or skeleton.get("seed_theme") or f"Day {day}"),
                "activities": _legacy_activity_lines(activities),
                "timetable": {
                    "day": day,
                    "date": skeleton.get("date"),
                    "time_blocks": blocks,
                    "activities": activities,
                },
            }
        )

    if not rendered_days or any(not day.get("timetable", {}).get("activities") for day in rendered_days):
        return None
    _refresh_alternatives_for_rendered_days(rendered_days, candidates)

    sparse_issues = _sparse_day_issues(
        rendered_days,
        pace=str((current_state.constraints or {}).get("pace") or "normal"),
        current_state=current_state,
    )
    if sparse_issues:
        current_state.constraints.setdefault("slot_filling_warnings", []).append(
            {"reason": "sparse_slot_plan", "issues": sparse_issues}
        )
        return None

    alignment = _stateful_seed_alignment_review(current_state, rendered_days)
    current_state.constraints["stateful_seed_alignment"] = alignment
    quality_issues = find_blocking_slot_quality_issues(rendered_days, alignment)
    if quality_issues:
        _append_slot_quality_warning(
            current_state,
            "llm_slot_plan_rejected_by_quality_gate",
            quality_issues,
        )
        return None

    best = current_state.final_itinerary or {}
    creative_plan = {
        "title": str(llm_plan.get("title") or "依時間表填入的旅遊行程"),
        "summary": str(llm_plan.get("summary") or "系統先建立可用時間格，再由 LLM 依候選池填入行程。"),
        "chosen_option": {
            "date_range": best.get("date_range"),
            "total_cost": best.get("total_cost"),
            "flight": best.get("flight"),
            "hotel": best.get("hotel"),
        },
        "itinerary": rendered_days,
        "tips": str(llm_plan.get("tips") or "這份行程由 slot filling 產生，可再交由 validator 與 repair 模組檢查。"),
        "slot_filling_warnings": _slot_filling_warnings(
            current_state,
            llm_plan.get("warnings") if isinstance(llm_plan.get("warnings"), list) else [],
        ),
        "stateful_seed_alignment": alignment,
        "schema_version": "slot_filling_v1",
    }
    annotated, transfer_issues = _annotate_plan_and_collect_transfer_issues(
        creative_plan,
        current_state,
    )
    if transfer_issues:
        return None
    return annotated


def fill_timetable_slots_for_state(agent: Any, current_state: PlanningState) -> PlanningState:
    if "error" in (current_state.final_itinerary or {}):
        return current_state

    stateful_seed = stateful_seed_for_state(current_state)
    skeletons = current_state.constraints.get("timetable_skeleton")
    if not isinstance(skeletons, list) or not skeletons:
        current_state = build_timetable_skeleton_for_state(agent, current_state)
        skeletons = current_state.constraints.get("timetable_skeleton", [])

    candidate_limit = _candidate_pool_limit(len(skeletons))
    candidates = _build_candidate_pool(current_state, limit=candidate_limit)
    current_state.constraints["candidate_pool"] = candidates
    if not candidates:
        current_state.constraints.setdefault("slot_filling_warnings", []).append(
            "candidate_pool is empty; fallback to legacy optimizer"
        )
        _append_seed_fallback_warning(
            current_state,
            "candidate_pool 為空，無法把 stateful seed grounding 到真實候選；將 fallback 到 legacy optimizer。",
        )
        return current_state

    payload = {
        "user_query": current_state.user_query,
        "best_option": current_state.final_itinerary,
        "stateful_seed": stateful_seed or None,
        "trip_options": {
            "transport_pref": current_state.constraints.get("transport_pref", "public"),
            "pace": current_state.constraints.get("pace", "normal"),
            "dietary_notes": current_state.constraints.get("dietary_notes") or "",
            "travel_with_kids": bool(current_state.constraints.get("travel_with_kids")),
            "travel_with_seniors": bool(current_state.constraints.get("travel_with_seniors")),
        },
        "density_policy": {
            "relaxed": "完整日每日至少 3 個實質活動；抵達/返程日至少 2 個。",
            "normal": "完整日每日至少 4 個實質活動；抵達/返程日至少 2 個。",
            "packed": "完整日每日至少 5 個實質活動；抵達/返程日至少 3 個。",
            "real_activity_types": sorted(_NON_PLACEHOLDER_TYPES),
            "max_single_activity_minutes": 180,
        },
        "stateful_seed_policy": {
            "enabled": bool(stateful_seed),
            "anchor": "stateful_seed 中 placeholder=false 且 type=attraction/meal/shopping 的活動是 anchor，應盡量保留在原 day 與相近 slot_hint。",
            "placeholder": "placeholder=true 的活動不是最終地點，必須用 candidate_pool 的真實候選替換。",
            "missing_anchor": "若 candidate_pool 找不到 anchor 對應候選，請在 warnings 說明，不可憑空創造真實地點。",
        },
        "time_tables": [
            {
                "day": item.get("day"),
                "seed_theme": item.get("seed_theme"),
                "seed_activities": item.get("seed_activities") or [],
                "seed_policy": item.get("seed_policy") or {},
                "time_blocks": [
                    {
                        "slot_id": block.get("slot_id"),
                        "start": block.get("start"),
                        "end": block.get("end"),
                        "usable": block.get("usable"),
                        "block_reason": block.get("block_reason"),
                    }
                    for block in item.get("time_blocks", [])
                ],
            }
            for item in skeletons
        ],
        "candidate_pool": candidates,
    }

    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                """你是 travel timetable slot filling agent。你不是寫散文行程，而是把候選景點/餐廳填入時間表。

若 input_json.stateful_seed_policy.enabled=true，你不是從零排行程。請把 input_json.stateful_seed 和每個 time_tables[i].seed_activities 當作「高階行程骨架」：
- seed_activities 中 lock_level=anchor 的活動是 anchor，應保留在原本 day，並盡量安排在 slot_hint 對應的時段。
- anchor 只能用 candidate_pool 中語意對應的 candidate_id 來落地；不可自己發明地點。若找不到對應候選，請在 warnings 寫明 missing_anchor，且不要偷偷改成無關景點。
- seed_activities 中 lock_level=placeholder 的活動是待填格，例如「當地餐廳午餐」「小眾景點探索」；請用同 category / slot_hint 的真實 candidate_pool 候選替換。
- 交通、休息、緩衝可以補，但不能取代 anchor，也不能讓 placeholder 留成空泛文字。
- 每一天的 theme 和活動順序應跟 seed_day 大致一致，除非營業時間或抵達/返程時段明顯不允許。

硬性規則：
1. 只能把 attraction/meal/shopping 類活動安排在 usable=true 的連續 slot。
2. attraction/meal/shopping 必須從 candidate_pool 選 candidate_id，不可憑空創造景點、餐廳或商圈。
3. 可以保留空白 slot，但除非使用者有要求否則不可讓行程過空。請盡可能安排合理的行程密度
4. 單一 attraction/meal/shopping 通常不可超過 180 分鐘。若 seed 標示 full_day_anchor=true，或候選明顯是大型園區/樂園/滑雪場/博物館/購物區，可安排較長，但請拆成「主活動/午餐/周邊或休息」等多個 activities，不要只用一條 10:00-16:00 帶過。
5. 活動可以跨多個連續 slot，例如 10:00-12:00 佔用 day1-1000 和 day1-1100。
6. 若需要交通或休息，可建立 type=transfer/rest，candidate_id 可為 null，但仍須使用 usable=true 的 slot。
7. 餐廳請排在合理餐期；若 opening_hours 未知，在 reason 中說明需要再確認。
8. 禁止以「自由活動」「休息」作為某一天唯一或主要內容；它們只能當輔助空檔。
9. 每個 attraction/meal/shopping 的 reason 必須說明：對應使用者哪個需求、為什麼放在這個時段、若候選資料有 rating/address/opening_hours 則簡短引用。
10. 若使用者只是說「最好能滑雪」或「想滑雪」，不可每天都排滑雪，也不可一天換多個雪場；5 天以上旅程通常安排 1-2 天滑雪，其餘穿插美食、自然、文化、市區或購物。只有使用者明確要求「每天滑雪」或「滑雪巡迴」才可連續多天滑雪。
11. 若使用 stateful_seed，warnings 請列出 seed alignment 問題，例如 missing_anchor、moved_anchor、placeholder_unfilled；沒有則回傳空陣列。
12. 若 seed 已明確安排具體景點或餐廳，必須優先保留並對應候選池；只有「當地美食」「周邊景點」這類 placeholder 才能替換成其他候選。
13. 對於安排的行程你要合理的判斷他應該需要多少時間，例如用餐約1小時到1.5小時，景點依據類型不同可能約1到2小時（例如：神廟觀賞）到3~4小時(例如：海生館/球賽）再到5~8小時（例如：遊樂園/展覽村），購物約1到2小時，交通時間依距離而定。若候選資料有提供 opening_hours，請盡量安排在營業時間內。
輸出必須是純 JSON，不含 Markdown。格式：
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
          "title": "候選池中的名稱",
          "type": "attraction",
          "start": "10:00",
          "end": "12:00",
          "occupied_slot_ids": ["day1-1000", "day1-1100"],
          "reason": "為什麼排在這裡"
        }}
      ]
    }}
  ],
  "tips": "...",
  "warnings": []
}}"""
            ),
            ("human", "{input_json}"),
        ]
    )

    try:
        text_llm = getattr(agent, "text_llm", agent.llm)
        raw = (prompt | text_llm | StrOutputParser()).invoke(
            {"input_json": json.dumps(payload, ensure_ascii=False)}
        )
        parsed = _extract_json_object(raw)
        if not parsed:
            current_state.constraints.setdefault("slot_filling_warnings", []).append(
                "LLM did not return valid slot filling JSON"
            )
            _append_seed_fallback_warning(
                current_state,
                "LLM 未回傳有效 JSON，改用 programmatic fallback；stateful seed alignment 需再檢查。",
            )
            fallback_plan = _build_programmatic_creative_plan(
                current_state=current_state,
                skeletons=skeletons,
                candidates=candidates,
                note="LLM 未回傳有效 slot JSON，已由候選池自動補成明確時間表。",
            )
            if fallback_plan:
                current_state.final_itinerary["creative_plan"] = fallback_plan
                current_state.constraints["slot_filling_meta"] = {
                    **current_state.constraints.get("slot_filling_meta", {}),
                    "status": "programmatic_filled",
                    "candidate_count": len(candidates),
                    "candidate_pool_limit": candidate_limit,
                }
            return current_state

        creative_plan = _render_creative_plan_from_slots(
            current_state=current_state,
            llm_plan=parsed,
            skeletons=skeletons,
            candidates=candidates,
        )
        if creative_plan:
            current_state.final_itinerary["creative_plan"] = creative_plan
            current_state.constraints["slot_filling_meta"] = {
                **current_state.constraints.get("slot_filling_meta", {}),
                "status": "filled",
                "candidate_count": len(candidates),
                "candidate_pool_limit": candidate_limit,
            }
        else:
            current_state.constraints.setdefault("slot_filling_warnings", []).append(
                "slot filling JSON contained no usable activities"
            )
            _append_seed_fallback_warning(
                current_state,
                "LLM 回傳內容無可用活動，改用 programmatic fallback；stateful seed alignment 需再檢查。",
            )
            fallback_plan = _build_programmatic_creative_plan(
                current_state=current_state,
                skeletons=skeletons,
                candidates=candidates,
                note="LLM slot filling 結果過少，已由候選池自動補成明確時間表。",
            )
            if fallback_plan:
                current_state.final_itinerary["creative_plan"] = fallback_plan
                current_state.constraints["slot_filling_meta"] = {
                    **current_state.constraints.get("slot_filling_meta", {}),
                    "status": "programmatic_filled",
                    "candidate_count": len(candidates),
                    "candidate_pool_limit": candidate_limit,
                }
    except Exception as exc:
        current_state.constraints.setdefault("slot_filling_warnings", []).append(str(exc))
        _append_seed_fallback_warning(
            current_state,
            "slot filling 發生例外，改用 programmatic fallback；stateful seed alignment 需再檢查。",
        )
        fallback_plan = _build_programmatic_creative_plan(
            current_state=current_state,
            skeletons=skeletons,
            candidates=candidates,
            note="slot filling 發生例外，已由候選池自動補成明確時間表。",
        )
        if fallback_plan:
            current_state.final_itinerary["creative_plan"] = fallback_plan
            current_state.constraints["slot_filling_meta"] = {
                **current_state.constraints.get("slot_filling_meta", {}),
                "status": "programmatic_filled",
                "candidate_count": len(candidates),
                "candidate_pool_limit": candidate_limit,
            }

    return current_state
