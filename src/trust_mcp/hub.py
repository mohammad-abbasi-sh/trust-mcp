"""Hub logic: database first, live check only when missing or stale."""
from __future__ import annotations

from . import db
from .scoring import score_signals
from .signals import collect_signals, normalize_target


def seller_report(target: str, refresh: bool = False) -> dict:
    """Trust report for a store, served from the hub database when fresh."""
    domain, _ = normalize_target(target)
    if not refresh:
        cached = db.get_store(domain)
        if cached:
            seller = score_signals(cached["signals"])
            return {"domain": domain, "seller": seller,
                    "signals": cached["signals"], "cached": True,
                    "checked_at": cached["checked_at"]}
    _domain, signals = collect_signals(target)
    seller = score_signals(signals)
    db.save_store(domain, seller["score"], seller["verdict"], signals)
    return {"domain": domain, "seller": seller, "signals": signals,
            "cached": False, "checked_at": None}
