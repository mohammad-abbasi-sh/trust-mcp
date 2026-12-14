"""Purchase-decision tests, built on the two-bags scenario:

A: $145 bag + $25 shipping, no returns. B: $160, free shipping, 30-day
returns. User constraint: under $170 total and must be returnable.
Both sellers are trustworthy — only B fits the deal.
"""
from pathlib import Path

from trust_mcp.purchase import evaluate_purchase, extract_offer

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


def test_bag_b_fits_but_import_unknown():
    result = evaluate_purchase(_offer("bag_offer_b.html"), LEGIT_SELLER, CONSTRAINTS)
    assert result["verifiable_total"] == 160.0
    assert _status(result, "budget") == "met"
    assert _status(result, "returns") == "met"
    assert _status(result, "import_costs") == "unknown"
    assert result["decision"] == "ask_user"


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
