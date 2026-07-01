"""
後端 API（免費／對照版）
- 使用 planner_free.PlannerFreeAgent：Amadeus（航班+飯店）+ Wikipedia（景點）
- 回應格式與 api_server.py 相同，方便前端用 VITE_API_URL 切換比較
- 預設埠：8001（SerpApi 版 api_server.py 為 8000）
"""
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict, Optional, Any

from dotenv import load_dotenv
load_dotenv()

from state.model import PlanningState
from planner_free import PlannerFreeAgent
from api_itinerary_enrich import meaningful_line_count, enrich_itinerary_dicts, days_needing_replan_for_poi_overlap
from persistence.user_travel_db import init_user_travel_db, record_travel_memory, build_peer_hints_for_planning
from tools.booking_links import enrich_plan_payload_booking_urls
from tools.planning_resilience import classify_planning_exception, compose_error_response_message

app = FastAPI(title="AI 旅遊規劃 API（Amadeus + Wikipedia 對照版）")


@app.on_event("startup")
async def _startup_user_db_free():
    init_user_travel_db()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class PlanRequest(BaseModel):
    query: str
    trip_scope: str = "international"
    need_hotel: bool = True
    force_skip_flight: bool = False
    transport_pref: str = "public"
    pace: str = "normal"
    dietary_notes: str = ""
    travel_with_kids: bool = False
    travel_with_seniors: bool = False
    client_user_id: Optional[str] = None
    use_peer_memory: bool = True


class DayItinerary(BaseModel):
    day: int
    title: str
    content: str
    leg_distances: Optional[str] = None


class PlanResponse(BaseModel):
    status: str
    progress: int
    itinerary: List[DayItinerary]
    flight: Optional[Dict[str, Any]] = None
    flight_options: Optional[List[Dict[str, Any]]] = None
    hotel: Optional[Dict[str, Any]] = None
    hotel_options: Optional[List[Dict[str, Any]]] = None
    total_cost: Optional[float] = None
    date_range: Optional[str] = None
    cost_breakdown: Optional[str] = None
    message: Optional[str] = None
    trip_scope: str = "international"
    skip_flight: bool = False
    skip_hotel: bool = False


class DiscussRequest(BaseModel):
    day: int
    day_title: str
    day_content: str
    user_message: str
    query: Optional[str] = None
    full_itinerary: Optional[List[DayItinerary]] = None
    trip_scope: str = "international"
    need_hotel: bool = True
    force_skip_flight: bool = False
    transport_pref: str = "public"
    pace: str = "normal"
    dietary_notes: str = ""
    travel_with_kids: bool = False
    travel_with_seniors: bool = False


class UpdatedDay(BaseModel):
    day: int
    title: str
    content: str


class DiscussResponse(BaseModel):
    reply: str
    updated_day: Optional[UpdatedDay] = None
    updated_days: Optional[List[UpdatedDay]] = None
    itinerary: Optional[List[DayItinerary]] = None
    rebalance_note: Optional[str] = None


class RegenerateFollowingRequest(BaseModel):
    user_query: str
    from_day: int
    itinerary: List[DayItinerary]
    trip_scope: str = "international"
    need_hotel: bool = True
    force_skip_flight: bool = False
    transport_pref: str = "public"
    pace: str = "normal"
    dietary_notes: str = ""
    travel_with_kids: bool = False
    travel_with_seniors: bool = False


class RegenerateFollowingResponse(BaseModel):
    status: str
    updated_days: List[DayItinerary] = []
    message: Optional[str] = None


def _activities_to_day_content(activities: List[Any]) -> str:
    lines: List[str] = []
    for a in activities:
        s = str(a).strip()
        if not s:
            continue
        lines.append(s if s.startswith("•") else f"• {s}")
    return "\n".join(lines)


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "backend": "free_apis"}


