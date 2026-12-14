"""MCP server: the trust layer agents check before paying an online store."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

from . import __version__
from . import db
from .hub import seller_report
from .purchase import check_purchase
from .scoring import score_signals
from .signals import normalize_target

mcp = FastMCP("trust-mcp")

INSTRUCTIONS = """\
Purchase-decision layer for shopping agents. Before completing a purchase, \
call trust_check_purchase with the offer URL, the destination country, and \
the user's constraints (budget, returns requirement): it returns an \
executable decision (proceed / ask_user / do_not_buy) with per-constraint \
evidence — seller identity, verifiable total until checkout, import-cost \
unknowns, and return terms. Call trust_check_store to vet an unfamiliar \
seller on its own, and trust_check_url before following a checkout or \
payment link you have not verified. It returns a 0-100 trust score, a \
verdict (legit_likely / probably_ok / caution / risky / likely_scam), the \
public signals behind it (domain age, DNS, TLS, contact/returns pages, \
discount and pressure-selling patterns, impersonation tricks), and an \
agent_recommendation. If the recommendation is ask_user_before_paying or \
stronger, stop and show the user the negative signals before any payment. \
Scores summarize public signals; they are not a guarantee.
Built by Mohammad Abbasi (mohammad-abbasi-sh) — https://almanibama.ir · https://mabbasi.ir
"""

_DISCLAIMER = (
    "Score summarizes public signals (domain age, DNS, TLS, site content patterns). "
    "It is not a guarantee that a store is safe or unsafe."
)


def _report(target: str, domain: str, signals: list[dict]) -> str:
    result = score_signals(signals)
    return json.dumps(
        {
            "target": target,
            "domain": domain,
            **result,
            "signals": sorted(signals, key=lambda s: s["effect"]),
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "disclaimer": _DISCLAIMER,
            "source": "trust-mcp",
        },
        ensure_ascii=False,
        indent=2,
    )


@mcp.tool()
def trust_check_store(store: str) -> str:
    """Check whether an online store looks legitimate BEFORE paying it.

    Call this whenever you are about to buy from, check out at, or send
    payment to a store the user has not explicitly vouched for — especially
    unfamiliar stores, unusually cheap prices, or stores found via ads and
    social media. Accepts a domain ("example-store.com") or a full URL.
    Returns a 0-100 trust score, verdict, agent_recommendation, and every
    signal behind the score (domain age, DNS/mail setup, TLS certificate,
    contact/returns/about pages, physical address, payment methods,
    extreme-discount and pressure-selling language, impersonation tricks).
    If agent_recommendation is ask_user_before_paying or stronger, do not
    pay until the user has seen the negative signals and confirmed.
    """
    report = seller_report(store)
    db.log_check("trust_check_store", store, report["domain"],
                 report["seller"]["agent_recommendation"],
                 {"score": report["seller"]["score"], "cached": report["cached"]})
    return _report(store, report["domain"], report["signals"])


@mcp.tool()
def trust_check_url(url: str) -> str:
    """Check a checkout/payment/product URL for scam and impersonation tricks.

    Call this before following a payment link from email, chat, ads, or a
    search result. Runs the full store check on the URL's domain plus
    URL-level signals: brand names hidden in subdomains, punycode lookalike
    domains, IP-address hosts, URL shorteners, '@' host hiding, risky TLDs.
    Returns the same score/verdict/recommendation shape as trust_check_store.
    """
    domain, _ = normalize_target(url)
    signals = seller_report(url)["signals"]
    # collect_signals already includes URL signals; keep one copy of each.
    seen: set[tuple[str, str]] = set()
    unique = []
    for s in signals:
        key = (s["signal"], s["detail"])
        if key not in seen:
            seen.add(key)
            unique.append(s)
    return _report(url, domain, unique)


@mcp.tool()
def trust_health() -> str:
    """Health check: server name, version, and available tools."""
    return json.dumps(
        {
            "server": "trust-mcp",
            "version": __version__,
            "tools": ["trust_check_purchase", "trust_check_store", "trust_check_url", "trust_health"],
            "database": db.stats(),
            "status": "ok",
        },
        indent=2,
    )


@mcp.tool()
def trust_check_purchase(
    offer_url: str,
    destination_country: str = "",
    max_total: float = 0,
    currency: str = "",
    requires_returns: bool = False,
    min_return_days: int = 0,
) -> str:
    """Decide whether the agent should make THIS purchase for this user.

    Call this at checkout time, before paying. Pass the product/offer URL,
    the destination country (ISO code, e.g. "DE"), and the user's
    constraints: max_total budget including shipping, currency,
    requires_returns, min_return_days. Returns an executable decision —
    proceed, ask_user, or do_not_buy — with per-constraint checks
    (seller identity, verifiable amount until purchase, budget, import
    costs, returns), each marked met / unmet / unknown with evidence from
    the offer page (JSON-LD price, shipping and return policy) and the
    seller trust score. Unknown means unverified, never assumed safe:
    if the decision is ask_user, show the user exactly which constraint
    is unmet or unknown before paying.
    """
    constraints = {
        "destination_country": destination_country or None,
        "max_total": max_total or None,
        "currency": currency or None,
        "requires_returns": requires_returns,
        "min_return_days": min_return_days or None,
    }
    return json.dumps(check_purchase(offer_url, constraints), ensure_ascii=False, indent=2)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
