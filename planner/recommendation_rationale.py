import json
import os
import re
from typing import Any, Dict, List, Optional

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from planner.slot_filling import _candidate_family, looks_like_template_description
from state.model import PlanningState
from tools.search_attractions import fetch_place_thumbnail


def _extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _review_text(activity: Dict[str, Any]) -> str:
    rating = activity.get("rating")
    reviews = activity.get("reviews")
    if rating and reviews:
        return f"Google 評分約 {rating}（{reviews} 則評論）"
    if rating:
        return f"Google 評分約 {rating}"
    if reviews:
        return f"累積 {reviews} 則評論"
    return "目前評論資料不足，出發前可再查最新評價"


def _route_text(activity: Dict[str, Any]) -> str:
    leg = activity.get("next_route_leg")
    if not isinstance(leg, dict):
        return ""
    if not leg.get("ok"):
        return str(leg.get("warning") or "下一段交通時間暫無法精準估算，建議出發前用地圖看一眼。")
    return (
        f"玩完這裡往「{leg.get('to')}」約 {leg.get('distance_km')} km，"
        f"路上大概 {leg.get('duration_min')} 分鐘，動線算順。"
    )


def _top_alternative_titles(activity: Dict[str, Any], limit: int = 3) -> List[str]:
    rows = activity.get("alternatives") if isinstance(activity.get("alternatives"), list) else []
    titles = []
    for alt in rows:
        if not isinstance(alt, dict) or alt.get("selected"):
            continue
        title = str(alt.get("title") or "").strip()
        if title:
            titles.append(title)
        if len(titles) >= limit:
            break
    return titles


def _query_hint(user_query: str) -> str:
    q = user_query or ""
    if any(k in q for k in ("滑雪", "滑學", "雪場", "雪上", "雪")):
        return "你想把滑雪或雪上活動排進行程"
    if any(k in q for k in ("美食", "吃", "餐", "拉麵", "海鮮", "甜點")):
        return "你想好好吃、把美食排進行程"
    if any(k in q for k in ("購物", "伴手禮", "商圈")):
        return "你想留時間逛街、買伴手禮"
    if any(k in q for k in ("親子", "小孩", "孩子")):
        return "你想安排適合親子的節奏"
    if any(k in q for k in ("長輩", "爸媽", "媽媽", "不要太趕")):
        return "你想讓長輩也走得舒服、不要太趕"
    return "你的整體旅遊偏好"


def _activity_image_url(activity: Dict[str, Any]) -> str:
    for key in ("thumbnail", "image_url"):
        value = str(activity.get(key) or "").strip()
        if value.startswith("http"):
            return value
    rationale = activity.get("rationale")
    if isinstance(rationale, dict):
        value = str(rationale.get("image_url") or "").strip()
        if value.startswith("http"):
            return value
    return ""


def _enrich_activity_images(activities: List[Dict[str, Any]], *, max_fetch: int = 5) -> None:
    if str(os.getenv("ENABLE_RATIONALE_IMAGES", "1")).strip().lower() in ("0", "false", "no", "off"):
        return
    fetched = 0
    for item in activities:
        if _activity_image_url(item):
            continue
        place_id = str(item.get("place_id") or "").strip()
        if not place_id:
            continue
        thumb = fetch_place_thumbnail(place_id)
        if thumb:
            item["thumbnail"] = thumb
            fetched += 1
        if fetched >= max_fetch:
            break


def _place_family(activity: Dict[str, Any]) -> str:
    return _candidate_family(
        {
            "title": activity.get("title"),
            "type": activity.get("type"),
            "snippet": activity.get("snippet") or activity.get("description"),
            "interest": activity.get("interest"),
            "source_query": activity.get("source_query"),
            "user_intent": activity.get("user_intent"),
        }
    )


