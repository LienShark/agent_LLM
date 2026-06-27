from __future__ import annotations

import json
import re
import hashlib
import hmac
import secrets
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


STORE_PATH = Path(__file__).resolve().parents[1] / "state" / "trip_rooms.json"
_LOCK = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_state() -> Dict[str, Any]:
    if not STORE_PATH.exists():
        return {"rooms": {}}
    try:
        with STORE_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {"rooms": {}}
    except Exception:
        return {"rooms": {}}


def _save_state(data: Dict[str, Any]) -> None:
    STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(STORE_PATH)


def _hash_password(password: str, salt: Optional[str] = None) -> Dict[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()
    return {"password_salt": salt, "password_hash": digest}


def verify_room_password(room: Dict[str, Any], password: str) -> bool:
    expected = str(room.get("password_hash") or "")
    salt = str(room.get("password_salt") or "")
    if not expected:
        return True
    if not password:
        return False
    actual = _hash_password(password, salt=salt)["password_hash"]
    return hmac.compare_digest(expected, actual)


def _clean_activity_text(raw: Any) -> str:
    text = str(raw or "").strip()
    text = re.sub(r"^•\s*", "", text)
    text = re.sub(r"^\d{1,2}:\d{2}\s*[-–—]\s*\d{1,2}:\d{2}\s*", "", text)
    return text.strip()


def _activity_title(raw: Any) -> str:
    text = _clean_activity_text(raw)
    if not text:
        return ""
    parts = re.split(r"\s{2,}|[，。；;]|（|\(", text, maxsplit=1)
    return (parts[0] if parts else text).strip()[:80]


def extract_plan_pois(plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract votable items from the current itinerary without needing planner internals."""
    out: List[Dict[str, Any]] = []
    itinerary = plan.get("itinerary") if isinstance(plan, dict) else []
    if not isinstance(itinerary, list):
        return out

    for day_obj in itinerary:
        if not isinstance(day_obj, dict):
            continue
        day = day_obj.get("day")
        rows = day_obj.get("activities")
        if isinstance(rows, list) and rows:
            texts = [a.get("text") if isinstance(a, dict) else a for a in rows]
        else:
            texts = str(day_obj.get("content") or "").splitlines()
        for idx, text in enumerate(texts):
            cleaned = _clean_activity_text(text)
            title = _activity_title(text)
            if not title:
                continue
            # Keep transport/rest rows out of the voting list.
            if cleaned.startswith("（") or "返回住宿" in cleaned or "交通" in cleaned:
                continue
            out.append(
                {
                    "poi_id": f"plan-d{day}-i{idx}",
                    "source": "plan",
                    "day": day,
                    "index": idx,
                    "title": title,
                    "text": str(text or "").strip(),
                    "added_by": None,
                    "metadata": {},
                    "created_at": _now_iso(),
                }
            )
    return out


def _vote_counts(votes: Dict[str, Dict[str, Any]]) -> Dict[str, int]:
    counts = {"want": 0, "neutral": 0, "avoid": 0}
    for row in votes.values():
        value = row.get("value")
        if value in counts:
            counts[value] += 1
    return counts


def summarize_room(room: Dict[str, Any]) -> Dict[str, Any]:
    votes = room.get("votes") if isinstance(room.get("votes"), dict) else {}
    participants = room.get("participants") if isinstance(room.get("participants"), dict) else {}
    items = room.get("items") if isinstance(room.get("items"), list) else []

    item_stats: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        poi_id = item.get("poi_id")
        item_votes = votes.get(poi_id) if isinstance(votes.get(poi_id), dict) else {}
        counts = _vote_counts(item_votes)
        item_stats.append(
            {
                "poi_id": poi_id,
                "title": item.get("title") or "",
                "day": item.get("day"),
                "source": item.get("source") or "",
                "added_by": item.get("added_by"),
                "counts": counts,
                "score": counts["want"] - counts["avoid"],
                "vote_total": sum(counts.values()),
            }
        )

    item_stats.sort(key=lambda x: (x["score"], x["counts"]["want"], x["vote_total"]), reverse=True)
    return {
        "participant_count": len(participants),
        "item_count": len(items),
        "top_wanted": [x for x in item_stats if x["score"] > 0][:8],
        "most_avoided": [x for x in item_stats if x["counts"]["avoid"] > 0][:8],
        "items": item_stats,
    }


def public_room(room: Dict[str, Any], *, include_private: bool = True) -> Dict[str, Any]:
    out = dict(room)
    password_required = bool(out.get("password_hash"))
    out.pop("password_hash", None)
    out.pop("password_salt", None)
    out["password_required"] = password_required
    if password_required and not include_private:
        return {
            "room_id": out.get("room_id"),
            "title": out.get("title"),
            "owner_name": out.get("owner_name"),
            "created_at": out.get("created_at"),
            "updated_at": out.get("updated_at"),
            "password_required": True,
            "locked": True,
            "participants": {},
            "items": [],
            "votes": {},
            "feedback": [],
            "summary": {
                "participant_count": len(room.get("participants") or {}),
                "item_count": len(room.get("items") or []),
                "top_wanted": [],
                "most_avoided": [],
                "items": [],
            },
        }
    out["locked"] = False
    out["summary"] = summarize_room(room)
    return out


def create_room(
    *,
    title: str,
    query: str,
    current_plan: Dict[str, Any],
    owner_name: str = "",
    password: str = "",
    shared_parking_lot: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    room_id = uuid.uuid4().hex[:10]
    now = _now_iso()
    room = {
        "room_id": room_id,
        "title": (title or "共同旅遊規劃").strip(),
        "query": query or "",
        "current_plan": current_plan,
        "owner_name": owner_name or "房主",
        "created_at": now,
        "updated_at": now,
        "plan_version": 1,
        "plan_updated_at": now,
        "plan_updated_by": None,
        "last_plan_change": "建立分享房間",
        "shared_parking_lot": shared_parking_lot or [],
        "parking_version": 1,
        "parking_updated_at": now,
        "parking_updated_by": None,
        "last_parking_change": "建立分享房間",
        "participants": {},
        "items": extract_plan_pois(current_plan),
        "votes": {},
        "feedback": [],
    }
    if password:
        room.update(_hash_password(password))
    with _LOCK:
        data = _load_state()
        data.setdefault("rooms", {})[room_id] = room
        _save_state(data)
    return public_room(room)


def get_room_raw(room_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        room = _load_state().get("rooms", {}).get(room_id)
    return room if isinstance(room, dict) else None


def get_room(room_id: str, *, include_private: bool = True) -> Optional[Dict[str, Any]]:
    room = get_room_raw(room_id)
    return public_room(room, include_private=include_private) if isinstance(room, dict) else None


def update_room(room_id: str, mutator) -> Optional[Dict[str, Any]]:
    with _LOCK:
        data = _load_state()
        rooms = data.setdefault("rooms", {})
        room = rooms.get(room_id)
        if not isinstance(room, dict):
            return None
        mutator(room)
        room["updated_at"] = _now_iso()
        _save_state(data)
        return public_room(room)


def join_room(room_id: str, display_name: str) -> Optional[Dict[str, Any]]:
    participant_id = uuid.uuid4().hex[:10]
    name = (display_name or "").strip() or "旅伴"

    def _mutate(room: Dict[str, Any]) -> None:
        room.setdefault("participants", {})[participant_id] = {
            "participant_id": participant_id,
            "display_name": name,
            "joined_at": _now_iso(),
        }

    room = update_room(room_id, _mutate)
    if not room:
        return None
    return {"room": room, "participant": room["participants"][participant_id]}


def set_vote(room_id: str, participant_id: str, poi_id: str, value: str, note: str = "") -> Optional[Dict[str, Any]]:
    normalized = value if value in {"want", "neutral", "avoid"} else "neutral"

    def _mutate(room: Dict[str, Any]) -> None:
        room.setdefault("votes", {}).setdefault(poi_id, {})[participant_id] = {
            "participant_id": participant_id,
            "value": normalized,
            "note": note or "",
            "updated_at": _now_iso(),
        }

    return update_room(room_id, _mutate)


def add_feedback(room_id: str, participant_id: str, note: str) -> Optional[Dict[str, Any]]:
    def _mutate(room: Dict[str, Any]) -> None:
        room.setdefault("feedback", []).append(
            {
                "feedback_id": uuid.uuid4().hex[:10],
                "participant_id": participant_id,
                "note": note,
                "created_at": _now_iso(),
            }
        )

    return update_room(room_id, _mutate)


def add_candidate(room_id: str, participant_id: str, activity: Dict[str, Any], raw_candidates: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    title = str(activity.get("title") or activity.get("text") or "候選景點").replace("•", "").strip()
    poi_id = f"cand-{uuid.uuid4().hex[:10]}"

    def _mutate(room: Dict[str, Any]) -> None:
        room.setdefault("items", []).append(
            {
                "poi_id": poi_id,
                "source": "candidate",
                "day": None,
                "index": None,
                "title": title,
                "text": activity.get("text") or f"• {title}",
                "added_by": participant_id,
                "metadata": activity,
                "raw_candidates": raw_candidates or [],
                "created_at": _now_iso(),
            }
        )

    return update_room(room_id, _mutate)


def update_shared_plan(
    room_id: str,
    participant_id: str,
    current_plan: Dict[str, Any],
    change_note: str = "",
) -> Optional[Dict[str, Any]]:
    """Store the latest shared current_plan and refresh votable plan items."""
    def _mutate(room: Dict[str, Any]) -> None:
        existing_items = room.get("items") if isinstance(room.get("items"), list) else []
        candidate_items = [item for item in existing_items if isinstance(item, dict) and item.get("source") != "plan"]
        room["current_plan"] = current_plan
        room["items"] = extract_plan_pois(current_plan) + candidate_items
        room["plan_version"] = int(room.get("plan_version") or 1) + 1
        room["plan_updated_at"] = _now_iso()
        room["plan_updated_by"] = participant_id
        room["last_plan_change"] = change_note or "旅伴更新了正式行程"

    return update_room(room_id, _mutate)


def update_shared_parking_lot(
    room_id: str,
    participant_id: str,
    shared_parking_lot: List[Dict[str, Any]],
    change_note: str = "",
) -> Optional[Dict[str, Any]]:
    """Store shared scratchpad items that are not yet committed to the itinerary."""
    clean_items = [item for item in shared_parking_lot if isinstance(item, dict)]

    def _mutate(room: Dict[str, Any]) -> None:
        room["shared_parking_lot"] = clean_items
        room["parking_version"] = int(room.get("parking_version") or 1) + 1
        room["parking_updated_at"] = _now_iso()
        room["parking_updated_by"] = participant_id
        room["last_parking_change"] = change_note or "旅伴更新了暫存區"

    return update_room(room_id, _mutate)
