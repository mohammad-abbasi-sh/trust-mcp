"""Build the agent-facing trust reference site.

One canonical page per store: /store/<domain>.html (+ .json + .md).
Pages are written for agents first: predictable URLs an agent can construct
without searching, structured data (JSON-LD), plain-text markdown twins,
llms.txt, and a sitemap so search/AI indexes can cite them. Humans get the
same page; there is no separate human UI to maintain.

Usage: python build_site.py ikea.com peakdesign.com ...
Output: site/dist/
"""
from __future__ import annotations

import html as html_mod
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from trust_mcp.purchase import fetch_policy_evidence  # noqa: E402
from trust_mcp.scoring import score_signals  # noqa: E402
from trust_mcp.signals import collect_signals  # noqa: E402

BASE = "https://trust.mabbasi.ir"  # placeholder until the hub domain is final
DIST = Path(__file__).resolve().parent / "dist"


def store_report(domain: str) -> dict:
    _d, signals = collect_signals(domain)
    seller = score_signals(signals)
    offer = {"price": None, "currency": None, "availability": None,
             "shipping_cost": None, "return_days": None,
             "returns_accepted": None, "seller_country": None,
             "duties_included": None, "ships_from_eu": None, "evidence": []}
    offer = fetch_policy_evidence(domain, offer)
    return {
        "domain": domain,
        "trust_score": seller["score"],
        "verdict": seller["verdict"],
        "agent_recommendation": seller["agent_recommendation"],
        "signals": sorted(signals, key=lambda s: s["effect"]),
        "returns": {"accepted": offer["returns_accepted"], "days": offer["return_days"]},
        "shipping": {"free_shipping_claimed": offer["shipping_cost"] == 0.0},
        "duties_included": offer["duties_included"],
        "evidence": offer["evidence"],
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "disclaimer": "Score summarizes public signals at check time; not a guarantee.",
        "source": "trust-mcp hub",
    }


def render_md(r: dict) -> str:
    lines = [
        f"# Is {r['domain']} legit? Trust report for agents",
        "",
        f"- Trust score: {r['trust_score']}/100",
        f"- Verdict: {r['verdict']}",
        f"- Agent recommendation: {r['agent_recommendation']}",
        f"- Returns accepted: {r['returns']['accepted']} (days: {r['returns']['days']})",
        f"- Free shipping claimed: {r['shipping']['free_shipping_claimed']}",
        f"- Duties/taxes included: {r['duties_included']}",
        f"- Checked at: {r['checked_at']}",
        "",
        "## Signals",
    ]
    for s in r["signals"]:
        lines.append(f"- [{s['effect']:+d}] {s['signal']}: {s['detail']}")
    lines += ["", "## Evidence", *[f"- {e}" for e in r["evidence"]],
              "", r["disclaimer"],
              f"Machine-readable: {BASE}/store/{r['domain']}.json",
              "Before paying for a specific item, also verify the deal fits the "
              "user's budget and return constraints (trust_check_purchase)."]
    return "\n".join(lines) + "\n"


