"""Manual attraction search service for parking-lot additions."""

import json
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from api.schemas import ManualAttractionRequest, ManualAttractionResponse
from planner.utils import extract_destination_from_query
from tools.search_attractions import search_attractions_v2


# 將 Google Maps 搜尋到的地點資料轉成前端暫存區可使用的 activity 物件。
def manual_activity_from_place(name: str, place: Optional[Dict[str, Any]], *, note: str = "") -> Dict[str, Any]:
    place = place if isinstance(place, dict) else {}
    title = str(place.get("title") or name).strip() or name
    return {
        "text": f"• {title}",
        "title": title,
        "kept": True,
        "source": "manual_google_maps" if place else "manual",
        "manual": True,
        "needs_verification": not bool(place),
        "note": note,
        "address": place.get("address"),
        "rating": place.get("rating"),
        "reviews": place.get("reviews"),
        "phone": place.get("phone"),
        "hours": place.get("hours"),
        "open_state": place.get("open_state"),
        "latitude": place.get("latitude"),
        "longitude": place.get("longitude"),
        "place_id": place.get("place_id"),
        "data_id": place.get("data_id"),
        "data_cid": place.get("data_cid"),
        "thumbnail": place.get("thumbnail"),
        "link": place.get("link"),
        "snippet": place.get("snippet"),
        "category": place.get("category") or "attraction",
    }


# 從 Google Maps 候選結果中挑出最像使用者手動輸入名稱的那一筆。
def pick_manual_attraction_match(name: str, rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not rows:
        return None
    needle = name.replace(" ", "").lower()
    for row in rows:
        title = str(row.get("title") or "").replace(" ", "").lower()
        if needle and (needle in title or title in needle):
            return row
    return rows[0]


# 處理手動新增景點，查詢 metadata 後回傳 activity 與候選清單。
async def manual_attraction_response(request: ManualAttractionRequest) -> ManualAttractionResponse:
    """AI修改：使用者在暫存區手動輸入景點，後端查 Google Maps 補 POI metadata。"""
    name = (request.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="景點名稱不可為空")

    destination = (request.destination or "").strip() or extract_destination_from_query(request.query or "") or ""
    search_query = f"{destination} {name}".strip()
    note = (request.note or "").strip()

    try:
        payload = search_attractions_v2.invoke(
            {
                "queries": [search_query],
                "category": request.category or "attraction",
                "slot_hint": "any",
                "user_intent": f"使用者手動新增景點：{name}",
                "page": 1,
                "enrich_top_n": 3,
            }
        )
        rows = json.loads(payload) if isinstance(payload, str) else payload
        if isinstance(rows, dict) and rows.get("error"):
            activity = manual_activity_from_place(name, None, note=note)
            return ManualAttractionResponse(
                status="fallback",
                found=False,
                message=str(rows.get("error") or "查無 Google Maps 資料，已先加入手動景點。"),
                activity=activity,
                candidates=[],
            )
        candidates = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
        picked = pick_manual_attraction_match(name, candidates)
        activity = manual_activity_from_place(name, picked, note=note)
        return ManualAttractionResponse(
            status="ok",
            found=bool(picked),
            message="已找到 Google Maps 基本資料。" if picked else "查無明確資料，已先加入手動景點。",
            activity=activity,
            candidates=candidates[:5],
        )
    except Exception as exc:
        activity = manual_activity_from_place(name, None, note=note)
        return ManualAttractionResponse(
            status="fallback",
            found=False,
            message=f"景點查詢失敗，已先加入手動景點：{str(exc)}",
            activity=activity,
            candidates=[],
        )
