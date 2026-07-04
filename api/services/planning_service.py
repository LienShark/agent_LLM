"""Initial trip planning service for `/api/plan`."""

import asyncio
import json
import os
from typing import Any, Dict, List

from api.schemas import DayItinerary, PlanRequest, PlanResponse
from api_itinerary_enrich import enrich_itinerary_dicts
from main import PlannerAgent, PlanningState
from persistence.user_travel_db import build_peer_hints_for_planning, record_travel_memory
from planner.recommendation_rationale import add_recommendation_rationales_for_state
from planner.route_legs import format_route_legs_summary
from planner.utils import extract_destination_from_query, looks_like_domestic_taiwan_trip
from tools.booking_links import enrich_plan_payload_booking_urls
from tools.planning_resilience import (
    classify_planning_exception,
    compose_error_response_message,
    maybe_rewrite_query_with_mini,
    should_retry_final_itinerary_error,
    static_query_relaxation_suffix,
)
from stateful_trip_demo.backend.agents import run_stateful_demo_pipeline

EXTERNAL_QUOTA_ERROR_HINTS = (
    "run out of searches",
    "out of searches",
    "quota",
    "billing",
    "insufficient_quota",
)


# 將初始規劃 request 轉成後端內部使用的偏好 dict。
def pref_dict_from_plan_request(request: PlanRequest) -> Dict[str, Any]:
    inferred_domestic = looks_like_domestic_taiwan_trip(request.query)
    trip_scope = "domestic" if inferred_domestic else request.trip_scope
    return {
        "destination": extract_destination_from_query(request.query),
        "trip_scope": trip_scope,
        "need_hotel": request.need_hotel,
        "transport_pref": request.transport_pref,
        "pace": request.pace,
        "dietary_notes": (request.dietary_notes or "").strip(),
        "travel_with_kids": request.travel_with_kids,
        "travel_with_seniors": request.travel_with_seniors,
        "wake_style": request.wake_style,
        "usable_start": request.usable_start,
        "usable_end": request.usable_end,
    }


# 依使用者需求與偏好建立 PlannerAgent 要讀寫的 PlanningState。
def build_planning_state(request: PlanRequest, effective_query: str) -> PlanningState:
    pref_for_db = pref_dict_from_plan_request(request)
    state = PlanningState(
        user_query=effective_query.strip(),
        constraints=dict(pref_for_db),
    )
    # 先行程、後住宿：在行程尚未定稿前，避免把飯店名稱寫進每日活動文案
    if request.need_hotel:
        state.constraints["defer_lodging"] = True
    if request.force_skip_flight or state.constraints.get("trip_scope") == "domestic":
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
    return state


# 從 timetable route_legs 中整理每一天的動線距離摘要。
def route_summary_by_day(timetables: List[Dict[str, Any]]) -> Dict[int, str]:
    summaries: Dict[int, str] = {}
    for timetable in timetables or []:
        if not isinstance(timetable, dict):
            continue
        day = timetable.get("day")
        try:
            day_num = int(day)
        except (TypeError, ValueError):
            continue
        summary = format_route_legs_summary(timetable.get("route_legs") or [])
        if summary:
            summaries[day_num] = summary
    return summaries

#for check state only for me in develop
def print_state_checkpoint(label: str, state: PlanningState) -> None:
    print(f"\n========== {label} ==========")
    print("user_query:", state.user_query)
    print("========== constraints ==========")
    print("current_plan:", state.current_plan)
    print("========== execution_history ==========")
    print("execution_history_count:", len(state.execution_history))
    # print("========== search_results ==========")
    # print("search_results_keys:", list(state.search_results.keys()))
    print("========== final_itinerary ==========")
    print("final_itinerary_keys:", list(state.final_itinerary.keys()))
    print("========== constraints ==========")
    print("constraints:", json.dumps(state.constraints, ensure_ascii=False, indent=2, default=str))
    # print("當前計劃:" , state.daily_plans)
    print("================================\n", flush=True)

def attach_stateful_seed(state: PlanningState) -> PlanningState:
    if state.constraints.get("stateful_seed_itinerary"):
        return state
    try:
        demo_state = run_stateful_demo_pipeline(
            state.user_query,
            auto_repair=True,
        )
    except Exception as exc:
        state.constraints.setdefault("stateful_seed_warnings", []).append(str(exc))
        return state

    # state.constraints["stateful_seed_itinerary"] = demo_state.draft_itinerary
    state.constraints["stateful_trip_brief"] = demo_state.trip_brief
    state.constraints["stateful_research_context"] = demo_state.research_context
    state.constraints["stateful_review"] = demo_state.review
    state.constraints["stateful_seed_itinerary"] = (
        demo_state.final_itinerary or demo_state.draft_itinerary
    )
    
    return state


