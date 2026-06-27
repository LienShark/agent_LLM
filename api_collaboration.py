from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from collaboration.trip_room_store import (
    add_candidate,
    add_feedback,
    create_room,
    get_room,
    get_room_raw,
    join_room,
    public_room,
    set_vote,
    update_shared_parking_lot,
    update_shared_plan,
    verify_room_password,
)
from planner.utils import extract_destination_from_query
from tools.search_attractions import search_attractions_v2


router = APIRouter(prefix="/api/collab", tags=["collaboration"])


class CreateRoomRequest(BaseModel):
    title: str = "共同旅遊規劃"
    query: str = ""
    current_plan: Dict[str, Any]
    shared_parking_lot: List[Dict[str, Any]] = Field(default_factory=list)
    owner_name: str = "房主"
    password: str = ""


class JoinRoomRequest(BaseModel):
    display_name: str
    password: str = ""


class VoteRequest(BaseModel):
    participant_id: str
    poi_id: str
    vote_value: str = Field(default="neutral", description="want | neutral | avoid")
    note: str = ""


class FeedbackRequest(BaseModel):
    participant_id: str
    note: str


class AddCandidateRequest(BaseModel):
    participant_id: str
    name: str
    destination: str = ""
    query: str = ""
    category: str = "attraction"
    note: str = ""


class SyncPlanRequest(BaseModel):
    participant_id: str
    current_plan: Dict[str, Any]
    change_note: str = ""
    base_plan_version: Optional[int] = None


class SyncParkingLotRequest(BaseModel):
    participant_id: str
    shared_parking_lot: List[Dict[str, Any]] = Field(default_factory=list)
    change_note: str = ""
    base_parking_version: Optional[int] = None


def _activity_from_place(name: str, place: Optional[Dict[str, Any]], *, note: str = "") -> Dict[str, Any]:
    place = place if isinstance(place, dict) else {}
    title = str(place.get("title") or name).strip() or name
    return {
        "text": f"• {title}",
        "title": title,
        "kept": True,
        "source": "shared_candidate_google_maps" if place else "shared_candidate_manual",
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


def _pick_candidate_match(name: str, rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not rows:
        return None
    needle = name.replace(" ", "").lower()
    for row in rows:
        title = str(row.get("title") or "").replace(" ", "").lower()
        if needle and (needle in title or title in needle):
            return row
    return rows[0]


def _resolve_candidate_place(request: AddCandidateRequest, room: Dict[str, Any]) -> tuple[Dict[str, Any], List[Dict[str, Any]], str]:
    name = (request.name or "").strip()
    destination = (
        (request.destination or "").strip()
        or extract_destination_from_query(request.query or "")
        or extract_destination_from_query(room.get("query") or "")
        or ""
    )
    search_query = f"{destination} {name}".strip()

    try:
        payload = search_attractions_v2.invoke(
            {
                "queries": [search_query],
                "category": request.category or "attraction",
                "slot_hint": "any",
                "user_intent": f"旅伴新增候選景點：{name}",
                "page": 1,
                "enrich_top_n": 3,
            }
        )
        rows = json.loads(payload) if isinstance(payload, str) else payload
        if isinstance(rows, dict) and rows.get("error"):
            return _activity_from_place(name, None, note=request.note), [], str(rows.get("error") or "")
        candidates = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        picked = _pick_candidate_match(name, candidates)
        message = "已找到 Google Maps 基本資料。" if picked else "查無明確地圖資料，先以手動候選加入。"
        return _activity_from_place(name, picked, note=request.note), candidates[:5], message
    except Exception as e:
        return _activity_from_place(name, None, note=request.note), [], f"景點查詢失敗，先以手動候選加入：{e}"


@router.post("/rooms")
async def create_collaboration_room(request: CreateRoomRequest):
    if not isinstance(request.current_plan, dict) or not request.current_plan.get("itinerary"):
        raise HTTPException(status_code=400, detail="current_plan 必須包含 itinerary")
    return create_room(
        title=request.title,
        query=request.query,
        current_plan=request.current_plan,
        owner_name=request.owner_name,
        password=(request.password or "").strip(),
        shared_parking_lot=request.shared_parking_lot,
    )


@router.get("/rooms/{room_id}")
async def get_collaboration_room(room_id: str, password: str = "", participant_id: str = ""):
    raw = get_room_raw(room_id)
    if not raw:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    participant_ok = bool(participant_id and participant_id in (raw.get("participants") or {}))
    password_ok = verify_room_password(raw, password or "")
    return public_room(raw, include_private=participant_ok or password_ok)


@router.post("/rooms/{room_id}/participants")
async def join_collaboration_room(room_id: str, request: JoinRoomRequest):
    raw = get_room_raw(room_id)
    if not raw:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    if not verify_room_password(raw, request.password or ""):
        raise HTTPException(status_code=403, detail="房間密碼錯誤")
    joined = join_room(room_id, request.display_name)
    if not joined:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    return joined


@router.post("/rooms/{room_id}/votes")
async def vote_collaboration_poi(room_id: str, request: VoteRequest):
    room = get_room(room_id)
    if not room:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    if request.participant_id not in room.get("participants", {}):
        raise HTTPException(status_code=400, detail="請先加入房間再投票")
    poi_ids = {item.get("poi_id") for item in room.get("items", []) if isinstance(item, dict)}
    if request.poi_id not in poi_ids:
        raise HTTPException(status_code=404, detail="找不到要投票的景點")
    updated = set_vote(room_id, request.participant_id, request.poi_id, request.vote_value, request.note)
    if not updated:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    return updated


@router.post("/rooms/{room_id}/feedback")
async def add_collaboration_feedback(room_id: str, request: FeedbackRequest):
    room = get_room(room_id)
    if not room:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    if request.participant_id not in room.get("participants", {}):
        raise HTTPException(status_code=400, detail="請先加入房間再留言")
    updated = add_feedback(room_id, request.participant_id, request.note.strip())
    if not updated:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    return updated


@router.put("/rooms/{room_id}/plan")
async def sync_collaboration_plan(room_id: str, request: SyncPlanRequest):
    room = get_room(room_id)
    if not room:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    if request.participant_id not in room.get("participants", {}):
        raise HTTPException(status_code=400, detail="請先加入房間再同步行程")
    if not isinstance(request.current_plan, dict) or not request.current_plan.get("itinerary"):
        raise HTTPException(status_code=400, detail="current_plan 必須包含 itinerary")
    updated = update_shared_plan(
        room_id,
        request.participant_id,
        request.current_plan,
        request.change_note,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    return updated


@router.put("/rooms/{room_id}/parking_lot")
async def sync_collaboration_parking_lot(room_id: str, request: SyncParkingLotRequest):
    room = get_room(room_id)
    if not room:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    if request.participant_id not in room.get("participants", {}):
        raise HTTPException(status_code=400, detail="請先加入房間再同步暫存區")
    updated = update_shared_parking_lot(
        room_id,
        request.participant_id,
        request.shared_parking_lot,
        request.change_note,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    return updated


@router.post("/rooms/{room_id}/candidates")
async def add_collaboration_candidate(room_id: str, request: AddCandidateRequest):
    room = get_room(room_id)
    if not room:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    if request.participant_id not in room.get("participants", {}):
        raise HTTPException(status_code=400, detail="請先加入房間再新增候選")
    name = (request.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="候選景點名稱不可為空")
    activity, candidates, message = _resolve_candidate_place(request, room)
    updated = add_candidate(room_id, request.participant_id, activity, candidates)
    if not updated:
        raise HTTPException(status_code=404, detail="找不到分享房間")
    updated["candidate_message"] = message
    return updated