def _intro_for_place(title: str, atype: str, family: str) -> str:
    if atype in ("transfer", "transport"):
        return "這段是往下一站的移動緩衝，讓行程不會看起來滿到爆、實際卻趕不上。"
    if atype == "rest":
        return "刻意留一點空檔，讓你喘口氣、上廁所或臨時改主意都還有餘裕。"
    if family == "snow":
        return f"{title} 是雪場本體，適合真的上雪道，不是只在門口拍張照就走。"
    if family == "meal" or atype == "meal":
        return f"到 {title} 吃這一餐，把體力補回來，也讓前後景點更好銜接。"
    if "農場" in title:
        return (
            f"{title} 以花田與農場風景出名，適合散步拍照；"
            "可能有甜點或乳製品小舖，但通常不適合當海鮮正餐的替代。"
        )
    if "巧克力" in title or "白色戀人" in title:
        return f"{title} 結合甜點工廠與欧式園區，適合喜歡拍照、買伴手禮的人。"
    if family == "shopping" or atype == "shopping":
        return f"{title} 適合邊逛邊買，把伴手禮或逛街願望一次滿足。"
    if family == "culture":
        return f"{title} 偏重文化與市區探索，節奏可以走慢一點、不用趕場。"
    if family == "nature":
        return f"{title} 以戶外景觀為主，適合在中段穿插放鬆、喘口氣。"
    return f"{title} 是這段行程的亮點之一，值得停下來好好體驗，而不是走馬看花。"


def _why_for_place(activity: Dict[str, Any], user_query: str, family: str) -> str:
    title = str(activity.get("title") or "這個地點")
    start = activity.get("start")
    end = activity.get("end")
    slot = f"{start}–{end}" if start and end else "這個時段"

    if str(activity.get("type") or "") in ("transfer", "transport", "rest"):
        return "這段主要是移動與休息緩衝，讓前後景點銜接更順、體力也撐得住。"
    if family == "snow":
        return f"你把滑雪排進行程，所以 {title} 放在 {slot}，預留時間真的上雪道。"
    if family == "meal" or str(activity.get("type") or "") == "meal":
        hint = _query_hint(user_query)
        return f"因為{hint}，{title} 排在 {slot}，當成正餐時段比較合理。"
    if "農場" in title:
        return f"{title} 排在 {slot}，是要看花田與農場氛圍，建議當景點而非取代海鮮餐廳。"
    if "巧克力" in title or "白色戀人" in title:
        return f"{title} 放在 {slot}，適合下午邊逛邊買甜點伴手禮，節奏不會太趕。"
    if family == "culture":
        return f"{title} 排在 {slot}，讓行程穿插文化與市區探索，不會整天只有戶外移動。"
    return f"{title} 排在 {slot}，是這天動線上的合理停靠，時間夠你慢慢逛。"


def _highlight_for_place(title: str, family: str, atype: str, start: str) -> str:
    if atype in ("transfer", "transport", "rest"):
        return "喘口氣再出發"
    if family == "snow":
        return "上雪道時間到"
    if family == "meal" or atype == "meal":
        return "開吃補體力"
    if "農場" in title:
        return "花田散步"
    if "巧克力" in title or "白色戀人" in title:
        return "甜點工廠巡禮"
    return f"{start} 開逛" if start else "值得停留"


def _vibe_for_place(title: str, family: str, atype: str) -> List[str]:
    if family == "snow":
        return ["雪場體驗", "戶外運動"]
    if family == "meal" or atype == "meal":
        return ["吃貨必訪", "補充體力"]
    if family == "shopping" or atype == "shopping":
        return ["好逛", "伴手禮"]
    if "農場" in title:
        return ["花田", "農場風光"]
    if "巧克力" in title or "白色戀人" in title:
        return ["甜點", "伴手禮"]
    if family == "culture":
        return ["文化探索", "市區散步"]
    if family == "nature":
        return ["戶外景觀", "放鬆"]
    return ["行程亮點", "值得停留"]


