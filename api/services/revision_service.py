"""Revision proposal service for `/api/trip_adjust`."""

import json
import os
import re
from typing import Any, Dict, List, Optional

from api.schemas import TripAdjustRequest, TripAdjustResponse


# 將前端目前完整 plan 壓縮成 Revision Agent prompt 需要的精簡狀態。
def compact_current_plan_for_revision(current_plan: Dict[str, Any]) -> Dict[str, Any]:
    """把目前正式行程壓成 Revision Agent 需要看的狀態，避免整包前端雜訊進 prompt。"""
    if not isinstance(current_plan, dict):
        return {}
    itinerary = []
    for day in current_plan.get("itinerary") or []:
        if not isinstance(day, dict):
            continue
        itinerary.append(
            {
                "day": day.get("day"),
                "title": day.get("title") or "",
                "content": day.get("content") or "",
                "leg_distances": day.get("leg_distances"),
            }
        )
    flight = current_plan.get("flight") or current_plan.get("selected_transport") or None
    hotel = current_plan.get("hotel") or None
    hotel_segments = current_plan.get("hotel_segments") or []
    return {
        "date_range": current_plan.get("date_range"),
        "total_cost": current_plan.get("total_cost"),
        "cost_breakdown": current_plan.get("cost_breakdown"),
        "lodging_summary": current_plan.get("lodging_summary"),
        "trip_scope": current_plan.get("trip_scope"),
        "skip_flight": current_plan.get("skip_flight"),
        "skip_hotel": current_plan.get("skip_hotel"),
        "flight": flight,
        "hotel": hotel,
        "hotel_segments": hotel_segments,
        "itinerary": itinerary,
    }


# 移除 LLM 可能包在 JSON 外層的 markdown code fence。
def strip_json_code_fence(text: str) -> str:
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip()).strip()


# 呼叫 LLM，依使用者最新訊息產生 structured revision proposal。
def generate_trip_revision_with_llm(api_key: str, request: TripAdjustRequest) -> Dict[str, Any]:
    """讓 LLM 依 current_plan 與使用者自然語言產生 structured revision proposal。"""
    import openai

    client = openai.OpenAI(api_key=api_key)
    compact_plan = compact_current_plan_for_revision(request.current_plan)
    current_plan_json = json.dumps(compact_plan, ensure_ascii=False)
    preferences_json = json.dumps(request.preferences or {}, ensure_ascii=False)
    history_json = json.dumps((request.history or [])[-8:], ensure_ascii=False)

    prompt = f"""你是互動式旅遊規劃系統中的 Revision Agent。

你的任務：根據使用者最新訊息，針對「目前正式行程 current_plan」產生一份可確認的修訂提案。
你不是重新產生一份全新行程，而是要保留不需更動的部分，只提出必要的修改。

重要原則：
1. 不要直接覆蓋整份行程；請輸出 structured JSON proposal。
2. 若需要改每日行程，請用 day_patches 表示 before / after。
3. 若只是回答問題或比較方案，可以使用 comparison 與 reply；若有建議套用的 top-level 變更，可放在 proposed_plan。
4. proposed_plan 可以是「局部更新」物件，例如只包含 date_range、total_cost、cost_breakdown；不必重複整份 current_plan。
5. 若 scope=day，優先只修改指定 day；除非使用者明確要求跨天調整。
6. 沒被影響的天數不要出現在 day_patches。
7. content 每一行請維持「• 」開頭，方便前端顯示。
8. 回傳必須是純 JSON，不要 markdown，不要 ```。

使用者原始需求：
{request.query or "（未提供）"}

目前互動範圍：
scope = {request.scope}
day = {request.day}

使用者偏好：
{preferences_json}

最近對話：
{history_json}

目前正式行程 current_plan：
{current_plan_json}

使用者最新訊息：
{request.message}

請輸出 JSON，格式如下：
{{
  "reply": "給使用者看的簡短說明",
  "intent": "day_revision | global_revision | date_shift_compare | price_compare | lodging_adjustment | general_question",
  "comparison": null 或 {{
    "original_total": 數字或 null,
    "new_total": 數字或 null,
    "diff": 數字或 null,
    "note": "比較說明"
  }},
  "change_summary": ["這次改了什麼"],
  "affected_days": [1, 2],
  "day_patches": [
    {{
      "day": 2,
      "before": {{"title": "原標題", "content": "原內容"}},
      "after": {{"title": "新標題", "content": "新內容"}},
      "reason": "為什麼這樣改"
    }}
  ],
  "proposed_plan": null 或 {{"date_range": "新的日期摘要", "total_cost": 12345, "cost_breakdown": "新的費用摘要"}},
  "requires_confirmation": true
}}"""

    response = client.chat.completions.create(
        model=os.getenv("OPENAI_REVISION_MODEL", "gpt-4o-mini"),
        messages=[{"role": "user", "content": prompt}],
        max_tokens=3500,
        temperature=0.2,
    )
    raw = strip_json_code_fence(response.choices[0].message.content or "")
    obj = json.loads(raw)
    return obj if isinstance(obj, dict) else {}