def run_timetable_slot_filling(planner: PlannerAgent, state: PlanningState) -> PlanningState:
    version = str(os.getenv("TIMETABLE_SLOT_FILLING_VERSION", "v2")).strip().lower()
    if version == "v1":
        state = planner.build_timetable_skeleton(state)
        print_state_checkpoint("after build_timetable_skeleton", state)
        state = planner.fill_timetable_slots(state)
        print_state_checkpoint("after fill_timetable_slots", state)
        return state

    state = planner.build_timetable_skeleton_v2(state)
    print_state_checkpoint("after build_timetable_skeleton_v2", state)

    state = planner.fill_timetable_slots_v2(state)
    print_state_checkpoint("after fill_timetable_slots_v2", state)

    if "creative_plan" in (state.final_itinerary or {}):
        return state

    state.constraints.setdefault("slot_filling_warnings", []).append(
        {
            "reason": "slot_filling_v2_fallback_to_v1",
            "message": "V2 未產生可用 creative_plan，改用原本 V1 slot filling。",
        }
    )
    state = planner.build_timetable_skeleton(state)
    print_state_checkpoint("after build_timetable_skeleton_v1_fallback", state)
    state = planner.fill_timetable_slots(state)
    print_state_checkpoint("after fill_timetable_slots_v1_fallback", state)
    return state