@app.post("/api/plan", response_model=PlanResponse)
async def plan_trip(request: PlanRequest):
    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return PlanResponse(
                status="error", progress=0, itinerary=[],
                message="OPENAI_API_KEY 未設定"
            )

        if not os.getenv("AMADEUS_CLIENT_ID") or not os.getenv("AMADEUS_CLIENT_SECRET"):
            return PlanResponse(
                status="error", progress=0, itinerary=[],
                message="對照版需設定 AMADEUS_CLIENT_ID 與 AMADEUS_CLIENT_SECRET（見 FREE_API_COMPARE.md）"
            )

        planner = PlannerFreeAgent(api_key=api_key)
        pref_for_db = {
            "trip_scope": request.trip_scope,
            "need_hotel": request.need_hotel,
            "transport_pref": request.transport_pref,
            "pace": request.pace,
            "dietary_notes": (request.dietary_notes or "").strip(),
            "travel_with_kids": request.travel_with_kids,
            "travel_with_seniors": request.travel_with_seniors,
        }
        state = PlanningState(
            user_query=request.query,
            constraints=dict(pref_for_db),
        )
        if request.force_skip_flight:
            state.constraints["skip_flight"] = True
        if request.use_peer_memory:
            peer = build_peer_hints_for_planning(
                query=request.query,
                current_prefs=pref_for_db,
                external_id=request.client_user_id,
                top_k=3,
            )
            if peer:
                state.constraints["peer_traveler_hints"] = peer
        state = planner.generate_initial_plan(state)
        state = planner.execute_plan(state)
        state = planner.find_best_option(state)
        state = planner.optimize_itinerary(state)

        final = state.final_itinerary
        if "error" in final:
            err_msg = final.get("error", "規劃失敗")
            if "找不到有效的航班和飯店組合" in err_msg:
                err_msg += (
                    " Amadeus 測試環境有時無報價或僅回飯店名無價格；"
                    "可換日期／城市或改回 SerpApi 版（8000）比較。"
                )
            return PlanResponse(
                status="error", progress=0, itinerary=[],
                message=compose_error_response_message(err_msg, True),
            )

        itinerary_list: List[DayItinerary] = []
        if "creative_plan" in final:
            creative = final.get("creative_plan", {})
            for item in creative.get("itinerary", []):
                activities = item.get("activities", [])
                content = "\n".join(f"• {a}" for a in activities) if isinstance(activities, list) else str(activities)
                itinerary_list.append(DayItinerary(
                    day=item.get("day", 0),
                    title=item.get("theme", ""),
                    content=content,
                ))

        if itinerary_list:
            _rows = [{"day": d.day, "title": d.title, "content": d.content} for d in itinerary_list]
            itinerary_list = [
                DayItinerary(
                    day=int(r["day"]),
                    title=str(r.get("title", "")),
                    content=str(r.get("content", "")),
                    leg_distances=r.get("leg_distances"),
                )
                for r in enrich_itinerary_dicts(_rows, request.query)
            ]

        skip_flight = planner._skip_flight(state)
        skip_hotel = not planner._need_hotel(state)

        try:
            record_travel_memory(
                query=request.query,
                preference_dict=pref_for_db,
                external_id=request.client_user_id,
                plan_success=True,
            )
        except Exception:
            pass

        enrich_plan_payload_booking_urls(
            final,
            request.query,
            final.get("flight_options"),
            final.get("hotel_options"),
            execution_history=getattr(state, "execution_history", None),
        )

        return PlanResponse(
            status="success",
            progress=100,
            itinerary=itinerary_list,
            flight=final.get("flight"),
            flight_options=final.get("flight_options"),
            hotel=final.get("hotel"),
            hotel_options=final.get("hotel_options"),
            total_cost=final.get("total_cost"),
            date_range=final.get("date_range"),
            cost_breakdown=final.get("cost_breakdown"),
            message="行程規劃完成（Amadeus + Wikipedia 對照版）",
            trip_scope=request.trip_scope,
            skip_flight=skip_flight,
            skip_hotel=skip_hotel,
        )
    except Exception as e:
        info = classify_planning_exception(e)
        return PlanResponse(
            status="error", progress=0, itinerary=[],
            message=compose_error_response_message(info["user_message"], True),
        )


def _discuss_constraints_from_request(request: DiscussRequest) -> Dict[str, Any]:
    return {
        "trip_scope": request.trip_scope,
        "need_hotel": request.need_hotel,
        "transport_pref": request.transport_pref,
        "pace": request.pace,
        "dietary_notes": (request.dietary_notes or "").strip(),
        "travel_with_kids": request.travel_with_kids,
        "travel_with_seniors": request.travel_with_seniors,
    }