# 清理並補齊 LLM proposal 欄位，整理成 TripAdjustResponse 可接受的 dict。
def normalize_trip_revision_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """把 LLM 回傳整理成 TripAdjustResponse 可接受的形狀。"""
    if not isinstance(payload, dict):
        payload = {}
    out: Dict[str, Any] = {
        "reply": str(payload.get("reply") or "我已根據目前行程產生一份修訂提案，請在右側確認是否套用。"),
        "intent": str(payload.get("intent") or "general"),
        "comparison": payload.get("comparison") if isinstance(payload.get("comparison"), dict) else None,
        "change_summary": payload.get("change_summary") if isinstance(payload.get("change_summary"), list) else [],
        "affected_days": payload.get("affected_days") if isinstance(payload.get("affected_days"), list) else [],
        "day_patches": payload.get("day_patches") if isinstance(payload.get("day_patches"), list) else [],
        "proposed_plan": payload.get("proposed_plan") if isinstance(payload.get("proposed_plan"), dict) else None,
        "requires_confirmation": payload.get("requires_confirmation", True) is not False,
    }
    out["change_summary"] = [str(item).strip() for item in out["change_summary"] if str(item).strip()]
    clean_days: List[int] = []
    for day in out["affected_days"]:
        try:
            clean_days.append(int(day))
        except Exception:
            continue
    out["affected_days"] = sorted(set(clean_days))
    return out


# 從 current_plan 裡找出指定 day 的原始 title/content，供 before 欄位使用。
def find_current_day_record(current_plan: Dict[str, Any], day: int) -> Dict[str, Any]:
    for item in current_plan.get("itinerary") or []:
        if not isinstance(item, dict):
            continue
        try:
            if int(item.get("day")) == int(day):
                return {
                    "title": str(item.get("title") or ""),
                    "content": str(item.get("content") or ""),
                }
        except Exception:
            continue
    return {"title": "", "content": ""}


# 將 day_patches 與 top-level proposed updates 合成一份完整 proposed_plan。
def build_proposed_plan_from_revision(
    current_plan: Dict[str, Any],
    proposal: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """用 Python 穩定地把 day_patches/top-level 更新合成 proposed_plan。"""
    if not isinstance(current_plan, dict):
        return None
    proposed_updates = proposal.get("proposed_plan") if isinstance(proposal.get("proposed_plan"), dict) else {}
    patches = proposal.get("day_patches") if isinstance(proposal.get("day_patches"), list) else []
    if not proposed_updates and not patches:
        return None

    proposed = json.loads(json.dumps(current_plan, ensure_ascii=False))
    if proposed_updates:
        proposed.update(proposed_updates)

    itinerary = proposed.get("itinerary")
    if not isinstance(itinerary, list):
        return proposed

    patch_by_day: Dict[int, Dict[str, Any]] = {}
    for patch in patches:
        if not isinstance(patch, dict):
            continue
        try:
            day_num = int(patch.get("day"))
        except Exception:
            continue
        after = patch.get("after")
        if isinstance(after, dict):
            patch_by_day[day_num] = after

    for item in itinerary:
        if not isinstance(item, dict):
            continue
        try:
            day_num = int(item.get("day"))
        except Exception:
            continue
        after = patch_by_day.get(day_num)
        if not after:
            continue
        item["title"] = str(after.get("title") or item.get("title") or "")
        item["content"] = str(after.get("content") or item.get("content") or "")
        item.pop("activities", None)
    return proposed


# 若 LLM 漏掉 patch.before，從 current_plan 補齊，確保前端可做 before/after 比較。
def fill_missing_patch_before(current_plan: Dict[str, Any], patches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """若 LLM 漏掉 before，使用 current_plan 補上，讓前端 before/after 一定可比。"""
    out: List[Dict[str, Any]] = []
    for patch in patches or []:
        if not isinstance(patch, dict):
            continue
        try:
            day_num = int(patch.get("day"))
        except Exception:
            continue
        before = (
            patch.get("before")
            if isinstance(patch.get("before"), dict)
            else find_current_day_record(current_plan, day_num)
        )
        after = patch.get("after") if isinstance(patch.get("after"), dict) else {}
        out.append(
            {
                "day": day_num,
                "before": before,
                "after": after,
                "reason": str(patch.get("reason") or ""),
            }
        )
    return out


# 處理 `/api/trip_adjust`，回傳需使用者確認後才套用的修訂提案。
async def trip_adjust_response(request: TripAdjustRequest) -> TripAdjustResponse:
    """AI修改：已有行程後的自然語言修訂入口，回傳 proposal，前端確認後才套用。"""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return TripAdjustResponse(
            reply="目前無法產生修訂提案，請先設定 OPENAI_API_KEY。",
            requires_confirmation=False,
        )
    if not isinstance(request.current_plan, dict) or not request.current_plan.get("itinerary"):
        return TripAdjustResponse(
            reply="目前沒有可修訂的正式行程，請先產生一份初版行程。",
            requires_confirmation=False,
        )
    if not (request.message or "").strip():
        return TripAdjustResponse(reply="請輸入想調整的內容。", requires_confirmation=False)

    try:
        proposal = normalize_trip_revision_payload(generate_trip_revision_with_llm(api_key, request))
        proposal["day_patches"] = fill_missing_patch_before(request.current_plan, proposal.get("day_patches") or [])
        if not proposal.get("affected_days") and proposal["day_patches"]:
            proposal["affected_days"] = sorted({int(patch["day"]) for patch in proposal["day_patches"]})
        proposed_plan = build_proposed_plan_from_revision(request.current_plan, proposal)
        if proposed_plan is not None:
            proposal["proposed_plan"] = proposed_plan
        return TripAdjustResponse(**proposal)
    except Exception as exc:
        return TripAdjustResponse(
            reply=f"產生修訂提案時發生錯誤：{str(exc)}",
            requires_confirmation=False,
        )
