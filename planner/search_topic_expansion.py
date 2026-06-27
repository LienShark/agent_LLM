import json
import re
from typing import Any, Dict, List, Optional

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from planner.utils import extract_destination_from_query


MAX_QUERIES_PER_TOPIC = 3
MAX_LLM_TOPICS = 8
MAX_PROGRAMMATIC_TOPICS = 7

_VALID_CATEGORIES = {
    "attraction",
    "meal",
    "shopping",
    "nightlife",
    "family",
    "culture",
    "nature",
    "transport",
    "backup",
}
_VALID_SLOT_HINTS = {
    "breakfast",
    "morning",
    "lunch",
    "afternoon",
    "dinner",
    "evening",
    "night",
    "any",
}

_MEAL_HINTS = ("美食", "早餐", "午餐", "晚餐", "餐", "食", "咖啡", "甜點", "夜市", "料理", "小吃")
_SHOPPING_HINTS = ("購物", "商圈", "百貨", "商店街", "outlet", "Outlet", "伴手禮")
_NIGHT_HINTS = ("夜景", "夜市", "晚上", "酒吧", "夜生活", "show", "秀")
_FAMILY_HINTS = ("小孩", "孩子", "親子", "一家四口", "動物園", "樂園")
_SENIOR_HINTS = ("媽媽", "長輩", "老人", "老人家", "爸媽", "父母", "不要太緊湊")
_NATURE_HINTS = ("自然", "海邊", "山", "公園", "溫泉", "湖", "花")
_CULTURE_HINTS = ("文化", "古蹟", "寺", "神社", "博物館", "歷史", "古都")
_SNOW_HINTS = ("滑雪", "滑學", "雪場", "雪上", "雪")
_GAME_HINTS = ("電玩", "遊戲", "game", "Game", "任天堂", "Nintendo", "動漫", "模型", "玩具")
_POKEMON_HINTS = ("寶可夢", "Pokemon", "Pokémon", "pokemon", "pokémon", "皮卡丘")
_EXPLICIT_FOOD_TERMS = (
    "拉麵",
    "壽喜燒",
    "日式燒肉",
    "燒肉",
    "甜點",
    "牛舌",
    "咖啡",
    "壽司",
    "鰻魚飯",
    "味噌豬排",
    "海鮮",
    "居酒屋",
)


