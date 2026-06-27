"""Legacy discussion and day-regeneration services."""

import json
import os
import re
from typing import Any, Dict, List, Optional

from api.schemas import (
    DayItinerary,
    DiscussCandidate,
    DiscussGlobalRequest,
    DiscussRequest,
    DiscussResponse,
    RegenerateFollowingRequest,
    RegenerateFollowingResponse,
    UpdatedDay,
)
from api.services.common import activities_to_day_content
from api_itinerary_enrich import (
    days_needing_replan_for_poi_overlap,
    enrich_itinerary_dicts,
    meaningful_line_count,
)
from main import PlannerAgent, PlanningState


# 將單日討論 request 轉成 PlannerAgent 重新補排時使用的 constraints。
def discuss_constraints_from_request(request: DiscussRequest) -> Dict[str, Any]:
    return {
        "trip_scope": request.trip_scope,
        "need_hotel": request.need_hotel,
        "transport_pref": request.transport_pref,
        "pace": request.pace,
        "dietary_notes": (request.dietary_notes or "").strip(),
        "travel_with_kids": request.travel_with_kids,
        "travel_with_seniors": request.travel_with_seniors,
    }


# 將全域討論 request 轉成 PlannerAgent 重新補排時使用的 constraints。
def discuss_constraints_from_global(request: DiscussGlobalRequest) -> Dict[str, Any]:
    return {
        "trip_scope": request.trip_scope,
        "need_hotel": request.need_hotel,
        "transport_pref": request.transport_pref,
        "pace": request.pace,
        "dietary_notes": (request.dietary_notes or "").strip(),
        "travel_with_kids": request.travel_with_kids,
        "travel_with_seniors": request.travel_with_seniors,
    }


# 合併 LLM 更新的天數，必要時補排空天或重複景點，最後重新 enrich 行程。
def merge_updated_days_rebalance_enrich(
    *,
    api_key: str,
    full_itinerary: List[DayItinerary],
    updated_days_list: List[UpdatedDay],
    user_query: str,
    constraints: Dict[str, Any],
    force_skip_flight: bool,
) -> tuple[List[DayItinerary], Optional[str]]:
    """與 /api/discuss 全域模式相同：合併多日、補空天／去重、距離 enrich。"""
    by_day: Dict[int, Dict[str, Any]] = {}
    for day in full_itinerary:
        by_day[day.day] = {"day": day.day, "title": day.title, "content": day.content}
    for updated_day in updated_days_list:
        by_day[updated_day.day] = {
            "day": updated_day.day,
            "title": updated_day.title,
            "content": updated_day.content,
        }

    sparse_lines = [
        day for day in sorted(by_day.keys())
        if meaningful_line_count(by_day[day]["content"]) < 2
    ]
    updated_nums = {updated_day.day for updated_day in updated_days_list}
    dup_replan = days_needing_replan_for_poi_overlap(by_day, updated_nums)
    replan_days = sorted(set(sparse_lines) | set(dup_replan))
    rebalance_note: Optional[str] = None
    query = (user_query or "").strip() or "旅行"

    if replan_days:
        planner = PlannerAgent(api_key=api_key)
        state = PlanningState(user_query=query, constraints=dict(constraints))
        if force_skip_flight:
            state.constraints["skip_flight"] = True
        snapshot = [by_day[key] for key in sorted(by_day.keys())]
        regenerated = planner.regenerate_sparse_days(state, replan_days, snapshot)
        for item in regenerated:
            day_num = int(item.get("day", 0))
            if day_num <= 0:
                continue
            activities = item.get("activities", [])
            if not isinstance(activities, list):
                activities = []
            by_day[day_num] = {
                "day": day_num,
                "title": str(item.get("theme", by_day.get(day_num, {}).get("title", ""))),
                "content": activities_to_day_content(activities),
            }
        parts: List[str] = []
        if sparse_lines:
            parts.append(f"下列天數有效行程不足，已自動補排：{sparse_lines}")
        if dup_replan:
            parts.append(
                f"下列天與剛更新的天數有**相同景點**，已自動重排以免重複：{dup_replan}"
            )
        rebalance_note = " ".join(parts) if parts else None

    final_rows = [by_day[key] for key in sorted(by_day.keys())]
    enriched = enrich_itinerary_dicts(final_rows, query)
    full_out = [
        DayItinerary(
            day=int(row["day"]),
            title=str(row.get("title", "")),
            content=str(row.get("content", "")),
            leg_distances=row.get("leg_distances"),
        )
        for row in enriched
    ]
    return full_out, rebalance_note