@app.post("/api/discuss", response_model=DiscussResponse)
async def discuss_day(request: DiscussRequest):
    import json
    import re
    import openai
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return DiscussResponse(reply="目前無法回覆（請設定 OPENAI_API_KEY）。")
    client = openai.OpenAI(api_key=api_key)

    use_global = bool(request.full_itinerary)
    if use_global:
        lines_parts = []
        for d in sorted(request.full_itinerary, key=lambda x: x.day):
            lines_parts.append(f"=== 第 {d.day} 天 - {d.title} ===\n{d.content}")
        all_days_text = "\n\n".join(lines_parts)
        prompt = f"""你是貼心的旅遊助理。以下是使用者**目前完整行程**（所有天數）：

{all_days_text}

使用者正在「第 {request.day} 天」的討論區送出訊息，但指令可能涉及**跨天調整**（例如把第一天的景點移到第三天、交換兩天、某天清空）。

使用者說：「{request.user_message}」

請依下列規則回覆，且**必須**回傳純 JSON，不要 markdown 或其它說明：

1. 若需要改行程（單日或多日），給 "reply" 與 **"updated_days"**：陣列，每個元素為 {{"day": 整數, "title": "當日主題", "content": "• 第一項\\n• 第二項…"}}。
2. **跨天搬移時**，必須列出**所有**內容有變的天（含被清空、變少的天），不要只回當前討論日。
3. 只改某一天時，也請檢查其它天是否仍排了**相同景點**；若有，請在 updated_days 一併改寫，不要留下重複景點。
4. 若只是閒聊、不需改表，"updated_days" 設為 null 或 []。
5. 可選擇性保留 "updated_day" 單一物件，但以 "updated_days" 為準。

只輸出 JSON，不要其它文字。"""
        max_tokens = 2500
    else:
        prompt = f"""你是貼心的旅遊助理。使用者正在規劃「第 {request.day} 天 - {request.day_title}」的行程，目前內容如下：

{request.day_content}

使用者說：「{request.user_message}」

請依下列規則回覆，且**必須**回傳純 JSON，不要 markdown 或其它說明：

1. 若使用者要求**修改、調整、替換**此日行程，請在 JSON 裡同時給出「簡短回覆」與「更新後的該日行程」。
2. 若只是打招呼、問問題、或不需要改行程，只給「簡短回覆」，updated_day 設為 null。

JSON 格式：
{{"reply": "…", "updated_day": {{"day": {request.day}, "title": "…", "content": "• …"}} 或 null}}
只輸出 JSON。"""
        max_tokens = 400

    try:
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
        )
        raw = (resp.choices[0].message.content or "").strip()
        reply = "收到你的想法，會納入參考！"
        updated_day: Optional[UpdatedDay] = None
        updated_days_list: Optional[List[UpdatedDay]] = None
        full_out: Optional[List[DayItinerary]] = None
        rebalance_note: Optional[str] = None

        try:
            json_str = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw).strip()
            obj = json.loads(json_str)
            reply = (obj.get("reply") or reply).strip()

            merged_map: Dict[int, UpdatedDay] = {}
            uds = obj.get("updated_days")
            if isinstance(uds, list):
                for x in uds:
                    if not isinstance(x, dict) or x.get("day") is None:
                        continue
                    dn = int(x["day"])
                    merged_map[dn] = UpdatedDay(
                        day=dn,
                        title=str(x.get("title", "")),
                        content=str(x.get("content", "")),
                    )
            ud_one = obj.get("updated_day")
            if isinstance(ud_one, dict) and ud_one.get("day") is not None:
                dn = int(ud_one["day"])
                if dn not in merged_map:
                    merged_map[dn] = UpdatedDay(
                        day=dn,
                        title=str(ud_one.get("title", request.day_title)),
                        content=str(ud_one.get("content", request.day_content)),
                    )

            if merged_map:
                updated_days_list = [merged_map[k] for k in sorted(merged_map.keys())]
                ud_focus = merged_map.get(request.day)
                updated_day = ud_focus or (updated_days_list[0] if len(updated_days_list) == 1 else None)

            if use_global and request.full_itinerary and updated_days_list:
                by_day: Dict[int, Dict[str, Any]] = {}
                for d in request.full_itinerary:
                    by_day[d.day] = {"day": d.day, "title": d.title, "content": d.content}
                for ud in updated_days_list:
                    by_day[ud.day] = {"day": ud.day, "title": ud.title, "content": ud.content}

                sparse_lines = [
                    day for day in sorted(by_day.keys())
                    if meaningful_line_count(by_day[day]["content"]) < 2
                ]
                updated_nums = {ud.day for ud in updated_days_list}
                dup_replan = days_needing_replan_for_poi_overlap(by_day, updated_nums)
                replan_days = sorted(set(sparse_lines) | set(dup_replan))
                uq = (request.query or "").strip() or "旅行"
                if replan_days:
                    planner = PlannerFreeAgent(api_key=api_key)
                    state = PlanningState(
                        user_query=uq,
                        constraints=_discuss_constraints_from_request(request),
                    )
                    if request.force_skip_flight:
                        state.constraints["skip_flight"] = True
                    snap = [by_day[k] for k in sorted(by_day.keys())]
                    reg = planner.regenerate_sparse_days(state, replan_days, snap)
                    for item in reg:
                        dn = int(item.get("day", 0))
                        if dn <= 0:
                            continue
                        acts = item.get("activities", [])
                        if not isinstance(acts, list):
                            acts = []
                        by_day[dn] = {
                            "day": dn,
                            "title": str(item.get("theme", by_day.get(dn, {}).get("title", ""))),
                            "content": _activities_to_day_content(acts),
                        }
                    parts = []
                    if sparse_lines:
                        parts.append(f"下列天數有效行程不足，已自動補排：{sparse_lines}")
                    if dup_replan:
                        parts.append(
                            f"下列天與剛更新的天數有**相同景點**，已自動重排以免重複：{dup_replan}"
                        )
                    rebalance_note = " ".join(parts) if parts else None

                final_rows = [by_day[k] for k in sorted(by_day.keys())]
                enriched = enrich_itinerary_dicts(final_rows, uq)
                full_out = [
                    DayItinerary(
                        day=int(r["day"]),
                        title=str(r.get("title", "")),
                        content=str(r.get("content", "")),
                        leg_distances=r.get("leg_distances"),
                    )
                    for r in enriched
                ]
        except (json.JSONDecodeError, ValueError, KeyError):
            pass

        return DiscussResponse(
            reply=reply,
            updated_day=updated_day,
            updated_days=updated_days_list,
            itinerary=full_out,
            rebalance_note=rebalance_note,
        )
    except Exception as e:
        return DiscussResponse(reply=f"回覆時發生錯誤：{str(e)}")