def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _shorten(value: Any, limit: int = 160) -> str:
    text = str(value or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def _clean_query(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"^[\"'`]+|[\"'`]+$", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:80]


def _normalise_category(value: Any) -> str:
    category = str(value or "attraction").strip().lower()
    return category if category in _VALID_CATEGORIES else "attraction"


def _normalise_slot_hint(value: Any) -> str:
    slot_hint = str(value or "any").strip().lower()
    return slot_hint if slot_hint in _VALID_SLOT_HINTS else "any"


def _has_any(text: str, keywords: tuple[str, ...]) -> bool:
    return any(keyword in text for keyword in keywords)


def _matched_terms(text: str, keywords: tuple[str, ...], limit: int = 6) -> List[str]:
    found: List[str] = []
    for keyword in keywords:
        if keyword in text and keyword not in found:
            found.append(keyword)
        if len(found) >= limit:
            break
    return found


def _infer_days_for_topics(user_query: str, constraints: Optional[Dict[str, Any]] = None) -> int:
    constraints = constraints or {}
    for key in ("duration_days", "trip_days", "total_days", "num_days", "days"):
        value = constraints.get(key)
        if isinstance(value, int) and value > 0:
            return value
    match = re.search(r"(\d+)\s*天", user_query or "")
    if match:
        return int(match.group(1))
    if re.search(r"(?:~|～|至|到)", user_query or ""):
        return 5
    return 0


def _make_topic(
    *,
    source: str,
    index: int,
    queries: List[str],
    category: str,
    slot_hint: str = "any",
    user_intent: str = "",
    priority: int = 3,
) -> Dict[str, Any]:
    cleaned_queries: List[str] = []
    for query in queries:
        cleaned = _clean_query(query)
        if cleaned and cleaned not in cleaned_queries:
            cleaned_queries.append(cleaned)
    return {
        "topic_id": f"{source}_{index:03d}",
        "source": source,
        "queries": cleaned_queries[:MAX_QUERIES_PER_TOPIC],
        "category": _normalise_category(category),
        "slot_hint": _normalise_slot_hint(slot_hint),
        "user_intent": _shorten(user_intent),
        "priority": max(1, min(int(priority or 3), 5)),
    }


def _normalise_llm_topic(raw: Dict[str, Any], index: int) -> Optional[Dict[str, Any]]:
    queries = raw.get("queries")
    if not isinstance(queries, list):
        single_query = raw.get("query")
        queries = [single_query] if single_query else []
    topic = _make_topic(
        source="llm",
        index=index,
        queries=[str(item) for item in queries if str(item or "").strip()],
        category=str(raw.get("category") or "attraction"),
        slot_hint=str(raw.get("slot_hint") or "any"),
        user_intent=str(raw.get("user_intent") or raw.get("intent") or ""),
        priority=int(raw.get("priority") or 4),
    )
    return topic if topic["queries"] else None


def build_programmatic_search_topics(
    user_query: str,
    constraints: Optional[Dict[str, Any]] = None,
    max_topics: int = MAX_PROGRAMMATIC_TOPICS,
) -> List[Dict[str, Any]]:
    """
    Small deterministic safety net. This is intentionally generic, not city-specific:
    LLM topics should drive most searches, while these topics prevent an empty or
    overly narrow candidate pool.
    """
    constraints = constraints or {}
    text = f"{user_query} {json.dumps(constraints, ensure_ascii=False)}"
    destination = str(constraints.get("destination") or extract_destination_from_query(user_query) or "").strip()
    prefix = destination if destination else str(user_query or "").strip()[:20]
    inferred_days = _infer_days_for_topics(user_query, constraints)

    topics: List[Dict[str, Any]] = []

    def add(queries: List[str], category: str, slot_hint: str, intent: str, priority: int = 2) -> None:
        topic = _make_topic(
            source="programmatic",
            index=len(topics) + 1,
            queries=queries,
            category=category,
            slot_hint=slot_hint,
            user_intent=intent,
            priority=priority,
        )
        if topic["queries"]:
            topics.append(topic)

    if _has_any(text, _MEAL_HINTS):
        food_terms = _matched_terms(user_query, _EXPLICIT_FOOD_TERMS, limit=6)
        for term in food_terms[:4]:
            add(
                [f"{prefix} {term} 推薦", f"{prefix} {term} 名店", f"{prefix} {term} 餐廳"],
                "meal",
                "lunch" if term not in ("甜點", "咖啡") else "afternoon",
                f"使用者明確提到想吃「{term}」，這批候選用來找具體店家。",
                priority=4,
            )
        add(
            [f"{prefix} 美食 餐廳 推薦", f"{prefix} 在地料理 餐廳"],
            "meal",
            "lunch",
            "你提到餐飲或美食需求，這批候選用來挑選午餐或晚餐。",
        )
    if _has_any(text, _SHOPPING_HINTS):
        add(
            [f"{prefix} 購物 商圈", f"{prefix} 伴手禮 商店街"],
            "shopping",
            "afternoon",
            "你提到購物或伴手禮需求，這批候選用來安排逛街與採買。",
        )
    if _has_any(text, _GAME_HINTS):
        add(
            [f"{prefix} 電玩 商店", f"{prefix} 遊戲 商店", f"{prefix} 動漫 玩具 商店"],
            "shopping",
            "afternoon",
            "使用者提到喜歡電玩，這批候選用來找可以逛的遊戲、動漫或玩具店。",
            priority=5,
        )
    if _has_any(text, _POKEMON_HINTS):
        add(
            [
                f"{prefix} Pokemon Center",
                f"{prefix} Pokémon Center",
                f"{prefix} ポケモンセンター",
            ],
            "shopping",
            "afternoon",
            "使用者提到喜歡寶可夢，這批候選用來找寶可夢相關朝聖點或商店。",
            priority=5,
        )
    if _has_any(text, _NIGHT_HINTS):
        add(
            [f"{prefix} 夜景", f"{prefix} 夜市 晚上活動"],
            "nightlife",
            "evening",
            "你提到夜間活動，這批候選用來安排晚上時段。",
        )
    if _has_any(text, _FAMILY_HINTS):
        add(
            [f"{prefix} 親子 景點", f"{prefix} 小孩 友善 景點"],
            "family",
            "afternoon",
            "你提到親子或小孩同行，這批候選用來挑選較友善的活動。",
        )
    if _has_any(text, _SENIOR_HINTS):
        add(
            [f"{prefix} 長輩友善 景點", f"{prefix} 輕鬆 景點"],
            "backup",
            "morning",
            "你提到長輩同行或行程不要太緊湊，這批候選用來保留輕鬆選項。",
        )
    if _has_any(text, _NATURE_HINTS):
        add(
            [f"{prefix} 自然 景點", f"{prefix} 公園 散步"],
            "nature",
            "morning",
            "你提到自然或戶外偏好，這批候選用來安排景觀與散步時段。",
        )
    if _has_any(text, _SNOW_HINTS):
        add(
            [f"{prefix} 滑雪場", f"{prefix} 雪上活動", f"{prefix} 滑雪 交通"],
            "attraction",
            "morning",
            "你提到想滑雪，這批候選用來挑選滑雪日的場地。",
            priority=4,
        )
    if _has_any(text, _CULTURE_HINTS):
        add(
            [f"{prefix} 文化 景點", f"{prefix} 歷史 古蹟"],
            "culture",
            "morning",
            "你提到文化、歷史或古蹟，這批候選用來安排室內或文化時段。",
        )

    if destination and inferred_days >= 3:
        if not _has_any(text, _MEAL_HINTS):
            add(
                [f"{prefix} 在地美食 餐廳", f"{prefix} 午餐 推薦"],
                "meal",
                "lunch",
                "多天旅程需要穩定的餐食候選，這批用來補足午餐或晚餐。",
            )
        if not _has_any(text, _NATURE_HINTS):
            add(
                [f"{prefix} 自然 景點", f"{prefix} 溫泉 景點"],
                "nature",
                "afternoon",
                "多天旅程不適合只排單一活動，這批用來補足自然景觀或放鬆時段。",
            )
        add(
            [f"{prefix} 市區 景點", f"{prefix} 文化 景點"],
            "culture",
            "morning",
            "多天旅程需要穿插市區與文化景點，這批用來讓行程更平衡。",
        )
        add(
            [f"{prefix} 伴手禮 購物", f"{prefix} 商店街"],
            "shopping",
            "afternoon",
            "多天旅程需要保留購物與伴手禮時間，這批用來安排較輕鬆的時段。",
        )

    add(
        [f"{prefix} 景點 推薦", f"{prefix} 必去 景點"],
        "attraction",
        "any",
        "這批候選用來保留一般必訪景點，避免行程過度集中在單一主題。",
        priority=1,
    )

    return topics[:max_topics]


def expand_search_topics_with_llm(
    llm: Any,
    user_query: str,
    constraints: Optional[Dict[str, Any]] = None,
    max_topics: int = MAX_LLM_TOPICS,
) -> List[Dict[str, Any]]:
    """
    Ask an LLM to create destination-aware search topics. This function only creates
    search intent; it does not claim the places are real. Google Maps/search tools
    should still ground the actual POI data afterwards.
    """
    constraints = constraints or {}
    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                """你是旅遊搜尋主題擴展器。你的任務不是直接排行程，也不是憑空推薦店家；
你只負責根據使用者需求產生可拿去 Google Maps 搜尋的具體 query。

規則：
1. 產生 3 到 8 個 search topics。
2. 每個 topic 有 1 到 3 個 queries，不要只給單一詞，例如「美食」太空泛。
3. queries 要能反映目的地特色、使用者明確需求與隱性條件。
4. 不要把城市特色寫死成固定模板；要根據本次 user_query 推理。
5. category 只能是 attraction、meal、shopping、nightlife、family、culture、nature、transport、backup。
6. slot_hint 只能是 breakfast、morning、lunch、afternoon、dinner、evening、night、any。
7. user_intent 要說明這個 topic 對應使用者哪個需求。
8. 輸出純 JSON，不要 Markdown。

格式：
{{
  "topics": [
    {{
      "queries": ["東京 秋葉原 動漫商店", "池袋 動漫主題咖啡廳"],
      "category": "attraction",
      "slot_hint": "afternoon",
      "user_intent": "使用者提到對動漫有興趣",
      "priority": 5
    }}
  ]
}}""",
            ),
            (
                "human",
                "user_query: {user_query}\nconstraints_json: {constraints_json}",
            ),
        ]
    )
    raw = (prompt | llm | StrOutputParser()).invoke(
        {
            "user_query": user_query,
            "constraints_json": json.dumps(constraints, ensure_ascii=False),
        }
    )
    parsed = _extract_json_object(raw)
    if not parsed or not isinstance(parsed.get("topics"), list):
        return []

    topics: List[Dict[str, Any]] = []
    for raw_topic in parsed["topics"][:max_topics]:
        if not isinstance(raw_topic, dict):
            continue
        topic = _normalise_llm_topic(raw_topic, len(topics) + 1)
        if topic:
            topics.append(topic)
    return topics