def _fallback_rationale(activity: Dict[str, Any], user_query: str = "") -> Dict[str, Any]:
    title = str(activity.get("title") or "這個地點")
    atype = str(activity.get("type") or "activity")
    family = _place_family(activity)
    review = _review_text(activity)
    route = _route_text(activity)
    alternatives = _top_alternative_titles(activity)
    snippet = str(activity.get("snippet") or activity.get("description") or "").strip()
    image_url = _activity_image_url(activity)

    intro = _intro_for_place(title, atype, family)
    if snippet and len(snippet) > 20 and not looks_like_template_description(snippet, title):
        intro = snippet[:200].rstrip("。") + "。"

    why = _why_for_place(activity, user_query, family)
    highlight = _highlight_for_place(title, family, atype, str(activity.get("start") or ""))
    vibe = _vibe_for_place(title, family, atype)

    return {
        "highlight": highlight,
        "vibe": vibe[:3],
        "image_url": image_url,
        "intro": intro,
        "why_recommended": why,
        "transport_reason": route or "這段目前座標資料不完整，出發前用地圖 App 確認一下最保險。",
        "review_reason": f"參考評價：{review}。",
        "alternatives_summary": (
            (
                f"若這裡不合胃口，同時段也可改去：{'、'.join(alternatives)}。"
                if atype == "meal"
                else f"若不想來這裡，同時段也可改去：{'、'.join(alternatives)}。"
            )
            if alternatives
            else "目前替代選項不多，可在前端調整偏好後重新規劃。"
        ),
        "pros": [review, "時段已排好，照表走即可"],
        "cons": ["出發前再確認營業時間與現場人潮"],
    }


def _compact_activity(day: int, activity: Dict[str, Any]) -> Dict[str, Any]:
    alternatives = []
    for alt in (activity.get("alternatives") or [])[:4]:
        if not isinstance(alt, dict):
            continue
        alternatives.append(
            {
                "title": alt.get("title"),
                "rating": alt.get("rating"),
                "reviews": alt.get("reviews"),
                "address": alt.get("address"),
                "selected": alt.get("selected"),
                "description": alt.get("description"),
                "thumbnail": alt.get("thumbnail"),
            }
        )
    return {
        "activity_id": activity.get("activity_id"),
        "day": day,
        "title": activity.get("title"),
        "type": activity.get("type"),
        "start": activity.get("start"),
        "end": activity.get("end"),
        "rating": activity.get("rating"),
        "reviews": activity.get("reviews"),
        "address": activity.get("address"),
        "snippet": activity.get("description") or activity.get("snippet"),
        "family": _place_family(activity),
        "thumbnail": activity.get("thumbnail"),
        "place_id": activity.get("place_id"),
        "source_query": activity.get("source_query"),
        "user_intent": activity.get("user_intent"),
        "current_reason": activity.get("reason"),
        "route_to_next": activity.get("next_route_leg"),
        "alternatives": alternatives,
    }