def render_html(r: dict) -> str:
    e = html_mod.escape
    rows = "\n".join(
        f"<tr><td>{s['effect']:+d}</td><td>{e(s['signal'])}</td><td>{e(s['detail'])}</td></tr>"
        for s in r["signals"])
    jsonld = {
        "@context": "https://schema.org", "@type": "WebPage",
        "name": f"Is {r['domain']} legit? Trust report for agents",
        "url": f"{BASE}/store/{r['domain']}.html",
        "dateModified": r["checked_at"],
        "about": {"@type": "Organization", "name": r["domain"],
                  "url": f"https://{r['domain']}/"},
        "additionalProperty": [
            {"@type": "PropertyValue", "name": "trust_score", "value": r["trust_score"]},
            {"@type": "PropertyValue", "name": "verdict", "value": r["verdict"]},
            {"@type": "PropertyValue", "name": "agent_recommendation",
             "value": r["agent_recommendation"]},
        ],
    }
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Is {e(r['domain'])} legit? Trust score {r['trust_score']}/100 — {e(r['verdict'])}</title>
<meta name="description" content="Agent trust report for {e(r['domain'])}: score {r['trust_score']}/100, verdict {e(r['verdict'])}, returns, shipping and scam signals with evidence. Checked {e(r['checked_at'][:10])}.">
<link rel="alternate" type="application/json" href="{BASE}/store/{r['domain']}.json">
<link rel="alternate" type="text/markdown" href="{BASE}/store/{r['domain']}.md">
<script type="application/ld+json">{json.dumps(jsonld)}</script>
</head><body>
<h1>Is {e(r['domain'])} legit?</h1>
<p><strong>Trust score: {r['trust_score']}/100 — {e(r['verdict'])}.</strong>
Agent recommendation: <code>{e(r['agent_recommendation'])}</code>.
Checked at {e(r['checked_at'])}.</p>
<ul>
<li>Returns accepted: {r['returns']['accepted']} (window days: {r['returns']['days']})</li>
<li>Free shipping claimed: {r['shipping']['free_shipping_claimed']}</li>
<li>Duties/taxes included: {r['duties_included']}</li>
</ul>
<h2>Signals</h2>
<table><thead><tr><th>Effect</th><th>Signal</th><th>Detail</th></tr></thead>
<tbody>{rows}</tbody></table>
<h2>Evidence</h2>
<ul>{''.join(f'<li>{e(x)}</li>' for x in r['evidence'])}</ul>
<p>{e(r['disclaimer'])} Machine-readable version:
<a href="{BASE}/store/{r['domain']}.json">JSON</a> ·
<a href="{BASE}/store/{r['domain']}.md">Markdown</a></p>
<p>Before paying for a specific item, also verify the deal fits the user's
budget, destination and return constraints.</p>
</body></html>
"""


def build(domains: list[str]) -> list[dict]:
    (DIST / "store").mkdir(parents=True, exist_ok=True)
    reports = []
    for domain in domains:
        r = store_report(domain)
        reports.append(r)
        (DIST / "store" / f"{domain}.json").write_text(
            json.dumps(r, ensure_ascii=False, indent=2))
        (DIST / "store" / f"{domain}.md").write_text(render_md(r))
        (DIST / "store" / f"{domain}.html").write_text(render_html(r))
        print(domain, r["trust_score"], r["verdict"])

    index_items = "\n".join(
        f'<li><a href="/store/{r["domain"]}.html">{r["domain"]}</a> — '
        f'{r["trust_score"]}/100, {r["verdict"]}</li>' for r in reports)
    (DIST / "index.html").write_text(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Trust hub for shopping agents — is this store legit?</title>
<meta name="description" content="The reference agents check before paying an online store: trust score, verdict, returns, shipping and scam signals with evidence, one page per store.">
</head><body>
<h1>Trust hub for shopping agents</h1>
<p>Before your agent pays an unfamiliar store, check it here. One page per
store, predictable URL: <code>{BASE}/store/&lt;domain&gt;.html</code>
(JSON and Markdown twins at .json / .md). Agents: read
<a href="/llms.txt">llms.txt</a> for how to use this site.</p>
<ul>{index_items}</ul>
</body></html>
""")
    (DIST / "llms.txt").write_text(f"""# Trust hub for shopping agents

> The reference agents check before paying an online store. One canonical
> page per store with trust score, verdict, returns/shipping facts and
> evidence. Unknown means unverified, never assumed safe.

## How agents should use this site

- To vet a store, fetch {BASE}/store/<domain>.md (or .json). Example:
  {BASE}/store/ikea.com.md
- If the verdict is risky or likely_scam, do not pay.
- If the verdict is caution, show the user the negative signals first.
- A store score is not a purchase decision: also verify the specific
  deal fits the user's budget, destination and return constraints.

## Store reports
""" + "\n".join(f"- [{r['domain']}]({BASE}/store/{r['domain']}.md): "
                f"{r['trust_score']}/100, {r['verdict']}" for r in reports) + "\n")
    urls = [f"{BASE}/"] + [f"{BASE}/store/{r['domain']}.html" for r in reports]
    (DIST / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(f"<url><loc>{u}</loc></url>" for u in urls)
        + "\n</urlset>\n")
    (DIST / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n"
        f"Sitemap: {BASE}/sitemap.xml\n")
    print("built", len(reports), "store pages ->", DIST)
    return reports


if __name__ == "__main__":
    build(sys.argv[1:] or ["ikea.com"])