def merge_search_topics(
    llm_topics: List[Dict[str, Any]],
    programmatic_topics: List[Dict[str, Any]],
    max_topics: int = 10,
) -> List[Dict[str, Any]]:
    seen_queries = set()
    merged: List[Dict[str, Any]] = []
    for topic in sorted(llm_topics + programmatic_topics, key=lambda item: -int(item.get("priority") or 1)):
        queries = []
        for query in topic.get("queries") or []:
            key = _clean_query(query).lower()
            if not key or key in seen_queries:
                continue
            seen_queries.add(key)
            queries.append(query)
        if not queries:
            continue
        copied = dict(topic)
        copied["queries"] = queries[:MAX_QUERIES_PER_TOPIC]
        copied["topic_id"] = f"topic_{len(merged) + 1:03d}"
        merged.append(copied)
        if len(merged) >= max_topics:
            break
    return merged


def build_search_topics(
    llm: Optional[Any],
    user_query: str,
    constraints: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Public entry point for the future pipeline:
    80-90% LLM semantic expansion + 10-20% programmatic safety topics.
    """
    llm_topics: List[Dict[str, Any]] = []
    if llm is not None:
        try:
            llm_topics = expand_search_topics_with_llm(llm, user_query, constraints)
        except Exception as exc:
            llm_topics = []
            llm_error = str(exc)
        else:
            llm_error = ""
    else:
        llm_error = "llm is None"

    programmatic_topics = build_programmatic_search_topics(user_query, constraints)
    merged = merge_search_topics(llm_topics, programmatic_topics)
    return {
        "topics": merged,
        "meta": {
            "llm_topic_count": len(llm_topics),
            "programmatic_topic_count": len(programmatic_topics),
            "merged_topic_count": len(merged),
            "llm_error": llm_error,
            "schema_version": "search_topic_expansion_v1",
        },
    }