# 處理 `/api/discuss`，讓舊版討論流程直接回傳可套用的單日或多日更新。
async def discuss_day_response(request: DiscussRequest) -> DiscussResponse:
    """每日討論：可單日改寫；若有帶 full_itinerary 則支援跨日搬移，並對「空天」自動補排。"""
    import openai

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return DiscussResponse(reply="目前無法回覆（請設定 OPENAI_API_KEY）。")
    client = openai.OpenAI(api_key=api_key)

    use_global = bool(request.full_itinerary)
    if use_global:
        lines_parts = []
        for day in sorted(request.full_itinerary, key=lambda item: item.day):
            lines_parts.append(f"=== 第 {day.day} 天 - {day.title} ===\n{day.content}")
        all_days_text = "\n\n".join(lines_parts)
        prompt = f"""你是貼心的旅遊助理。以下是使用者**目前完整行程**（所有天數）：

{all_days_text}

使用者正在「第 {request.day} 天」的討論區送出訊息，但指令可能涉及**跨天調整**（例如把第一天的景點移到第三天、交換兩天、某天清空）。

使用者說：「{request.user_message}」

請依下列規則回覆，且**必須**回傳純 JSON，不要 markdown 或其它說明：

1. 若需要改行程（單日或多日），給 "reply" 與 **"updated_days"**：陣列，每個元素為 {{"day": 整數, "title": "當日主題", "content": "• 第一項\\n• 第二項…"}}。
2. **跨天搬移時**，必須列出**所有**內容有變的天（含被清空、變少的天），不要只回當前討論日。
3. 只改某一天時（例如只改第 2 天），也請檢查其它天是否仍排了**相同景點**；若有，請在同一個 updated_days 裡一併改寫那些天，不要留下重複景點。
4. 若只是閒聊、問路況、不需改表，"updated_days" 設為 null 或 []。
5. 可選擇性保留 "updated_day" 單一物件（與目前討論日一致時），但以 "updated_days" 為準。
6. **多選排法（candidates）**：當使用者想要「多種排法／選項／先選再定稿」、或訊息含「列出.*選項／多種排法」等意圖時，請回 **"candidates"** 陣列（2～4 個），每個為 {{"id":"c1","title":"短標題","lines":["• 上午…","• 中午…"]}}；此時 **不要** 給 updated_day / updated_days（留待使用者勾選後再合併）。若已可直接改行程則給 updated_days 且 **不要** 同時給 candidates。

JSON 範例：
{{"reply": "已把 A 景點改到第三天，第一天改為市區輕鬆逛。", "updated_days": [{{"day": 1, "title": "...", "content": "• ..."}}, {{"day": 3, "title": "...", "content": "• ..."}}] }}

只輸出 JSON，不要其它文字。"""
        max_tokens = 2500
    else:
        prompt = f"""你是貼心的旅遊助理。使用者正在規劃「第 {request.day} 天 - {request.day_title}」的行程，目前內容如下：

{request.day_content}

使用者說：「{request.user_message}」

請依下列規則回覆，且**必須**回傳純 JSON，不要 markdown 或其它說明：

1. 若使用者要求**修改、調整、替換**此日行程（例如換景點、改時間、加行程），請在 JSON 裡同時給出「簡短回覆」與「更新後的該日行程」。
2. 若只是打招呼、問問題、或不需要改行程，只給「簡短回覆」，updated_day 設為 null。
3. **多選排法（candidates）**：當使用者想要「多種排法／選項／先選再定稿」、或訊息含「列出.*選項／多種排法」等意圖時，請回 **"candidates"**（2～4 個），每個為 {{"id":"c1","title":"短標題","lines":["• 上午…","• 中午…"]}}；此時 **不要** 給 updated_day。若已可直接改行程則給 updated_day 且 **不要** 同時給 candidates。

JSON 格式（嚴格遵守）：
{{"reply": "你的 1～3 句簡短回覆", "updated_day": {{"day": {request.day}, "title": "本日主題標題", "content": "• 項目一\\n• 項目二\\n• 項目三"}} 或 null}}

範例（有修改時）：{{"reply": "已幫你把女僕咖啡廳改成池袋太陽城！", "updated_day": {{"day": 2, "title": "動漫聖地巡禮", "content": "• 上午 09:00 秋葉原電器街\\n• 中午 12:00 池袋太陽城\\n• 下午 14:00 中野百老匯"}}}}
範例（不修改時）：{{"reply": "收到，這天行程很順！", "updated_day": null}}

只輸出上述 JSON，不要其它文字。"""
        max_tokens = 400

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
        )
        raw = (response.choices[0].message.content or "").strip()
        reply = "收到你的想法，會納入參考！"
        updated_day: Optional[UpdatedDay] = None
        updated_days_list: Optional[List[UpdatedDay]] = None
        full_out: Optional[List[DayItinerary]] = None
        rebalance_note: Optional[str] = None
        candidates_out: Optional[List[DiscussCandidate]] = None

        try:
            json_str = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw).strip()
            obj = json.loads(json_str)
            reply = (obj.get("reply") or reply).strip()

            raw_candidates = obj.get("candidates")
            if isinstance(raw_candidates, list) and raw_candidates:
                parsed_candidates: List[DiscussCandidate] = []
                for candidate in raw_candidates:
                    if not isinstance(candidate, dict) or not candidate.get("id"):
                        continue
                    lines_raw = candidate.get("lines")
                    lines = (
                        [str(line).strip() for line in lines_raw if str(line).strip()]
                        if isinstance(lines_raw, list)
                        else []
                    )
                    parsed_candidates.append(
                        DiscussCandidate(
                            id=str(candidate["id"]).strip(),
                            title=str(candidate.get("title") or "").strip() or "方案",
                            lines=lines,
                        )
                    )
                if parsed_candidates:
                    candidates_out = parsed_candidates

            merged_map: Dict[int, UpdatedDay] = {}

            updated_days = obj.get("updated_days")
            if isinstance(updated_days, list):
                for item in updated_days:
                    if not isinstance(item, dict) or item.get("day") is None:
                        continue
                    day_num = int(item["day"])
                    merged_map[day_num] = UpdatedDay(
                        day=day_num,
                        title=str(item.get("title", "")),
                        content=str(item.get("content", "")),
                    )

            updated_single = obj.get("updated_day")
            if isinstance(updated_single, dict) and updated_single.get("day") is not None:
                day_num = int(updated_single["day"])
                if day_num not in merged_map:
                    merged_map[day_num] = UpdatedDay(
                        day=day_num,
                        title=str(updated_single.get("title", request.day_title)),
                        content=str(updated_single.get("content", request.day_content)),
                    )

            if merged_map:
                updated_days_list = [merged_map[key] for key in sorted(merged_map.keys())]
                focused_day = merged_map.get(request.day)
                updated_day = focused_day or (updated_days_list[0] if len(updated_days_list) == 1 else None)

            # 多選排法：僅回 candidates 時不套用 updated_day，避免與前端勾選流程衝突
            if candidates_out:
                updated_day = None
                updated_days_list = None

            if use_global and request.full_itinerary and updated_days_list:
                full_out, rebalance_note = merge_updated_days_rebalance_enrich(
                    api_key=api_key,
                    full_itinerary=request.full_itinerary,
                    updated_days_list=updated_days_list,
                    user_query=(request.query or "").strip() or "旅行",
                    constraints=discuss_constraints_from_request(request),
                    force_skip_flight=request.force_skip_flight,
                )
        except (json.JSONDecodeError, ValueError, KeyError):
            pass

        return DiscussResponse(
            reply=reply,
            updated_day=updated_day,
            updated_days=updated_days_list,
            itinerary=full_out,
            rebalance_note=rebalance_note,
            candidates=candidates_out,
        )
    except Exception as exc:
        return DiscussResponse(reply=f"回覆時發生錯誤：{str(exc)}")


