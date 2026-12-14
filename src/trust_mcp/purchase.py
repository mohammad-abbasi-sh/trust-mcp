"""Purchase-decision check: should the agent make THIS purchase?

The store trust score answers "is this seller legit?". This module answers
the question the agent actually faces at checkout: "does this specific deal
fit this user's constraints — and what is still unverified?"

Evidence comes from the offer page itself, in order of reliability:
1. JSON-LD structured data (Product/Offer, shippingDetails,
   hasMerchantReturnPolicy) — what the merchant formally declares.
2. OpenGraph/product meta tags.
3. Visible price patterns (low confidence, always labeled).

Anything that cannot be verified stays "unknown" — never invented. An
unknown that a user constraint depends on escalates to ask_user; a seller
that looks like a scam blocks outright.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from .signals import _client, _sig, collect_signals, normalize_target, UA
from .scoring import score_signals

_CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}


def _iter_jsonld(html: str):
    for block in re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html, re.S | re.I,
    ):
        try:
            data = json.loads(block.strip())
        except (ValueError, TypeError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                yield node
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)


def _as_float(value) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError, AttributeError):
        return None


def extract_offer(html: str) -> dict:
    """Extract price/shipping/returns evidence from an offer page."""
    offer: dict = {
        "price": None, "currency": None, "availability": None,
        "shipping_cost": None, "return_days": None, "returns_accepted": None,
        "seller_country": None, "evidence": [],
    }
    for node in _iter_jsonld(html):
        ntype = str(node.get("@type", ""))
        if ntype in ("Offer", "AggregateOffer") or "price" in node:
            price = _as_float(node.get("price") or node.get("lowPrice"))
            if price is not None and offer["price"] is None:
                offer["price"] = price
                offer["currency"] = node.get("priceCurrency") or offer["currency"]
                offer["evidence"].append("price from JSON-LD Offer (merchant-declared)")
            if node.get("availability") and not offer["availability"]:
                offer["availability"] = str(node["availability"]).rsplit("/", 1)[-1]
            ship = node.get("shippingDetails")
            if isinstance(ship, dict):
                rate = ship.get("shippingRate")
                if isinstance(rate, dict):
                    cost = _as_float(rate.get("value"))
                    if cost is not None and offer["shipping_cost"] is None:
                        offer["shipping_cost"] = cost
                        offer["evidence"].append("shipping cost from JSON-LD shippingDetails")
                dest = ship.get("shippingDestination")
                if isinstance(dest, dict) and dest.get("addressCountry"):
                    offer["seller_country"] = offer["seller_country"] or None
            policy = node.get("hasMerchantReturnPolicy")
            if isinstance(policy, dict):
                days = policy.get("merchantReturnDays")
                if isinstance(days, (int, float)):
                    offer["return_days"] = int(days)
                    offer["returns_accepted"] = int(days) > 0
                    offer["evidence"].append("return window from JSON-LD hasMerchantReturnPolicy")
                elif policy.get("returnPolicyCategory"):
                    cat = str(policy["returnPolicyCategory"])
                    if "MerchantReturnNotPermitted" in cat:
                        offer["returns_accepted"] = False
                        offer["return_days"] = 0
                        offer["evidence"].append("returns not permitted per JSON-LD return policy")
                    elif "MerchantReturnFiniteReturnWindow" in cat or "MerchantReturnUnlimitedWindow" in cat:
                        offer["returns_accepted"] = True
                        offer["evidence"].append("returns accepted per JSON-LD return policy")

    if offer["price"] is None:
        m = re.search(r'property=["\'](?:og:price:amount|product:price:amount)["\']\s+content=["\']([\d.,]+)["\']', html, re.I)
        if m:
            offer["price"] = _as_float(m.group(1))
            offer["evidence"].append("price from OpenGraph product meta")
        cur = re.search(r'property=["\'](?:og:price:currency|product:price:currency)["\']\s+content=["\']([A-Z]{3})["\']', html, re.I)
        if cur:
            offer["currency"] = cur.group(1)
    if offer["price"] is None:
        m = re.search(r"([$€£¥])\s?(\d{1,3}(?:,\d{3})*(?:\.\d{2})?)", html)
        if m:
            offer["price"] = _as_float(m.group(2))
            offer["currency"] = _CURRENCY_SYMBOLS.get(m.group(1))
            offer["evidence"].append("price from visible page text (low confidence)")

    low = html.lower()
    if offer["shipping_cost"] is None and "free shipping" in low:
        offer["shipping_cost"] = 0.0
        offer["evidence"].append("free shipping claimed in page text")
    if offer["returns_accepted"] is None:
        m = re.search(r"(\d{1,3})[- ]day (?:free )?returns?", low)
        if m:
            offer["return_days"] = int(m.group(1))
            offer["returns_accepted"] = True
            offer["evidence"].append("return window claimed in page text")
        elif re.search(r"no returns|all sales final|non[- ]returnable", low):
            offer["returns_accepted"] = False
            offer["return_days"] = 0
            offer["evidence"].append("no-returns language in page text")
    return offer


def evaluate_purchase(offer: dict, seller: dict, constraints: dict) -> dict:
    """Decide proceed / ask_user / do_not_buy against the user's constraints.

    constraints keys (all optional): max_total (float), currency (str),
    requires_returns (bool), min_return_days (int),
    destination_country (str, ISO code).
    """
    checks: list[dict] = []

    def check(name: str, status: str, detail: str):
        checks.append({"constraint": name, "status": status, "detail": detail})

    # Seller identity (from the trust layer).
    verdict = seller.get("verdict", "caution")
    if verdict in ("likely_scam", "risky"):
        check("seller_identity", "unmet",
              f"Seller trust verdict is {verdict} (score {seller.get('score')})")
    elif verdict == "caution":
        check("seller_identity", "unknown",
              f"Seller trust verdict is caution (score {seller.get('score')}) — signals are mixed")
    else:
        check("seller_identity", "met",
              f"Seller trust verdict is {verdict} (score {seller.get('score')})")

    # Verifiable amount until purchase.
    price, shipping = offer.get("price"), offer.get("shipping_cost")
    currency = offer.get("currency") or constraints.get("currency")
    total_known = None
    if price is None:
        check("verifiable_amount", "unknown", "Item price could not be verified from the offer page")
    elif shipping is None:
        check("verifiable_amount", "unknown",
              f"Item price is {price} {currency or ''} but shipping cost is not stated before checkout")
    else:
        total_known = round(price + shipping, 2)
        check("verifiable_amount", "met",
              f"Verifiable total before taxes/import: {total_known} {currency or ''} "
              f"(item {price} + shipping {shipping})")

    max_total = constraints.get("max_total")
    if max_total:
        if total_known is None:
            check("budget", "unknown",
                  f"Budget is {max_total} {constraints.get('currency') or ''} but the final total is not yet verifiable")
        elif total_known <= float(max_total):
            check("budget", "met", f"Verifiable total {total_known} is within the {max_total} budget")
        else:
            check("budget", "unmet", f"Verifiable total {total_known} exceeds the {max_total} budget")

    destination = (constraints.get("destination_country") or "").upper()
    if destination:
        seller_country = (offer.get("seller_country") or "").upper()
        if seller_country and seller_country == destination:
            check("import_costs", "met", "Domestic purchase — no import duties expected")
        else:
            check("import_costs", "unknown",
                  f"Destination is {destination}; import duties/taxes are not confirmed on the offer page")

    if constraints.get("requires_returns") or constraints.get("min_return_days"):
        min_days = int(constraints.get("min_return_days") or 0)
        if offer.get("returns_accepted") is False:
            check("returns", "unmet", "Seller does not accept returns for this item")
        elif offer.get("returns_accepted") is None:
            check("returns", "unknown", "Return terms could not be verified from the offer page")
        elif min_days and (offer.get("return_days") or 0) < min_days:
            check("returns", "unmet",
                  f"Return window is {offer.get('return_days')} days, below the required {min_days}")
        else:
            check("returns", "met",
                  f"Returns accepted ({offer.get('return_days')} days)" if offer.get("return_days")
                  else "Returns accepted")

    if offer.get("availability") and "OutOfStock" in str(offer["availability"]):
        check("availability", "unmet", "Offer declares the item out of stock")

    statuses = {c["status"] for c in checks}
    seller_blocked = any(c["constraint"] == "seller_identity" and c["status"] == "unmet" for c in checks)
    if seller_blocked:
        decision = "do_not_buy"
    elif "unmet" in statuses or "unknown" in statuses:
        decision = "ask_user"
    else:
        decision = "proceed"

    return {
        "decision": decision,
        "checks": checks,
        "verifiable_total": total_known,
        "currency": currency,
    }


def check_purchase(offer_url: str, constraints: dict) -> dict:
    """Full purchase check: fetch offer, score seller, evaluate constraints."""
    domain, _ = normalize_target(offer_url)
    checked_at = datetime.now(timezone.utc).isoformat()

    html = ""
    fetch_note = None
    client = _client(headers={"User-Agent": UA}, follow_redirects=True)
    try:
        resp = client.get(offer_url if "://" in offer_url else f"https://{offer_url}")
        if resp.status_code < 400:
            html = resp.text[:800_000]
        else:
            fetch_note = f"offer page returned HTTP {resp.status_code}"
    except Exception as exc:
        fetch_note = f"offer page could not be fetched ({type(exc).__name__})"
    finally:
        client.close()

    offer = extract_offer(html) if html else {
        "price": None, "currency": None, "availability": None,
        "shipping_cost": None, "return_days": None, "returns_accepted": None,
        "seller_country": None, "evidence": [],
    }
    if fetch_note:
        offer["evidence"].append(fetch_note)

    _domain, signals = collect_signals(offer_url)
    seller = score_signals(signals)
    result = evaluate_purchase(offer, seller, constraints)

    return {
        "offer_url": offer_url,
        "domain": domain,
        "decision": result["decision"],
        "checks": result["checks"],
        "offer": {k: offer[k] for k in
                  ("price", "currency", "availability", "shipping_cost",
                   "return_days", "returns_accepted")},
        "verifiable_total": result["verifiable_total"],
        "seller_trust": seller,
        "evidence": offer["evidence"],
        "checked_at": checked_at,
        "disclaimer": (
            "Decision is based on evidence visible on the offer page and public "
            "seller signals at check time. Unknown means unverified, not safe."
        ),
        "source": "trust-mcp",
    }
