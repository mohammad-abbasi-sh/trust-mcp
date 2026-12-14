"""Hub database tests: cache hit, staleness, check log, stats."""
import os
import tempfile
from datetime import datetime, timedelta, timezone

os.environ["TRUST_MCP_DB"] = tempfile.mktemp(suffix=".db")

from trust_mcp import db  # noqa: E402

SIGNALS = [{"signal": "domain_age", "effect": 20, "detail": "old"}]


def test_save_and_get_store():
    db.save_store("example.com", 88, "legit_likely", SIGNALS)
    got = db.get_store("example.com")
    assert got["score"] == 88
    assert got["verdict"] == "legit_likely"
    assert got["cached"] is True
    assert got["signals"] == SIGNALS


def test_missing_store_is_none():
    assert db.get_store("never-seen.example") is None


def test_stale_store_is_none():
    db.save_store("stale.example", 50, "caution", SIGNALS)
    conn = db.connect()
    old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    conn.execute("UPDATE stores SET checked_at=? WHERE domain=?", (old, "stale.example"))
    conn.commit(); conn.close()
    assert db.get_store("stale.example") is None


def test_check_log_and_stats():
    before = db.stats()
    db.log_check("trust_check_store", "example.com", "example.com", "proceed", {"score": 88})
    after = db.stats()
    assert after["checks_logged"] == before["checks_logged"] + 1
    assert after["stores_in_database"] >= 1