# 處理 `/api/discuss_global`，依使用者整體方向改寫多日行程。
async def discuss_global_response(request: DiscussGlobalRequest) -> DiscussResponse:
    """整體行程對話：依使用者大方向調整；可鎖定若干活動原文，其餘天數重排。"""
    import openai

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return DiscussResponse(reply="目前無法回覆（請設定 OPENAI_API_KEY）。")
    if not (request.user_message or "").strip():
        return DiscussResponse(reply="請輸入想調整的方向後再送出。")
    if not request.full_itinerary:
        return DiscussResponse(reply="沒有行程資料可調整。")

    client = openai.OpenAI(api_key=api_key)
    lines_parts = []
    for day in sorted(request.full_itinerary, key=lambda item: item.day):
        lines_parts.append(f"=== 第 {day.day} 天 - {day.title} ===\n{day.content}")
    all_days_text = "\n\n".join(lines_parts)
    keep_lines = [str(item).strip() for item in (request.keep_titles or []) if str(item).strip()]
    if keep_lines:
        keep_block = "\n".join(f"- {item}" for item in keep_lines)
    else:
        keep_block = "（使用者未勾選必留項—可依說明自由重排各天，但仍須符合原始 query 與目的地，且全程同一城市脈絡。）"

    trip_opts = {
        "trip_scope": request.trip_scope,
        "need_hotel": request.need_hotel,
        "skip_flight": request.force_skip_flight,
        "transport_pref": request.transport_pref,
        "pace": request.pace,
        "dietary_notes": (request.dietary_notes or "").strip(),
        "travel_with_kids": request.travel_with_kids,
        "travel_with_seniors": request.travel_with_seniors,
    }
    user_query = (request.query or "").strip() or "旅行"

    prompt = f"""你是貼心的旅遊助理。使用者正在做【整體行程／大方向】調整（不是只改某一天）。

以下是使用者**目前完整行程**（所有天數）：

{all_days_text}

使用者原始需求（摘要）：「{user_query}」

**必須保留的活動／景點**（下列每一條字串都必須完整出現在某一天的行程 content 裡，可改排到別天、可加前綴「• 」與換行，但**不可刪除**也不可改成無關地點）：
{keep_block}

使用者對【整體大方向】的說明：「{request.user_message.strip()}」

行程偏好（JSON）：{json.dumps(trip_opts, ensure_ascii=False)}

請依下列規則回覆，且**必須**回傳純 JSON，不要 markdown 或其它說明：

1. "reply"：繁體中文，1～4 句，說明你如何調整。
2. "updated_days"：陣列。列出**所有**內容有變動的天；每一天為 {{"day": 整數, "title": "當日主題", "content": "• 第一行\\n• 第二行…"}}。
   - 若有「必須保留」清單：每一天寫入的 content 須與其它天合併後，**涵蓋**清單中每一條保留字串（可出現在不同天）。
   - 未出現在保留清單中的活動，可依使用者大方向刪除、替換或改寫。
   - 若 need_hotel 為 true：除最後返程日外，每天結尾盡量安排返回住宿或市區休息的語意（與既有逐日討論慣例一致）。
   - 若 skip_flight 為 true：不要寫搭國際線飛往海外等不合理敘述。
3. 若完全不需要改表（純問答），"updated_days" 可為 []。

只輸出 JSON，不要其它文字。"""

    reply = "收到你的想法，會納入參考！"
    full_out: Optional[List[DayItinerary]] = None
    rebalance_note: Optional[str] = None
    updated_days_list: Optional[List[UpdatedDay]] = None

    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=4000,
        )
        raw = (response.choices[0].message.content or "").strip()
        json_str = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw).strip()
        obj = json.loads(json_str)
        reply = (obj.get("reply") or reply).strip()

        merged_map: Dict[int, UpdatedDay] = {}
        updated_days = obj.get("updated_days")
        if isinstance(updated_days, list):
            for item in updated_days:
                if not isinstance(item, dict) or item.get("day") is None:
                    continue
                day_num = int(item["day"])
                merged_map[day_num] = UpdatedDay(
                    day=day_num,
                    title=str(item.get("title", "")),
                    content=str(item.get("content", "")),
                )
        if merged_map:
            updated_days_list = [merged_map[key] for key in sorted(merged_map.keys())]

        if updated_days_list:
            full_out, rebalance_note = merge_updated_days_rebalance_enrich(
                api_key=api_key,
                full_itinerary=request.full_itinerary,
                updated_days_list=updated_days_list,
                user_query=user_query,
                constraints=discuss_constraints_from_global(request),
                force_skip_flight=request.force_skip_flight,
            )
    except (json.JSONDecodeError, ValueError, KeyError):
        reply = reply + "（無法解析模型回傳的 JSON，請稍後換句話再試。）"
    except Exception as exc:
        return DiscussResponse(reply=f"回覆時發生錯誤：{str(exc)}")

    return DiscussResponse(
        reply=reply,
        updated_day=None,
        updated_days=updated_days_list,
        itinerary=full_out,
        rebalance_note=rebalance_note,
        candidates=None,
    )


