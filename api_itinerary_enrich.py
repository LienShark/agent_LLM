"""行程距離摘要與 discuss 合併輔助（api_server / api_server_free 共用）"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Set
from urllib.parse import quote_plus

from main import PlannerAgent
from tools.poi_distance import summarize_day_legs


def poi_title_set_from_content(content: str) -> Set[str]:
    """從當日行程文字抽出景點／地點標題（與子 Agent 相同規則），供跨日去重。"""
    out: Set[str] = set()
    for line in (content or "").split("\n"):
        s = line.strip()
        if not s:
            continue
        t = PlannerAgent._extract_title_from_activity(s)
        if t and len(t) > 1:
            out.add(t)
    return out


def days_needing_replan_for_poi_overlap(
    by_day: Dict[int, Dict[str, Any]],
    updated_day_nums: Set[int],
) -> List[int]:
    """
    LLM 只改部分天數時，若其他天仍含「更新後」已出現過的景點，列為需重排（含第一天與之後任一天）。
    """
    fresh: Set[str] = set()
    for dn in updated_day_nums:
        rec = by_day.get(dn)
        if not rec:
            continue
        fresh |= poi_title_set_from_content(str(rec.get("content", "")))
    if not fresh:
        return []
    conflicts: List[int] = []
    for dn in sorted(by_day.keys()):
        if dn in updated_day_nums:
            continue
        old_titles = poi_title_set_from_content(str(by_day[dn].get("content", "")))
        if old_titles & fresh:
            conflicts.append(dn)
    return conflicts


def meaningful_line_count(content: str) -> int:
    n = 0
    for line in (content or "").split("\n"):
        s = line.strip()
        if len(s) >= 2:
            n += 1
    return n


def format_day_leg_distances_text(content: str, user_query: str) -> Optional[str]:
    # 預設關閉距離估算，避免 geocode/OSRM 造成高延遲
    if str(os.getenv("ENABLE_DISTANCE_CALC", "0")).strip().lower() not in ("1", "true", "yes", "on"):
        return None
    city = PlannerAgent._extract_destination_from_query(user_query or "")
    titles: List[str] = []
    for line in (content or "").split("\n"):
        s = line.strip()
        if not s:
            continue
        t = PlannerAgent._extract_title_from_activity(s)
        if t and len(t) > 1:
            titles.append(t)
    if len(titles) < 2:
        return None
    legs = summarize_day_legs(titles[:8], city)
    lines: List[str] = []
    for leg in legs:
        if not leg.get("ok"):
            err = (leg.get("error") or "").strip()
            fa = quote_plus(str(leg.get("from") or ""))
            tb = quote_plus(str(leg.get("to") or ""))
            maps = f"https://www.google.com/maps/dir/?api=1&origin={fa}&destination={tb}&travelmode=driving"
            lines.append(
                f"「{leg.get('from')}」→「{leg.get('to')}」：無法自動估算距離"
                + (f"（{err}）" if err else "")
                + f"\n   → Google 地圖路線：{maps}"
            )
            continue
        km = leg.get("distance_km")
        dm = leg.get("duration_min")
        method = leg.get("method", "")
        seg = f"「{leg.get('from')}」→「{leg.get('to')}」：約 {km} km"
        if dm is not None:
            seg += f"，車程約 {dm} 分鐘"
        if method:
            seg += f"（{method}）"
        lines.append(seg)
    if not lines:
        return None
    return "\n".join(lines) + "\n※ 距離來自 OSRM 或直線估算，實際路況請以地圖／大眾運輸為準。"


def enrich_itinerary_dicts(rows: List[Dict[str, Any]], user_query: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for r in rows:
        leg = format_day_leg_distances_text(str(r.get("content", "")), user_query)
        item = {**r, "leg_distances": leg}
        out.append(item)
    return out
