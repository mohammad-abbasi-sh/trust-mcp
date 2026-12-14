"""Offline tests: scoring bands, URL signals, HTML signals, normalization."""
from pathlib import Path

from trust_mcp.scoring import score_signals
from trust_mcp.signals import (
    html_signals,
    normalize_target,
    registrable_domain,
    url_signals,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _names(signals):
    return {s["signal"] for s in signals}


def _total(signals):
    return sum(s["effect"] for s in signals)


# --- normalization -------------------------------------------------------

def test_normalize_bare_domain():
    domain, url = normalize_target("Example-Store.com")
    assert domain == "example-store.com"
    assert url.startswith("https://")


def test_normalize_full_url():
    domain, _ = normalize_target("https://shop.example.com/checkout?x=1")
    assert domain == "shop.example.com"


def test_registrable_domain():
    assert registrable_domain("shop.example.com") == "example.com"
    assert registrable_domain("shop.example.co.uk") == "example.co.uk"
    assert registrable_domain("example.com") == "example.com"


# --- URL signals ---------------------------------------------------------

def test_brand_impersonation_in_subdomain():
    signals = url_signals("https://paypal.secure-login-verify.top/checkout")
    assert "brand_impersonation" in _names(signals)
    assert _total(signals) <= -20


def test_brand_on_own_domain_is_clean():
    signals = url_signals("https://www.paypal.com/checkout")
    assert "brand_impersonation" not in _names(signals)


def test_ip_host_flagged():
    assert "ip_host" in _names(url_signals("http://185.220.101.4/pay"))


def test_punycode_flagged():
    assert "punycode_domain" in _names(url_signals("https://xn--pple-43d.com/"))


def test_shortener_flagged():
    assert "url_shortener" in _names(url_signals("https://bit.ly/3abcXYZ"))


def test_at_sign_flagged():
    assert "at_sign_in_url" in _names(url_signals("https://example.com@evil-host.xyz/pay"))


def test_clean_store_url_has_no_url_signals():
    assert url_signals("https://www.ikea.com/us/en/") == []


# --- HTML signals --------------------------------------------------------

def test_legit_store_html_scores_positive():
    signals = html_signals((FIXTURES / "legit_store.html").read_text())
    names = _names(signals)
    assert {"page_contact", "page_returns", "page_about", "physical_address",
            "phone_number", "social_links", "mainstream_payments"} <= names
    assert _total(signals) >= 25


def test_scam_store_html_scores_negative():
    signals = html_signals((FIXTURES / "scam_store.html").read_text())
    names = _names(signals)
    assert {"page_contact_missing", "page_returns_missing", "extreme_discount",
            "urgency_language", "crypto_or_wire_only"} <= names
    assert _total(signals) <= -35


# --- scoring -------------------------------------------------------------

def _fake(effect):
    return {"signal": "x", "effect": effect, "detail": ""}


def test_scoring_bands():
    assert score_signals([_fake(40)])["verdict"] == "legit_likely"
    assert score_signals([_fake(10)])["verdict"] == "probably_ok"
    assert score_signals([_fake(0)])["verdict"] == "caution"
    assert score_signals([_fake(-15)])["verdict"] == "risky"
    assert score_signals([_fake(-40)])["verdict"] == "likely_scam"


def test_scoring_clamps():
    assert score_signals([_fake(500)])["score"] == 100
    assert score_signals([_fake(-500)])["score"] == 0


def test_recommendations():
    assert score_signals([_fake(40)])["agent_recommendation"] == "proceed"
    assert score_signals([_fake(0)])["agent_recommendation"] == "ask_user_before_paying"
    assert score_signals([_fake(-40)])["agent_recommendation"] == "do_not_pay"
