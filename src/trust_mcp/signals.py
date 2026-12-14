"""Trust signals for online stores — extraction only, no scoring here.

Every signal is a dict: {"signal": str, "effect": int, "detail": str}
where effect is the point contribution to the trust score (see scoring.py).
Fetchers fail soft: an unreachable source yields an "unknown" signal with
effect 0 instead of raising, so a partial check still returns a verdict.
No API keys are required for any signal in this module.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import ssl
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

UA = "trust-mcp/0.1 (+https://github.com/mohammad-abbasi-sh/trust-mcp)"
TIMEOUT = httpx.Timeout(10.0, connect=5.0)

BRANDS = (
    "paypal", "amazon", "apple", "microsoft", "google", "netflix",
    "nike", "adidas", "ikea", "walmart", "target", "bestbuy",
    "ebay", "aliexpress", "shein", "zara", "hm", "booking",
    "airbnb", "spotify", "steam", "binance", "coinbase",
)
SHORTENERS = {
    "bit.ly", "tinyurl.com", "t.co", "goo.gl", "rb.gy", "cutt.ly",
    "shorturl.at", "is.gd", "ow.ly", "buff.ly", "rebrand.ly",
}
RISKY_TLDS = {
    "top", "xyz", "click", "icu", "buzz", "work", "live", "online",
    "site", "website", "store", "shop", "fun", "monster", "quest",
}


def _sig(signal: str, effect: int, detail: str) -> dict:
    return {"signal": signal, "effect": effect, "detail": detail}


def _client(**kwargs) -> httpx.Client:
    """httpx client that survives malformed proxy env vars in sandboxes.

    Prefers the system CA bundle when present so corporate/sandbox TLS
    proxies with a locally installed CA verify correctly.
    """
    import os

    if os.path.exists("/etc/ssl/certs/ca-certificates.crt"):
        kwargs.setdefault("verify", "/etc/ssl/certs/ca-certificates.crt")
    try:
        return httpx.Client(timeout=TIMEOUT, **kwargs)
    except Exception:
        # Malformed NO_PROXY/proxy env (seen in some sandboxes): retry
        # with the proxy taken explicitly from the environment.
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        return httpx.Client(timeout=TIMEOUT, trust_env=False, proxy=proxy, **kwargs)


def normalize_target(raw: str) -> tuple[str, str]:
    """Return (domain, url) from a bare domain or a full URL."""
    raw = (raw or "").strip()
    if not raw:
        raise ValueError("empty store URL/domain")
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise ValueError(f"could not parse a host from {raw!r}")
    return host, raw


def registrable_domain(host: str) -> str:
    """Best-effort registrable domain (last two labels; three for co.uk style)."""
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    if parts[-2] in {"co", "com", "org", "net", "ac", "gov"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def url_signals(raw: str) -> list[dict]:
    host, url = normalize_target(raw)
    out: list[dict] = []
    reg = registrable_domain(host)
    labels = host.split(".")
    subdomains = labels[: len(labels) - len(reg.split("."))]

    try:
        ipaddress.ip_address(host)
        out.append(_sig("ip_host", -18, "Store is served from a raw IP address, not a domain"))
    except ValueError:
        pass

    if host in SHORTENERS or reg in SHORTENERS:
        out.append(_sig("url_shortener", -12, "Link uses a URL shortener that hides the real store"))

    if "xn--" in host:
        out.append(_sig("punycode_domain", -10, "Punycode domain — possible lookalike/impersonation domain"))

    if "@" in urlparse(url).netloc:
        out.append(_sig("at_sign_in_url", -15, "URL contains '@', a classic phishing trick to hide the real host"))

    for brand in BRANDS:
        if brand in subdomains and brand not in reg:
            out.append(_sig(
                "brand_impersonation", -20,
                f"Brand name '{brand}' appears in a subdomain of unrelated domain {reg}",
            ))
            break

    tld = labels[-1]
    if tld in RISKY_TLDS:
        out.append(_sig("risky_tld", -6, f"Top-level domain .{tld} is disproportionately used by scam stores"))

    name = reg.split(".")[0]
    if name.count("-") >= 3:
        out.append(_sig("many_hyphens", -6, "Domain name contains 3+ hyphens, common in throwaway scam domains"))
    digits = sum(ch.isdigit() for ch in name)
    if digits >= 4:
        out.append(_sig("many_digits", -4, "Domain name contains 4+ digits, common in throwaway scam domains"))
    if len(subdomains) >= 3:
        out.append(_sig("deep_subdomains", -5, "Unusually deep subdomain chain"))
    return out


def domain_age_signal(domain: str, client: httpx.Client | None = None) -> dict:
    """Domain registration age via RDAP (no key required)."""
    reg = registrable_domain(domain)
    own = client is None
    client = client or _client(headers={"User-Agent": UA}, follow_redirects=True)
    try:
        resp = client.get(f"https://rdap.org/domain/{reg}")
        if resp.status_code != 200:
            return _sig("domain_age", 0, f"Registration date unknown (RDAP HTTP {resp.status_code})")
        events = resp.json().get("events", [])
        registered = next((e["eventDate"] for e in events if e.get("eventAction") == "registration"), None)
        if not registered:
            return _sig("domain_age", 0, "Registration date unknown (no RDAP registration event)")
        when = datetime.fromisoformat(registered.replace("Z", "+00:00"))
        days = (datetime.now(timezone.utc) - when).days
    except Exception as exc:  # fail soft
        return _sig("domain_age", 0, f"Registration date unknown ({type(exc).__name__})")
    finally:
        if own:
            client.close()

    years = days / 365.25
    if days >= 5 * 365:
        effect = 20
    elif days >= 2 * 365:
        effect = 14
    elif days >= 365:
        effect = 9
    elif days >= 180:
        effect = 4
    elif days >= 30:
        effect = -4
    else:
        effect = -16
    return _sig("domain_age", effect, f"Domain registered {days} days ago ({years:.1f} years)")


def dns_signals(domain: str, client: httpx.Client | None = None) -> list[dict]:
    """A/MX/SPF presence via Cloudflare DNS-over-HTTPS (no key required)."""
    reg = registrable_domain(domain)
    own = client is None
    client = client or _client(headers={"User-Agent": UA, "Accept": "application/dns-json"})
    out: list[dict] = []
    try:
        def query(name: str, qtype: str) -> list:
            r = client.get("https://cloudflare-dns.com/dns-query", params={"name": name, "type": qtype})
            if r.status_code != 200:
                return []
            return r.json().get("Answer", []) or []

        a_records = query(domain, "A") or query(domain, "AAAA")
        if a_records:
            out.append(_sig("dns_resolves", 2, "Domain resolves in DNS"))
        else:
            out.append(_sig("dns_resolves", -20, "Domain does not resolve in DNS"))

        if query(reg, "MX"):
            out.append(_sig("mx_records", 4, "Domain has mail (MX) records — a real business usually does"))
        else:
            out.append(_sig("mx_records", -3, "No mail (MX) records on the domain"))

        txt = " ".join(str(a.get("data", "")) for a in query(reg, "TXT")).lower()
        if "v=spf1" in txt:
            out.append(_sig("spf_record", 3, "Domain publishes an SPF record (mail authentication)"))
    except Exception:
        out.append(_sig("dns", 0, "DNS checks unavailable"))
    finally:
        if own:
            client.close()
    return out


def tls_signal(domain: str) -> dict:
    """TLS certificate validity and age via a direct handshake."""
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((domain, 443), timeout=6) as sock:
            with ctx.wrap_socket(sock, server_hostname=domain) as tls:
                cert = tls.getpeercert()
        not_before = datetime.strptime(cert["notBefore"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        not_after = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if now > not_after:
            return _sig("tls_certificate", -18, "TLS certificate is expired")
        age_days = (now - not_before).days
        issuer = dict(x[0] for x in cert.get("issuer", [])).get("organizationName", "unknown issuer")
        if age_days < 30:
            return _sig("tls_certificate", -4, f"TLS certificate is only {age_days} days old ({issuer})")
        return _sig("tls_certificate", 4, f"Valid TLS certificate, {age_days} days old ({issuer})")
    except ssl.SSLCertVerificationError:
        return _sig("tls_certificate", -18, "TLS certificate failed verification")
    except Exception:
        return _sig("tls_certificate", 0, "TLS check unavailable")


_TRUST_PAGES = {
    "contact": (5, ("contact", "contact-us", "get-in-touch", "customer-service")),
    "returns": (5, ("return", "refund", "returns-policy", "money-back")),
    "about": (3, ("about", "about-us", "our-story", "who-we-are")),
    "shipping": (3, ("shipping", "delivery-info", "shipping-policy")),
    "privacy": (2, ("privacy", "privacy-policy")),
    "terms": (2, ("terms", "terms-of-service", "terms-and-conditions")),
}
_PAYMENT_WORDS = ("visa", "mastercard", "amex", "american express", "paypal", "apple pay", "google pay", "klarna")
_CRYPTO_ONLY = ("bitcoin only", "crypto only", "wire transfer only", "gift cards only", "pay with bitcoin", "usdt")
_URGENCY = ("only a few left", "almost sold out", "offer ends soon", "hurry", "countdown", "limited time only", "act now")
_SOCIAL = ("instagram.com", "facebook.com", "twitter.com", "x.com", "tiktok.com", "youtube.com", "linkedin.com")


def html_signals(html: str) -> list[dict]:
    """Trust signals extracted from homepage HTML (pure function, testable)."""
    out: list[dict] = []
    visible = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    low = visible.lower()

    hrefs = " ".join(re.findall(r'href=["\']([^"\']+)["\']', html.lower()))
    for page, (points, needles) in _TRUST_PAGES.items():
        if any(n in hrefs for n in needles):
            out.append(_sig(f"page_{page}", points, f"Site links to a {page} page"))
    if not any(n in hrefs for n in _TRUST_PAGES["contact"][1]):
        out.append(_sig("page_contact_missing", -6, "No contact page linked from the homepage"))
    if not any(n in hrefs for n in _TRUST_PAGES["returns"][1]):
        out.append(_sig("page_returns_missing", -5, "No returns/refund policy linked from the homepage"))

    if re.search(r"\b\d{1,5}\s+[A-Z][a-z]+\s+(street|st\.|road|rd\.|avenue|ave\.|boulevard|lane|drive)\b", visible, re.I):
        out.append(_sig("physical_address", 4, "A physical street address appears on the homepage"))
    if re.search(r"(\+\d{1,3}[\s-]?)?(\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}", visible):
        out.append(_sig("phone_number", 3, "A phone number appears on the homepage"))
    if any(s in low for s in _SOCIAL):
        out.append(_sig("social_links", 3, "Site links to social media profiles"))

    if any(p in low for p in _PAYMENT_WORDS):
        out.append(_sig("mainstream_payments", 3, "Mainstream payment methods are mentioned"))
    if any(c in low for c in _CRYPTO_ONLY):
        out.append(_sig("crypto_or_wire_only", -12, "Payment language suggests crypto/wire/gift-card only — a scam hallmark"))

    discounts = [int(m) for m in re.findall(r"(\d{2,3})\s*%\s*off", low)]
    if discounts:
        worst = max(discounts)
        if worst >= 90:
            out.append(_sig("extreme_discount", -14, f"Homepage advertises {worst}% off — implausible for a real store"))
        elif worst >= 70:
            out.append(_sig("extreme_discount", -8, f"Homepage advertises {worst}% off — unusually deep discounting"))

    hits = [u for u in _URGENCY if u in low]
    if hits:
        out.append(_sig("urgency_language", -5, f"Pressure-selling language on homepage ({hits[0]!r})"))
    return out


def homepage_signals(domain: str, client: httpx.Client | None = None) -> list[dict]:
    """Fetch the homepage and extract reachability + HTML signals."""
    own = client is None
    client = client or _client(headers={"User-Agent": UA}, follow_redirects=True)
    try:
        try:
            resp = client.get(f"https://{domain}/")
        except Exception:
            resp = client.get(f"https://{domain}/")  # one retry: flaky fetch != scam signal
        final_host = (resp.url.host or "").lower()
        out: list[dict] = []
        if resp.status_code in (401, 403, 429):
            # Bot protection is common on large legitimate stores; it blocks
            # content signals but is not itself a scam indicator.
            out.append(_sig("homepage_bot_protection", -2,
                            f"Homepage blocks automated checks (HTTP {resp.status_code}); content signals unavailable"))
            return out
        if resp.status_code >= 400:
            out.append(_sig("homepage_reachable", -10, f"Homepage returned HTTP {resp.status_code}"))
            return out
        out.append(_sig("homepage_reachable", 4, f"Homepage reachable (HTTP {resp.status_code})"))
        if registrable_domain(final_host) != registrable_domain(domain):
            out.append(_sig("redirects_elsewhere", -8, f"Homepage redirects to a different domain ({final_host})"))
        out.extend(html_signals(resp.text[:1_500_000]))
        return out
    except Exception as exc:
        return [_sig("homepage_reachable", -10, f"Homepage could not be fetched ({type(exc).__name__})")]
    finally:
        if own:
            client.close()


def collect_signals(raw: str) -> tuple[str, list[dict]]:
    """Run every signal source for a store URL/domain."""
    domain, _url = normalize_target(raw)
    signals: list[dict] = []
    signals.extend(url_signals(raw))
    signals.append(domain_age_signal(domain))
    signals.extend(dns_signals(domain))
    signals.append(tls_signal(domain))
    signals.extend(homepage_signals(domain))
    return domain, signals
