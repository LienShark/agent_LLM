import argparse
import contextlib
import io
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from api_server import PlanRequest, _build_planning_state
from main import PlannerAgent
from planner.recommendation_rationale import add_recommendation_rationales_for_state


QUERY = (
    "去仙台快閃3天兩夜，想吃拉麵、壽喜燒、日式燒肉，還有好吃的甜點、牛舌。"
    "另外我很喜歡電玩，希望有可以好逛的地方。最後我喜歡寶可夢，也希望有地方能去朝聖。"
)


class Tee(io.StringIO):
    pass


def serialise(obj: Any) -> Any:
    try:
        json.dumps(obj, ensure_ascii=False)
        return obj
    except TypeError:
        if hasattr(obj, "model_dump"):
            return obj.model_dump()
        if isinstance(obj, dict):
            return {str(k): serialise(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [serialise(v) for v in obj]
        return str(obj)


def slim_poi(item: dict) -> dict:
    keys = [
        "candidate_id",
        "title",
        "type",
        "category",
        "slot_hint",
        "rating",
        "reviews",
        "address",
        "source_query",
        "user_intent",
        "latitude",
        "longitude",
        "place_id",
    ]
    return {k: item.get(k) for k in keys if item.get(k) not in (None, "", [])}


def slim_exec(item: dict) -> dict:
    result = item.get("result")
    if isinstance(result, list):
        sample = result[:5]
        count = len(result)
    else:
        sample = result
        count = None
    return {
        "tool": item.get("tool"),
        "params": item.get("params"),
        "result_count": count,
        "sample": sample,
        "error": item.get("error"),
    }


def slim_activity(activity: dict) -> dict:
    keys = [
        "start",
        "end",
        "title",
        "type",
        "candidate_id",
        "reason",
        "review_summary",
        "address",
        "rating",
        "reviews",
    ]
    out = {k: activity.get(k) for k in keys if activity.get(k) not in (None, "", [])}
    alternatives = activity.get("alternatives") or []
    if alternatives:
        out["alternatives"] = [slim_poi(item) for item in alternatives[:3]]
    rationale = activity.get("rationale") or {}
    if rationale:
        out["rationale"] = {
            k: rationale.get(k)
            for k in [
                "intro",
                "why_recommended",
                "transport_reason",
                "review_reason",
                "alternatives_summary",
                "pros",
                "cons",
            ]
            if rationale.get(k)
        }
    if activity.get("next_route_leg"):
        out["next_route_leg"] = activity.get("next_route_leg")
    return out


def creative_days(plan: dict) -> list[dict]:
    days = []
    for day in plan.get("itinerary") or []:
        timetable = day.get("timetable") or {}
        days.append(
            {
                "day": day.get("day"),
                "theme": day.get("theme") or day.get("title"),
                "activities": [slim_activity(a) for a in timetable.get("activities") or []],
                "route_legs": timetable.get("route_legs") or [],
            }
        )
    return days


def md_json(obj: Any) -> str:
    return "```json\n" + json.dumps(serialise(obj), ensure_ascii=False, indent=2) + "\n```"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="/Users/xuchengyan/travel_agent/outputs/sendai_flow_trace/final_balanced_run")
    args = parser.parse_args()

    load_dotenv("/Users/xuchengyan/travel_agent/.env")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_log = out_dir / "sendai_raw_stdout.log"
    full_json = out_dir / "sendai_flow_trace_full.json"
    compact_json = out_dir / "sendai_flow_trace_compact.json"
    report_md = out_dir / "sendai_flow_report.md"

    trace = {
        "run_meta": {
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "query": QUERY,
            "options": {
                "trip_scope": "international",
                "need_hotel": False,
                "force_skip_flight": True,
                "transport_pref": "public",
                "pace": "normal",
                "use_peer_memory": False,
            },
            "note": "本次為展示資料流，關閉航班與住宿，專注在搜尋主題、POI 候選池、timetable、slot filling、rationale。",
        },
        "stages": [],
    }
    compact = {"run_meta": trace["run_meta"], "stages": []}

    def add_stage(name: str, purpose: str, full_data: Any, compact_data: Any = None, observation: str = "") -> None:
        trace["stages"].append(
            {
                "name": name,
                "purpose": purpose,
                "observation": observation,
                "data": serialise(full_data),
            }
        )
        compact["stages"].append(
            {
                "name": name,
                "purpose": purpose,
                "observation": observation,
                "data": serialise(compact_data if compact_data is not None else full_data),
            }
        )

    buf = Tee()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        print("=== Sendai flow trace started ===")
        print("QUERY:", QUERY)
        req = PlanRequest(
            query=QUERY,
            trip_scope="international",
            need_hotel=False,
            force_skip_flight=True,
            transport_pref="public",
            pace="normal",
            use_peer_memory=False,
        )
        agent = PlannerAgent(api_key=os.environ["OPENAI_API_KEY"])
        state = _build_planning_state(req, QUERY)

        add_stage("0. User Query", "原始自然語言輸入，包含目的地、天數、美食偏好、電玩與寶可夢朝聖需求。", {"query": QUERY})
        add_stage("1. Preference / Constraint Parser", "把使用者 query 轉成後續模組可讀的初始限制。", dict(state.constraints), observation="destination 需解析為「仙台」。")

        state = agent.generate_initial_plan(state)
        add_stage(
            "2. Planner Agent + Search Topic Expansion",
            "Planner 先產生工具計畫；Search Topic Expansion 將模糊/多重興趣展開成 Google Maps 查詢主題。",
            {"tool_plan": state.current_plan, "search_topics": state.constraints.get("search_topics")},
            observation="搜尋主題應涵蓋拉麵、壽喜燒、燒肉、牛舌、甜點、電玩與寶可夢。",
        )

        state = agent.execute_plan(state)
        add_stage("3. Tool Executor / Google Maps POI", "依 search_attractions_v2 計畫呼叫 Google Maps，取得真實 POI 候選資料。", state.execution_history, [slim_exec(x) for x in state.execution_history])

        state = agent.find_best_option(state)
        add_stage("4. Selection v2", "本次示範關閉航班/住宿，所以只建立不含航班住宿的 base option，讓後續 timetable 接上。", state.final_itinerary, {k: state.final_itinerary.get(k) for k in ["date_range", "total_cost", "cost_breakdown", "selection_trace", "schema_version"]})

        state = agent.build_timetable_skeleton(state)
        skeletons = state.constraints.get("timetable_skeleton") or []
        add_stage(
            "5. Time Table Skeleton",
            "建立 3 天可用時間格，usable=false 的格子不可被 slot filler 排入活動。",
            skeletons,
            [
                {
                    "day": x.get("day"),
                    "usable_blocks": sum(1 for b in x.get("time_blocks", []) if b.get("usable")),
                    "sample_blocks": x.get("time_blocks", [])[:6],
                }
                for x in skeletons
            ],
        )

        state = agent.fill_timetable_slots(state)
        candidates = state.constraints.get("candidate_pool") or []
        creative = state.final_itinerary.get("creative_plan") or {}
        add_stage(
            "6. Candidate Pool",
            "把 Google Maps 回來的 POI 統一轉成 candidate_pool，後續 slot filler 只能從這裡挑景點/餐廳。",
            candidates,
            {
                "candidate_count": len(candidates),
                "candidate_pool_limit": (state.constraints.get("slot_filling_meta") or {}).get("candidate_pool_limit"),
                "samples": [slim_poi(x) for x in candidates[:40]],
            },
            observation="候選池使用 round-robin 保持不同搜尋意圖的多樣性，避免被單一主題塞滿。",
        )
        add_stage(
            "7. Slot Filling Output",
            "LLM 在 timetable 中填入 candidate_id、明確起訖時間與 reason。",
            creative,
            {
                "title": creative.get("title"),
                "summary": creative.get("summary"),
                "tips": creative.get("tips"),
                "warnings": creative.get("warnings") or creative.get("slot_filling_warnings"),
                "days": creative_days(creative),
            },
        )

        state = add_recommendation_rationales_for_state(agent, state)
        creative = state.final_itinerary.get("creative_plan") or {}
        add_stage(
            "8. Rationale Agent",
            "把排程結果轉成使用者看得懂的介紹、安排理由、評論參考、替代方案摘要。",
            creative,
            {"title": creative.get("title"), "summary": creative.get("summary"), "days": creative_days(creative)},
        )
        print("=== Sendai flow trace finished ===")

    raw_log.write_text(buf.getvalue(), encoding="utf-8")
    full_json.write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf-8")
    compact_json.write_text(json.dumps(compact, ensure_ascii=False, indent=2), encoding="utf-8")

    stages = compact["stages"]
    topics = ((stages[2]["data"].get("search_topics") or {}).get("topics") or [])
    execs = stages[3]["data"]
    candidate_data = stages[6]["data"]
    slot_data = stages[7]["data"]
    activities = [a for d in slot_data.get("days") or [] for a in d.get("activities") or []]

    report = [
        "# 仙台 3 天 2 夜資料流 Trace 報告",
        "",
        "## 測試目的",
        "用同一個使用者 query 逐層觀察系統如何把自然語言需求轉成搜尋主題、真實 POI、候選池、時間表行程與推薦理由。",
        "",
        "## 使用者輸入",
        f"> {QUERY}",
        "",
        "## 本次設定",
        md_json(trace["run_meta"]["options"]),
        "",
        "## 執行摘要",
        f"- Search topics: {len(topics)}",
        f"- Google Maps tool calls: {len(execs)}",
        f"- Candidate pool: {candidate_data.get('candidate_count')} / limit {candidate_data.get('candidate_pool_limit')}",
        f"- Scheduled activities: {len(activities)}",
        f"- Output files: `{raw_log.name}`, `{full_json.name}`, `{compact_json.name}`",
        "",
        "## 每層資料流",
    ]
    for stage in stages:
        report.append(f"\n### {stage['name']}")
        report.append(f"**模組目的：** {stage['purpose']}")
        if stage.get("observation"):
            report.append(f"\n**觀察：** {stage['observation']}")
        report.append("\n**整理後資料：**")
        report.append(md_json(stage["data"]))
    report.extend(["", "## Raw Log 與完整資料", f"- Raw stdout/stderr log: `{raw_log}`", f"- Full JSON trace: `{full_json}`", f"- Compact JSON trace: `{compact_json}`"])
    report_md.write_text("\n".join(report), encoding="utf-8")

    print(
        json.dumps(
            {
                "raw_log": str(raw_log),
                "full_json": str(full_json),
                "compact_json": str(compact_json),
                "report_md": str(report_md),
                "metrics": {
                    "topic_count": len(topics),
                    "tool_call_count": len(execs),
                    "candidate_count": candidate_data.get("candidate_count"),
                    "scheduled_activity_count": len(activities),
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