def _collect_activities(creative_plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for day_item in creative_plan.get("itinerary") or []:
        if not isinstance(day_item, dict):
            continue
        day = int(day_item.get("day") or 0)
        timetable = day_item.get("timetable") if isinstance(day_item.get("timetable"), dict) else {}
        for activity in timetable.get("activities") or []:
            if isinstance(activity, dict) and activity.get("activity_id"):
                rows.append(_compact_activity(day, activity))
    return rows


def _attach_rationales(creative_plan: Dict[str, Any], rationales: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    copied = dict(creative_plan or {})
    itinerary = []
    for day_item in copied.get("itinerary") or []:
        if not isinstance(day_item, dict):
            continue
        day_copy = dict(day_item)
        timetable = dict(day_copy.get("timetable") or {})
        activities = []
        for activity in timetable.get("activities") or []:
            if not isinstance(activity, dict):
                continue
            activity_copy = dict(activity)
            rationale = rationales.get(str(activity_copy.get("activity_id")))
            if rationale:
                activity_copy["rationale"] = rationale
                if rationale.get("why_recommended"):
                    activity_copy["reason"] = rationale["why_recommended"]
                image_url = str(rationale.get("image_url") or "").strip()
                if image_url.startswith("http"):
                    activity_copy["thumbnail"] = image_url
            activities.append(activity_copy)
        timetable["activities"] = activities
        day_copy["timetable"] = timetable
        itinerary.append(day_copy)
    copied["itinerary"] = itinerary
    copied["rationale_schema_version"] = "recommendation_rationale_v2"
    return copied


def add_recommendation_rationales_for_state(agent: Any, current_state: PlanningState) -> PlanningState:
    creative_plan = (current_state.final_itinerary or {}).get("creative_plan")
    if not isinstance(creative_plan, dict):
        return current_state

    activities = _collect_activities(creative_plan)
    if not activities:
        return current_state

    _enrich_activity_images(activities)

    fallback = {
        str(item["activity_id"]): _fallback_rationale(item, current_state.user_query)
        for item in activities
        if item.get("activity_id")
    }

    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                """你是旅遊內容編輯，擅長把行程寫得像「會讓人想出發」的導覽文案，而不是系統說明書。

請根據 user_query、活動資料（含 snippet、評分、交通、替代方案）為每個 activity_id 產生繁體中文說明。

語氣與風格：
1. 像熟朋友推薦：有畫面感、輕快、可帶一點幽默，但別浮誇到像廣告詞堆砌。
2. intro：1–2 句介紹「在這裡會感受到什麼」，可提招牌體驗、氛圍、適合誰，不要只重複地址。
3. highlight：一行吸睛短句（12 字內），像 IG 限動標題。
4. vibe：2–3 個短標籤（每個 2–6 字），例如「巧克力控」「親子友善」「雪國浪漫」。
5. why_recommended：清楚連到使用者需求，並說明為何放在這個時段（節奏、體力、動線）。
6. transport_reason：引用 route_to_next；沒資料就說出發前用地圖確認。
7. review_reason：引用 rating/reviews；沒有就說資料不足，不要捏造評論內容。
8. alternatives_summary：簡要比較替代方案「適合誰／什麼情境」，不只列名字。
9. image_url：若活動已有 thumbnail，原樣填入；沒有就留空字串，不要編造網址。
10. 每個地點的 intro / why 必須依 title、family、type 寫出差異，不可所有景點都用同一句「慢慢逛」或同一個使用者需求理由。
11. 農場、花田、博物館不是餐廳；meal 類才寫用餐，農場不可寫成海鮮餐廳替代。
12. 禁止出現：程式、slot、candidate、LLM、保底、演算法 等工程用語。
13. 不要改行程、不要新增景點。
14. 每段 1–2 句，總字數克制。

輸出純 JSON：
{{
  "rationales": [
    {{
      "activity_id": "day1-a1",
      "highlight": "...",
      "vibe": ["...", "..."],
      "image_url": "",
      "intro": "...",
      "why_recommended": "...",
      "transport_reason": "...",
      "review_reason": "...",
      "alternatives_summary": "...",
      "pros": ["...", "..."],
      "cons": ["...", "..."]
    }}
  ]
}}""",
            ),
            ("human", "{input_json}"),
        ]
    )

    rationales = fallback
    try:
        text_llm = getattr(agent, "text_llm", agent.llm)
        raw = (prompt | text_llm | StrOutputParser()).invoke(
            {
                "input_json": json.dumps(
                    {
                        "user_query": current_state.user_query,
                        "activities": activities,
                    },
                    ensure_ascii=False,
                )
            }
        )
        parsed = _extract_json_object(raw)
        rows = parsed.get("rationales") if isinstance(parsed, dict) else None
        if isinstance(rows, list):
            llm_rationales = {}
            for row in rows:
                if not isinstance(row, dict) or not row.get("activity_id"):
                    continue
                aid = str(row["activity_id"])
                base = fallback.get(aid, {})
                merged = {**base, **{k: v for k, v in row.items() if k != "activity_id"}}
                if not str(merged.get("image_url") or "").strip():
                    merged["image_url"] = base.get("image_url") or _activity_image_url(
                        next((a for a in activities if str(a.get("activity_id")) == aid), {})
                    )
                llm_rationales[aid] = merged
            if llm_rationales:
                rationales = {**fallback, **llm_rationales}
                current_state.constraints.setdefault("rationale_meta", {})["status"] = "llm_generated"
    except Exception as exc:
        current_state.constraints.setdefault("rationale_warnings", []).append(str(exc))
        current_state.constraints.setdefault("rationale_meta", {})["status"] = "fallback_generated"

    current_state.final_itinerary["creative_plan"] = _attach_rationales(creative_plan, rationales)
    current_state.constraints.setdefault("rationale_meta", {}).setdefault("status", "fallback_generated")
    current_state.constraints["rationale_meta"]["activity_count"] = len(activities)
    current_state.constraints["rationale_meta"]["images_fetched"] = sum(
        1 for item in activities if _activity_image_url(item)
    )
    return current_state
