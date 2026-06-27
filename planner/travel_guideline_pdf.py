import io
import os
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List

os.environ.setdefault("MPLCONFIGDIR", "/private/tmp/matplotlib")

import matplotlib

matplotlib.use("Agg")
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.font_manager import FontProperties
import matplotlib.pyplot as plt


_FONT_CANDIDATES = [
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
]


def _font() -> FontProperties:
    for path in _FONT_CANDIDATES:
        if Path(path).exists():
            return FontProperties(fname=path)
    return FontProperties()


def _as_text(value: Any) -> str:
    return str(value or "").strip()


def _wrap(text: str, width: int = 46) -> List[str]:
    text = _as_text(text)
    if not text:
        return []
    lines: List[str] = []
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        lines.extend(textwrap.wrap(raw, width=width, replace_whitespace=False) or [raw])
    return lines


def _activities_for_day(plan_payload: Dict[str, Any], day_num: int) -> List[Dict[str, Any]]:
    timetables = plan_payload.get("timetables") if isinstance(plan_payload.get("timetables"), list) else []
    for timetable in timetables:
        if isinstance(timetable, dict) and int(timetable.get("day") or 0) == int(day_num):
            return [a for a in timetable.get("activities") or [] if isinstance(a, dict)]
    return []


def _route_lines(activity: Dict[str, Any]) -> List[str]:
    leg = activity.get("next_route_leg")
    if not isinstance(leg, dict) or not leg.get("ok"):
        return []
    return [
        f"交通：到下一站「{leg.get('to')}」約 {leg.get('distance_km')} km，預估 {leg.get('duration_min')} 分鐘。"
    ]


def _rationale_lines(activity: Dict[str, Any]) -> List[str]:
    rationale = activity.get("rationale") if isinstance(activity.get("rationale"), dict) else {}
    lines: List[str] = []
    for key, label in (
        ("intro", "介紹"),
        ("why_recommended", "安排原因"),
        ("review_reason", "評論參考"),
        ("alternatives_summary", "可替代方案"),
    ):
        value = _as_text(rationale.get(key))
        if value:
            lines.append(f"{label}：{value}")
    if not lines and activity.get("reason"):
        lines.append(f"安排原因：{activity.get('reason')}")
    return lines


def _draw_text_page(pdf: PdfPages, title: str, sections: Iterable[tuple[str, List[str]]], fp: FontProperties) -> None:
    fig = plt.figure(figsize=(8.27, 11.69))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")
    y = 0.95
    ax.text(0.08, y, title, fontproperties=fp, fontsize=22, weight="bold", color="#27364a")
    y -= 0.045
    ax.plot([0.08, 0.92], [y, y], color="#6d7ff2", linewidth=2)
    y -= 0.035

    for heading, lines in sections:
        if y < 0.12:
            pdf.savefig(fig, bbox_inches="tight")
            plt.close(fig)
            fig = plt.figure(figsize=(8.27, 11.69))
            ax = fig.add_axes([0, 0, 1, 1])
            ax.axis("off")
            y = 0.95
        ax.text(0.08, y, heading, fontproperties=fp, fontsize=14, weight="bold", color="#344054")
        y -= 0.024
        for line in lines:
            for wrapped in _wrap(line, width=50):
                if y < 0.08:
                    pdf.savefig(fig, bbox_inches="tight")
                    plt.close(fig)
                    fig = plt.figure(figsize=(8.27, 11.69))
                    ax = fig.add_axes([0, 0, 1, 1])
                    ax.axis("off")
                    y = 0.95
                ax.text(0.1, y, wrapped, fontproperties=fp, fontsize=10.5, color="#475467")
                y -= 0.019
        y -= 0.018

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def build_travel_guideline_pdf(plan_payload: Dict[str, Any], *, user_query: str = "") -> bytes:
    fp = _font()
    buffer = io.BytesIO()
    with PdfPages(buffer) as pdf:
        title = "AI Travel Guideline"
        if user_query:
            title = "你的旅遊計畫指南"

        overview = [
            ("旅程需求", _wrap(user_query or "未提供原始需求", 54)),
            (
                "摘要",
                [
                    f"日期：{plan_payload.get('date_range') or '未提供'}",
                    f"預估費用：{plan_payload.get('total_cost') if plan_payload.get('total_cost') is not None else '未提供'}",
                    f"費用拆解：{plan_payload.get('cost_breakdown') or '未提供'}",
                    f"產生時間：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
                ],
            ),
        ]
        if isinstance(plan_payload.get("selected_transport"), dict):
            overview.append(("交通方案", _wrap(plan_payload["selected_transport"].get("summary") or "", 54)))
        _draw_text_page(pdf, title, overview, fp)

        for day in plan_payload.get("itinerary") or []:
            if not isinstance(day, dict):
                continue
            day_num = int(day.get("day") or 0)
            sections: List[tuple[str, List[str]]] = []
            structured_activities = _activities_for_day(plan_payload, day_num)
            if structured_activities:
                for activity in structured_activities:
                    time_label = f"{activity.get('start') or ''}-{activity.get('end') or ''}".strip("-")
                    heading = f"{time_label} {activity.get('title') or '活動'}"
                    lines = _rationale_lines(activity) + _route_lines(activity)
                    if not lines:
                        lines = [activity.get("title") or "活動"]
                    sections.append((heading, lines))
            else:
                content = _as_text(day.get("content"))
                lines = [line.strip("• ").strip() for line in content.splitlines() if line.strip()]
                sections.append(("行程內容", lines))
            if day.get("leg_distances"):
                sections.append(("交通距離摘要", _wrap(str(day.get("leg_distances")), 54)))
            _draw_text_page(pdf, f"Day {day_num} - {day.get('title') or ''}", sections, fp)

        tips = []
        if plan_payload.get("lodging_summary"):
            tips.append(f"住宿：{plan_payload.get('lodging_summary')}")
        tips.append("提醒：營業時間、天氣、交通班次仍建議出發前再次確認。")
        tips.append("這份 PDF 根據目前 AI 行程草案產生，可作為討論與保存版本。")
        _draw_text_page(pdf, "出發前提醒", [("Checklist", tips)], fp)

    buffer.seek(0)
    return buffer.read()
