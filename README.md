<!-- mcp-name: io.github.mohammad-abbasi-sh/trust-mcp -->

# trust-mcp — the trust layer agents check before paying

Shopping agents can find a product and reach checkout in seconds. What they
cannot do is *smell* a scam store the way a human does — the too-cheap price,
the brand name hidden in a subdomain, the domain registered last Tuesday.

**trust-mcp** gives any MCP-capable agent that missing sense. Before paying
an unfamiliar store, the agent calls one tool and gets a **0–100 trust
score**, a verdict, every public signal behind it, and a clear
recommendation: `proceed`, `proceed_with_caution`,
`ask_user_before_paying`, `do_not_pay_without_user_confirmation`, or
`do_not_pay`.

No API keys. No account. Read-only.

## Tools

| Tool | What it does |
|---|---|
| `trust_check_store` | Full legitimacy check for a store domain/URL before buying |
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

## Roadmap

- Price-truth checks (is this discount real?) and valid coupon lookup
- Merchant verification program (stores prove identity, agents see it)
- Review-signal aggregation and known-scam blocklist feeds

## License

PolyForm Noncommercial 1.0.0 — see [LICENSE](LICENSE). Commercial use:
contact the author.

Built by Mohammad Abbasi ([mohammad-abbasi-sh](https://github.com/mohammad-abbasi-sh)) — [almanibama.ir](https://almanibama.ir) · [mabbasi.ir](https://mabbasi.ir)
