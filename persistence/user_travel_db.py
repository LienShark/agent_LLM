"""
SQLite 儲存「成功規劃」的查詢與偏好，供新使用者檢索相似歷史再餵給 LLM 參考。

環境變數：
  USER_TRAVEL_DB_PATH — 資料庫檔路徑（預設專案下 data/user_travel.db）
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from persistence.heuristic_tags import tags_to_space_separated
from persistence.similarity_retrieval import rank_by_tfidf_cosine

_DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "user_travel.db"

_INIT_SQL = """
CREATE TABLE IF NOT EXISTS travel_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id TEXT,
    created_at TEXT NOT NULL,
    query_text TEXT NOT NULL,
    combined_text TEXT NOT NULL,
    preference_json TEXT NOT NULL,
    label_tags TEXT,
    plan_success INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_travel_memories_created ON travel_memories(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_travel_memories_external ON travel_memories(external_id);
"""


def _db_path() -> Path:
    raw = os.getenv("USER_TRAVEL_DB_PATH", "").strip()
    return Path(raw) if raw else _DEFAULT_DB


def init_user_travel_db() -> None:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.executescript(_INIT_SQL)
        conn.commit()


def _conn() -> sqlite3.Connection:
    init_user_travel_db()
    return sqlite3.connect(_db_path())


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def build_combined_text(query: str, prefs: Dict[str, Any], label_tags: str) -> str:
    pjson = json.dumps(prefs, ensure_ascii=False, sort_keys=True)
    return f"{query.strip()}\n{label_tags}\n{pjson}"


def record_travel_memory(
    *,
    query: str,
    preference_dict: Dict[str, Any],
    external_id: Optional[str] = None,
    plan_success: bool = True,
) -> None:
    """寫入一筆規劃記錄（成功時用於日後相似檢索）。"""
    q = (query or "").strip()
    if not q:
        return
    tags = tags_to_space_separated(q)
    combined = build_combined_text(q, preference_dict, tags)
    try:
        with _conn() as conn:
            conn.execute(
                """
                INSERT INTO travel_memories
                (external_id, created_at, query_text, combined_text, preference_json, label_tags, plan_success)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    (external_id or "").strip() or None,
                    _now_iso(),
                    q,
                    combined,
                    json.dumps(preference_dict, ensure_ascii=False),
                    tags,
                    1 if plan_success else 0,
                ),
            )
            conn.commit()
    except sqlite3.Error as e:
        print(f"[user_travel_db] record skip: {e}")


def fetch_recent_memories_for_similarity(
    *,
    limit: int = 400,
    only_success: bool = True,
) -> List[Dict[str, Any]]:
    with _conn() as conn:
        conn.row_factory = sqlite3.Row
        q = "SELECT id, external_id, query_text, combined_text, preference_json, label_tags FROM travel_memories"
        if only_success:
            q += " WHERE plan_success = 1"
        q += " ORDER BY id DESC LIMIT ?"
        cur = conn.execute(q, (limit,))
        return [dict(r) for r in cur.fetchall()]


def build_peer_hints_for_planning(
    *,
    query: str,
    current_prefs: Dict[str, Any],
    external_id: Optional[str] = None,
    top_k: int = 3,
) -> str:
    """
    從資料庫找與 query 最相近的幾筆成功規劃，格式化成給 LLM 的短上下文。
    排除同一 external_id 的列，避免自己抄自己。
    """
    rows = fetch_recent_memories_for_similarity()
    if not rows:
        return ""

    filtered: List[Dict[str, Any]] = []
    texts: List[str] = []
    uid = (external_id or "").strip()
    for r in rows:
        if uid and (r.get("external_id") or "") == uid:
            continue
        filtered.append(r)
        texts.append(r["combined_text"])

    if len(texts) < 1:
        return ""

    ranked = rank_by_tfidf_cosine(texts, query, top_k=top_k)
    if not ranked:
        return ""

    lines = [
        "【系統檢索：與本次需求文字相近的過往規劃（僅供聯想景點／節奏／工具安排，"
        "若與當前使用者原文或下方選項衝突，一律以當前使用者為準，不可照搬目的地或日期）】"
    ]
    cur_tags = tags_to_space_separated(query)
    if cur_tags:
        lines.append(f"本次粗標籤（規則抽取）：{cur_tags}")

    for idx, sim in ranked:
        r = filtered[idx]
        try:
            pj = json.loads(r["preference_json"] or "{}")
        except json.JSONDecodeError:
            pj = {}
        qt = (r.get("query_text") or "")[:120]
        lines.append(
            f"- 相似度約 {sim:.2f}｜曾輸入：{qt}"
            f"｜當時選項摘要：{json.dumps(pj, ensure_ascii=False)[:200]}…"
        )

    lines.append(
        f"本次使用者選項（JSON 節錄）：{json.dumps(current_prefs, ensure_ascii=False)[:400]}"
    )
    return "\n".join(lines)
