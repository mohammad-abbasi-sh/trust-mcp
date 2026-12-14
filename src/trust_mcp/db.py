"""The hub database: one store table, one check log.

Every agent check passes through here. A fresh store record answers
instantly from the database; a missing or stale one triggers a live check
whose result is saved, so each agent makes the hub richer for the next.
The check log is the seed of decision/outcome history.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS stores (
    domain TEXT PRIMARY KEY,
    score INTEGER NOT NULL,
    verdict TEXT NOT NULL,
    signals_json TEXT NOT NULL,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    tool TEXT NOT NULL,
    target TEXT NOT NULL,
    domain TEXT,
    decision TEXT,
    detail_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_checks_domain ON checks(domain);
"""

DEFAULT_MAX_AGE_DAYS = 7


def db_path() -> Path:
    env = os.environ.get("TRUST_MCP_DB")
    if env:
        return Path(env)
    return Path.home() / ".trust-mcp" / "trust.db"


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def get_store(domain: str, max_age_days: int = DEFAULT_MAX_AGE_DAYS,
              conn: sqlite3.Connection | None = None) -> dict | None:
    own = conn is None
    conn = conn or connect()
    try:
        row = conn.execute(
            "SELECT * FROM stores WHERE domain = ?", (domain,)).fetchone()
        if row is None:
            return None
        checked = datetime.fromisoformat(row["checked_at"])
        if datetime.now(timezone.utc) - checked > timedelta(days=max_age_days):
            return None
        return {
            "domain": row["domain"],
            "score": row["score"],
            "verdict": row["verdict"],
            "signals": json.loads(row["signals_json"]),
            "checked_at": row["checked_at"],
            "cached": True,
        }
    finally:
        if own:
            conn.close()


def save_store(domain: str, score: int, verdict: str, signals: list[dict],
               conn: sqlite3.Connection | None = None) -> None:
    own = conn is None
    conn = conn or connect()
    try:
        conn.execute(
            "INSERT INTO stores (domain, score, verdict, signals_json, checked_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(domain) DO UPDATE SET score=excluded.score, "
            "verdict=excluded.verdict, signals_json=excluded.signals_json, "
            "checked_at=excluded.checked_at",
            (domain, score, verdict, json.dumps(signals, ensure_ascii=False),
             datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        if own:
            conn.close()


def log_check(tool: str, target: str, domain: str | None,
              decision: str | None, detail: dict | None = None,
              conn: sqlite3.Connection | None = None) -> None:
    own = conn is None
    conn = conn or connect()
    try:
        conn.execute(
            "INSERT INTO checks (ts, tool, target, domain, decision, detail_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), tool, target, domain,
             decision, json.dumps(detail or {}, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        if own:
            conn.close()


def stats(conn: sqlite3.Connection | None = None) -> dict:
    own = conn is None
    conn = conn or connect()
    try:
        stores = conn.execute("SELECT COUNT(*) FROM stores").fetchone()[0]
        checks = conn.execute("SELECT COUNT(*) FROM checks").fetchone()[0]
        return {"stores_in_database": stores, "checks_logged": checks}
    finally:
        if own:
            conn.close()