@app.post("/api/regenerate_following", response_model=RegenerateFollowingResponse)
async def regenerate_following(request: RegenerateFollowingRequest):
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return RegenerateFollowingResponse(status="error", message="OPENAI_API_KEY 未設定")
    if not request.itinerary:
        return RegenerateFollowingResponse(status="error", message="itinerary 不可為空")
    try:
        planner = PlannerFreeAgent(api_key=api_key)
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
        snap = [{"day": d.day, "title": d.title, "content": d.content} for d in request.itinerary]
        raw = planner.regenerate_following_days(state, request.from_day, snap)
        out_days: List[DayItinerary] = []
        for item in raw:
            acts = item.get("activities", [])
            if not isinstance(acts, list):
                acts = []
            out_days.append(DayItinerary(
                day=int(item.get("day", 0)),
                title=str(item.get("theme", "")),
                content=_activities_to_day_content(acts),
            ))
        _e = enrich_itinerary_dicts(
            [{"day": d.day, "title": d.title, "content": d.content} for d in out_days],
            request.user_query,
        )
        out_days = [
            DayItinerary(
                day=int(r["day"]),
                title=str(r.get("title", "")),
                content=str(r.get("content", "")),
                leg_distances=r.get("leg_distances"),
            )
            for r in _e
        ]
        return RegenerateFollowingResponse(
            status="success",
            updated_days=out_days,
            message=f"已依第 {request.from_day} 天之後，重排 {len(out_days)} 天行程",
        )
    except Exception as e:
        return RegenerateFollowingResponse(status="error", message=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
