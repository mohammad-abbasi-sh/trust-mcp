<!-- mcp-name: io.github.mohammad-abbasi-sh/trust-mcp -->

# trust-mcp — should the agent make this purchase?

A store trust score is not the decision an agent faces at checkout. Two
stores can both be legitimate while only one deal fits the user: the $145
bag with $25 shipping and no returns, or the $160 bag with free shipping
and 30-day returns — for a user who said "under $170, and I must be able
to return it", only the second works, and if import costs are unconfirmed
the agent must know exactly which constraint is still unverified.

**trust-mcp** is the pre-checkout decision layer. The agent sends the offer
URL, the destination country, and the user's constraints; it gets back an
executable decision — `proceed`, `ask_user`, or `do_not_buy` — with
per-constraint checks (seller identity, verifiable total until purchase,
budget, import costs, returns), each marked **met / unmet / unknown / warning** with
evidence from the offer page, the seller's returns/shipping policy pages,
and the time of the check. Unknown means unverified, never assumed safe;
a warning (e.g. import VAT may apply under the EU €150 duty relief) is
surfaced without blocking the purchase.

No API keys. No account. Read-only.

## Tools

| Tool | What it does |
|---|---|
| `trust_check_purchase` | **The checkout decision**: offer URL + destination + user constraints → proceed / ask_user / do_not_buy with evidence |
| `trust_check_store` | Seller legitimacy check (0–100 score) for a store domain/URL |
| `trust_check_url` | Same check plus URL-level scam tricks (brand-in-subdomain, punycode lookalikes, IP hosts, shorteners, `@` host hiding, risky TLDs) |
| `trust_health` | Server name, version, tool list |

## Signals

Every point is explained in the response — the score is transparent, never
a black box:

- **Domain age** (RDAP) — scam stores are usually days old; real ones are years old
- **DNS setup** — resolution, mail (MX) records, SPF
- **TLS certificate** — validity and age
- **Site content** — contact / returns / about / shipping / privacy / terms pages, physical address, phone, social profiles, mainstream payment methods
- **Scam patterns** — extreme-discount claims (70–95% off), pressure-selling language, crypto/wire/gift-card-only payment language, missing contact or returns pages
- **Impersonation tricks** — brand names in subdomains of unrelated domains, punycode, IP hosts, URL shorteners, risky TLDs, throwaway-domain shapes

Example verdicts from live checks: `ikea.com` → **88, legit_likely, proceed**
(domain registered 31 years ago). A `paypal.*.top` lookalike → **0,
likely_scam, do_not_pay**.

Scores summarize public signals; they are not a guarantee that a store is
safe or unsafe. When the recommendation is `ask_user_before_paying` or
stronger, the agent should show the user the negative signals before paying.

## Install

```bash
uvx trust-mcp
# or
pip install trust-mcp && trust-mcp
```

MCP client config (Claude Code, Cursor, etc.):

```json
{
  "mcpServers": {
    "trust": {
      "command": "uvx",
      "args": ["trust-mcp"]
    }
  }
}
```

Then tell your agent: *"Before buying from any store I haven't vouched for,
check it with trust_check_store and show me the verdict."*

## Architecture: one database, one MCP

No thousands of pages. Agents connect to one MCP; behind it sits one
database. A fresh store record answers instantly from the database; a
missing or stale one triggers a live check whose result is saved — every
agent makes the hub richer for the next. Every check is logged, seeding
the decision/outcome history (delivered? final amount? return honored?)
that becomes the hub's moat.

## Roadmap

- Decision + outcome history: with user consent or commerce partners, learn
  whether orders actually arrived, what the final amount was, and whether
  returns were honored — which seller promises hold in practice
- Price-truth checks (is this discount real?) and valid coupon lookup
- Review-signal aggregation and known-scam blocklist feeds

Built for agent teams: the customer is whoever owns the user's shopping
experience, so the model stays aligned — sellers cannot buy a better verdict.

## License

PolyForm Noncommercial 1.0.0 — see [LICENSE](LICENSE). Commercial use:
contact the author.

Built by Mohammad Abbasi ([mohammad-abbasi-sh](https://github.com/mohammad-abbasi-sh)) — [almanibama.ir](https://almanibama.ir) · [mabbasi.ir](https://mabbasi.ir)