# 依序執行 PlannerAgent 的初版規劃、工具搜尋、選擇、排時段與推薦理由流程。
def run_planner_sync(planner: PlannerAgent, state: PlanningState) -> PlanningState:
    state = attach_stateful_seed(state)
    # print_state_checkpoint("after attach_stateful_seed", state)

    state = planner.generate_initial_plan(state)
    # print_state_checkpoint("after generate_initial_plan", state)

    state = planner.execute_plan(state)
    # print_state_checkpoint("after execute_plan", state)

    state = planner.find_best_option(state)
    # print_state_checkpoint("after find_best_option", state)

    state = run_timetable_slot_filling(planner, state)
    print_state_checkpoint("after run_timetable_slot_filling", state)
    from pathlib import Path

    
    if "creative_plan" not in state.final_itinerary:
        state = planner.optimize_itinerary(state)
    if "creative_plan" in state.final_itinerary:
        state = add_recommendation_rationales_for_state(planner, state)

    Path("debug_final_itinerary.json").write_text(
        json.dumps(state.final_itinerary, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return state


# 判斷工具執行紀錄中是否已有外部搜尋或 AI 額度用盡訊號。
def has_external_quota_error(state: PlanningState) -> bool:
    history = getattr(state, "execution_history", None) or []
    try:
        raw = json.dumps(history, ensure_ascii=False).lower()
    except (TypeError, ValueError):
        raw = str(history).lower()
    return any(hint in raw for hint in EXTERNAL_QUOTA_ERROR_HINTS)


# 處理 `/api/plan` 的完整初版行程生成流程，包含重試與回應組裝。
async def plan_trip_response(request: PlanRequest) -> PlanResponse:
    """執行與 main.py 相同的完整規劃流程；含自動重試、友善錯誤與訂票連結。"""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return PlanResponse(
            status="error", progress=0, itinerary=[],
            message="OPENAI_API_KEY 未設定",
        )

    max_att = max(1, int(os.getenv("PLAN_MAX_ATTEMPTS", "4")))
    base_query = (request.query or "").strip()
    if not base_query:
        return PlanResponse(
            status="error", progress=0, itinerary=[],
            message="請輸入旅遊需求後再送出。",
        )

    # pref_for_db = pref_dict_from_plan_request(request) 融合資料庫先拿掉
    effective_query = base_query

    for attempt in range(1, max_att + 1):
        planner = PlannerAgent(api_key=api_key)
        state = build_planning_state(request, effective_query)

        try:
            state = await asyncio.to_thread(run_planner_sync, planner, state)
        except Exception as exc:
            info = classify_planning_exception(exc)
            if not info["should_retry"] or attempt >= max_att:
                return PlanResponse(
                    status="error",
                    progress=0,
                    itinerary=[],
                    message=compose_error_response_message(info["user_message"], True),
                )
            await asyncio.sleep(float(info.get("sleep_seconds") or 1))
            hint = str(exc)
            if info.get("allow_llm_rewrite"):
                rewritten = maybe_rewrite_query_with_mini(api_key, base_query, hint)
                effective_query = rewritten or (base_query + static_query_relaxation_suffix(attempt))
            else:
                effective_query = base_query + static_query_relaxation_suffix(attempt)
            continue

        final = state.final_itinerary
        if "error" in final:
            err_msg = final.get("error", "規劃失敗")
            if has_external_quota_error(state):
                return PlanResponse(
                    status="error",
                    progress=0,
                    itinerary=[],
                    message=compose_error_response_message(
                        "外部搜尋或 AI 服務額度已用完，已停止自動重試，避免等待過久。請補充搜尋 API 額度，或先改用「不查機票／不查飯店」產生行程草稿。",
                        True,
                    ),
                )
            if "找不到有效的航班和飯店組合" in err_msg:
                err_msg += (
                    " 常見原因：(1) 搜尋 API 暫無該日期或航線報價；"
                    "(2) 目的地請用明確城市名（例如「釜山」勿只寫「韓國」）；(3) 若只需景點，請在「住宿」選「不查飯店」；"
                    "(4) 日期請寫未來且具體（例：2026-05-10）。"
                )
            if not should_retry_final_itinerary_error(err_msg) or attempt >= max_att:
                return PlanResponse(
                    status="error",
                    progress=0,
                    itinerary=[],
                    message=compose_error_response_message(err_msg, True),
                )
            await asyncio.sleep(min(8.0, 1.2 * attempt))
            rewritten = maybe_rewrite_query_with_mini(api_key, base_query, err_msg)
            effective_query = rewritten or (base_query + static_query_relaxation_suffix(attempt))
            continue

        itinerary_list: List[DayItinerary] = []
        timetables: List[Dict[str, Any]] = []
        raw_slot_warnings = state.constraints.get("slot_filling_warnings")
        slot_filling_warnings: List[Any] = raw_slot_warnings if isinstance(raw_slot_warnings, list) else []
        stateful_seed_alignment = state.constraints.get("stateful_seed_alignment")
        if "creative_plan" in final:
            creative = final.get("creative_plan", {})
            if isinstance(creative.get("slot_filling_warnings"), list):
                slot_filling_warnings = creative["slot_filling_warnings"]
            if isinstance(creative.get("stateful_seed_alignment"), dict):
                stateful_seed_alignment = creative["stateful_seed_alignment"]
            for item in creative.get("itinerary", []):
                activities = item.get("activities", [])
                content = "\n".join(f"• {a}" for a in activities) if isinstance(activities, list) else str(activities)
                if isinstance(item.get("timetable"), dict):
                    timetables.append(item["timetable"])
                itinerary_list.append(
                    DayItinerary(
                        day=item.get("day", 0),
                        title=item.get("theme", ""),
                        content=content,
                    )
                )
        if itinerary_list:
            rows = [{"day": d.day, "title": d.title, "content": d.content} for d in itinerary_list]
            route_summaries = route_summary_by_day(timetables)
            itinerary_list = [
                DayItinerary(
                    day=int(row["day"]),
                    title=str(row.get("title", "")),
                    content=str(row.get("content", "")),
                    leg_distances=route_summaries.get(int(row["day"])) or row.get("leg_distances"),
                )
                for row in enrich_itinerary_dicts(rows, request.query)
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
        
        #補上訂票網站
        enrich_plan_payload_booking_urls(
            final,
            request.query,
            final.get("flight_options"),
            final.get("hotel_options"),
            execution_history=getattr(state, "execution_history", None),
        )
        # 先行程、後住宿：/api/plan 階段僅回傳草案，不在此時鎖定住宿
        final["lodging_mode"] = "draft" if request.need_hotel else "no_hotel"
        final["hotel_segments"] = []
        final["lodging_summary"] = (
            "行程草案已建立；請在行程定稿後再規劃住宿。"
            if request.need_hotel
            else "未包含住宿"
        )
        if request.need_hotel:
            final["hotel"] = None
            final["hotel_options"] = []

        extra = f"（第 {attempt} 次嘗試成功）" if attempt > 1 else "行程規劃完成"
        return PlanResponse(
            status="success",
            progress=100,
            itinerary=itinerary_list,
            timetables=timetables or None,
            slot_filling_warnings=slot_filling_warnings or None,
            stateful_seed_alignment=stateful_seed_alignment if isinstance(stateful_seed_alignment, dict) else None,
            flight=final.get("flight"),
            outbound_flight=final.get("outbound_flight"),
            return_flight=final.get("return_flight"),
            flight_options=final.get("flight_options"),
            return_flight_options=final.get("return_flight_options"),
            selected_transport=final.get("selected_transport"),
            selection_trace=final.get("selection_trace"),
            hotel=final.get("hotel"),
            hotel_options=final.get("hotel_options"),
            lodging_mode=final.get("lodging_mode"),
            hotel_segments=final.get("hotel_segments"),
            lodging_summary=final.get("lodging_summary"),
            total_cost=final.get("total_cost"),
            date_range=final.get("date_range"),
            cost_breakdown=final.get("cost_breakdown"),
            message=extra,
            trip_scope=state.constraints.get("trip_scope", request.trip_scope),
            skip_flight=skip_flight,
            skip_hotel=skip_hotel,
        )

    return PlanResponse(
        status="error",
        progress=0,
        itinerary=[],
        message=compose_error_response_message(
            "已多次自動重試仍無法完成規劃。請稍後再試，或改用較短天數／明確城市與日期。",
            True,
        ),
    )
