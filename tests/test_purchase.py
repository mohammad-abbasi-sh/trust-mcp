"""Purchase-decision tests, built on the two-bags scenario:

A: $145 bag + $25 shipping, no returns. B: $160, free shipping, 30-day
returns. User constraint: under $170 total and must be returnable.
Both sellers are trustworthy — only B fits the deal.
"""
from pathlib import Path

from trust_mcp.purchase import evaluate_purchase, extract_offer, parse_policy_text

FIXTURES = Path(__file__).parent / "fixtures"
LEGIT_SELLER = {"score": 88, "verdict": "legit_likely"}
SCAM_SELLER = {"score": 5, "verdict": "likely_scam"}
CONSTRAINTS = {
    "max_total": 170, "currency": "USD",
    "requires_returns": True, "destination_country": "DE",
}


def _offer(name):
    return extract_offer((FIXTURES / name).read_text())


def _status(result, constraint):
    return next(c["status"] for c in result["checks"] if c["constraint"] == constraint)


def test_extract_offer_a():
    offer = _offer("bag_offer_a.html")
    assert offer["price"] == 145.0
    assert offer["shipping_cost"] == 25.0
    assert offer["returns_accepted"] is False


def test_extract_offer_b():
    offer = _offer("bag_offer_b.html")
    assert offer["price"] == 160.0
    assert offer["shipping_cost"] == 0.0
    assert offer["returns_accepted"] is True
    assert offer["return_days"] == 30


def test_bag_a_escalates_to_user():
    result = evaluate_purchase(_offer("bag_offer_a.html"), LEGIT_SELLER, CONSTRAINTS)
    assert result["verifiable_total"] == 170.0
    assert _status(result, "budget") == "met"
    assert _status(result, "returns") == "unmet"
    assert _status(result, "import_costs") == "unknown"
    assert result["decision"] == "ask_user"


def test_bag_b_under_eu_duty_relief_warns_not_blocks():
    # $160 ≈ €147, under the EU €150 duty relief: warning, not a block.
    result = evaluate_purchase(_offer("bag_offer_b.html"), LEGIT_SELLER, CONSTRAINTS)
    assert result["verifiable_total"] == 160.0
    assert _status(result, "budget") == "met"
    assert _status(result, "returns") == "met"
    assert _status(result, "import_costs") == "warning"
    assert result["decision"] == "proceed"


def test_over_eu_duty_relief_import_unknown():
    offer = _offer("bag_offer_b.html")
    offer["price"] = 400.0
    constraints = dict(CONSTRAINTS, max_total=500)
    result = evaluate_purchase(offer, LEGIT_SELLER, constraints)
    assert _status(result, "import_costs") == "unknown"
    assert result["decision"] == "ask_user"


def test_duties_included_import_met():
    offer = _offer("bag_offer_b.html")
    offer["price"] = 400.0
    offer["duties_included"] = True
    constraints = dict(CONSTRAINTS, max_total=500)
    result = evaluate_purchase(offer, LEGIT_SELLER, constraints)
    assert _status(result, "import_costs") == "met"
    assert result["decision"] == "proceed"


def test_bag_b_proceeds_without_destination_constraint():
    constraints = {k: v for k, v in CONSTRAINTS.items() if k != "destination_country"}
    result = evaluate_purchase(_offer("bag_offer_b.html"), LEGIT_SELLER, constraints)
    assert result["decision"] == "proceed"


def test_scam_seller_blocks_even_a_perfect_deal():
    result = evaluate_purchase(_offer("bag_offer_b.html"), SCAM_SELLER, CONSTRAINTS)
    assert _status(result, "seller_identity") == "unmet"
    assert result["decision"] == "do_not_buy"


def test_unverifiable_price_escalates():
    offer = {"price": None, "currency": None, "availability": None,
             "shipping_cost": None, "return_days": None,
             "returns_accepted": None, "seller_country": None, "evidence": []}
    result = evaluate_purchase(offer, LEGIT_SELLER, CONSTRAINTS)
    assert _status(result, "verifiable_amount") == "unknown"
    assert _status(result, "budget") == "unknown"
    assert result["decision"] == "ask_user"


def test_over_budget_is_unmet():
    constraints = dict(CONSTRAINTS, max_total=150)
    result = evaluate_purchase(_offer("bag_offer_b.html"), LEGIT_SELLER, constraints)
    assert _status(result, "budget") == "unmet"
    assert result["decision"] == "ask_user"


def test_parse_policy_text_returns_window():
    facts = parse_policy_text("<html><body><p>You may return items within 45 days of delivery.</p></body></html>")
    assert facts["return_days"] == 45
    assert facts["returns_accepted"] is True


def test_parse_policy_text_no_returns():
    facts = parse_policy_text("<html><body><p>All sales final. No returns.</p></body></html>")
    assert facts["returns_accepted"] is False


def test_urgency_ignores_script_bundles():
    from trust_mcp.signals import html_signals
    html = ('<html><head><script>var countdown="hurry, offer ends soon";</script></head>'
            '<body><a href="/contact">Contact</a><a href="/returns">Returns</a></body></html>')
    names = {s["signal"] for s in html_signals(html)}
    assert "urgency_language" not in names


def test_parse_policy_text_nomatic_style():
    # Real-world phrasing: window stated as "30 days from delivery",
    # with a non-returnable-exceptions section later on the page.
    html = ("<html><body><p>Return Window: You have 30 days from your delivery "
            "date to start a return or exchange. Returns initiated after the "
            "30-day window are not accepted.</p><p>Final Sale & Non-Returnable "
            "Items: gift cards, clearance items.</p></body></html>")
    facts = parse_policy_text(html)
    assert facts["returns_accepted"] is True
    assert facts["return_days"] == 30
