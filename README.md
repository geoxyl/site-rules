# Unified Proxy Shunt Rules (Shadowrocket + PassWall 2)

Single-source-of-truth proxy routing repository. Edit plain-text rules in `src/`, push to `main`, and GitHub Actions automatically compiles platform-specific outputs into `dist/`:

| Client | Output File | Sync Method |
| --- | --- | --- |
| **Shadowrocket (Recommended)** | `dist/shadowrocket-pruned.conf` | Remote Config URL |
| **Shadowrocket (Fast-Path)** | `dist/shadowrocket-full.conf` | Remote Config URL |
| **PassWall 2 (ImmortalWrt)** | `dist/passwall2/apply_pw2_shunt.sh` | `/usr/bin/sync_pw2_rules.sh` via cron |
| **PassWall 2 (Manual Reference)** | `dist/passwall2/shunt_rules_readable.txt` | View / copy-paste in LuCI |

## Rule Syntax (`src/*.txt`)

- `example.com` — Suffix match (`DOMAIN-SUFFIX,example.com` / `domain:example.com`)
- `full:sub.example.com` — Exact host match (`DOMAIN,sub.example.com` / `full:sub.example.com`)
- `192.168.0.0/16` — IP CIDR (`IP-CIDR,...,no-resolve` / PassWall 2 `ip_list`)
- `# comment` — Comment / temporarily disabled rule

Higher-priority sections automatically win: if you uncomment **Meta** or **Google Voice** in `src/02_static_ai_news.txt`, `scripts/build.py` automatically deduplicates them from `src/04_proxy_*` during compilation.

## Quick Modification Guide

1. **Add a niche domestic domain:** Add it to `src/01_direct_overrides.txt`.
2. **Add an overseas override blocked by `geosite:cn`:** Add it to `src/04_proxy_overrides.txt`.
3. **Move Meta or Google Voice to `STATIC`:** Uncomment their blocks in `src/02_static_ai_news.txt`.
4. **Commit & push to `main`** (or edit directly in GitHub's web editor) -> GitHub Actions rebuilds `dist/` in ~15 seconds.
