"""Saved conversations. Lives in its OWN small SQLite file (never in the read-only Olist database)."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager

import pandas as pd

from app import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (id TEXT PRIMARY KEY, title TEXT, created REAL, updated REAL, owner TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT, role TEXT, content TEXT,
    payload TEXT, created REAL,
    FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id);
"""
MAX_STORED_ROWS = 200


def _open() -> sqlite3.Connection:
    config.HISTORY_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.HISTORY_DB_PATH)
    c.execute("PRAGMA foreign_keys = ON")
    c.executescript(_SCHEMA)
    if "owner" not in [row[1] for row in c.execute("PRAGMA table_info(chats)")]:   # older history files
        c.execute("ALTER TABLE chats ADD COLUMN owner TEXT DEFAULT ''")
    return c


@contextmanager
def _conn():
    with closing(_open()) as c, c:          # commit, then really close
        yield c


def new_chat(title: str = "New chat", owner: str = "") -> str:
    cid = uuid.uuid4().hex[:12]
    now = time.time()
    with _conn() as c:
        c.execute("INSERT INTO chats (id, title, created, updated, owner) VALUES (?,?,?,?,?)", (cid, title, now, now, owner))
    return cid


def list_chats(limit: int = 50, owner: str = "") -> list[dict]:
    with _conn() as c:
        rows = c.execute("SELECT id, title, updated FROM chats WHERE owner=? ORDER BY updated DESC LIMIT ?",
                         (owner, limit)).fetchall()
    return [{"id": r[0], "title": r[1], "updated": r[2]} for r in rows]


def rename_chat(chat_id: str, title: str) -> None:
    with _conn() as c:
        c.execute("UPDATE chats SET title=? WHERE id=?", (title[:60], chat_id))


def delete_chat(chat_id: str) -> None:
    with _conn() as c:
        c.execute("DELETE FROM messages WHERE chat_id=?", (chat_id,))
        c.execute("DELETE FROM chats WHERE id=?", (chat_id,))
    from app.pipeline import forget_conversation
    forget_conversation(chat_id)


def add_message(chat_id: str, role: str, content: str, payload: dict | None = None) -> None:
    now = time.time()
    with _conn() as c:
        c.execute("INSERT INTO messages (chat_id, role, content, payload, created) VALUES (?,?,?,?,?)",
                  (chat_id, role, content, json.dumps(payload or {}, default=str), now))
        c.execute("UPDATE chats SET updated=? WHERE id=?", (now, chat_id))


def get_messages(chat_id: str) -> list[dict]:
    with _conn() as c:
        rows = c.execute("SELECT role, content, payload FROM messages WHERE chat_id=? ORDER BY id", (chat_id,)).fetchall()
    out = []
    for role, content, payload in rows:
        d = {"role": role, "content": content}
        d.update(json.loads(payload or "{}"))
        out.append(d)
    return out


def result_to_payload(result) -> dict:
    """Turn a pipeline Result into a small JSON-safe dict that can be stored and re-rendered later."""
    p: dict = {"status": result.status, "sql": result.sql}
    if result.df is not None:
        p["table"] = json.loads(result.df.head(MAX_STORED_ROWS).to_json(orient="split", date_format="iso"))
    if result.figure is not None:
        p["figure"] = result.figure.to_json()
    if getattr(result, "trace", None):
        p["trace"] = result.trace[:40]
    if result.grounding_warnings:
        p["warnings"] = result.grounding_warnings
    return p


def payload_table(payload: dict) -> pd.DataFrame | None:
    t = payload.get("table")
    if not t:
        return None
    return pd.DataFrame(t["data"], columns=t["columns"])