# 處理 `/api/regenerate_following`，從指定天數後重新產生後續行程。
async def regenerate_following_response(request: RegenerateFollowingRequest) -> RegenerateFollowingResponse:
    """依目前完整行程與「第 from_day 天之後應重排」的語意，重生成 from_day+1 ～ 最後一天。"""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return RegenerateFollowingResponse(status="error", message="OPENAI_API_KEY 未設定")

    if not request.itinerary:
        return RegenerateFollowingResponse(status="error", message="itinerary 不可為空")

    try:
        planner = PlannerAgent(api_key=api_key)
        state = PlanningState(
            user_query=request.user_query,
            constraints={
                "trip_scope": request.trip_scope,
                "need_hotel": request.need_hotel,
                "transport_pref": request.transport_pref,
                "pace": request.pace,
                "dietary_notes": (request.dietary_notes or "").strip(),
                "travel_with_kids": request.travel_with_kids,
                "travel_with_seniors": request.travel_with_seniors,
            },
        )
        if request.force_skip_flight:
            state.constraints["skip_flight"] = True

        snapshot = [{"day": day.day, "title": day.title, "content": day.content} for day in request.itinerary]
        raw = planner.regenerate_following_days(state, request.from_day, snapshot)

        out_days: List[DayItinerary] = []
        for item in raw:
            activities = item.get("activities", [])
            if not isinstance(activities, list):
                activities = []
            out_days.append(
                DayItinerary(
                    day=int(item.get("day", 0)),
                    title=str(item.get("theme", "")),
                    content=activities_to_day_content(activities),
                )
            )

        enriched = enrich_itinerary_dicts(
            [{"day": day.day, "title": day.title, "content": day.content} for day in out_days],
            request.user_query,
        )
        out_days = [
            DayItinerary(
                day=int(row["day"]),
                title=str(row.get("title", "")),
                content=str(row.get("content", "")),
                leg_distances=row.get("leg_distances"),
            )
            for row in enriched
        ]

        return RegenerateFollowingResponse(
            status="success",
            updated_days=out_days,
            message=f"已依第 {request.from_day} 天之後，重排 {len(out_days)} 天行程",
        )
    except Exception as exc:
        return RegenerateFollowingResponse(status="error", message=str(exc))
