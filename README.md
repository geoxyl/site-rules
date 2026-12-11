# Unified Proxy Shunt Rules (Shadowrocket + PassWall 2)

Single-source-of-truth proxy routing repository. Edit plain-text rules in `src/`, push to `main`, and GitHub Actions automatically compiles platform-specific outputs into `dist/`:

| Client | Output File | Sync Method |
| --- | --- | --- |
| **Shadowrocket (Lean — Recommended)** | `dist/shadowrocket-lean.conf` | Remote Config URL |
| **Shadowrocket (Full / Fast-Path)** | `dist/shadowrocket-full.conf` | Remote Config URL |
| **PassWall 2 (ImmortalWrt)** | `dist/passwall2/apply_pw2_shunt.sh` | `/usr/bin/sync_pw2_rules.sh` via cron |
| **PassWall 2 (Manual Reference)** | `dist/passwall2/shunt_rules_readable.txt` | View / copy-paste in LuCI |

---

## Repository Structure

| Path | Purpose |
| --- | --- |
| `src/01_direct_overrides.txt` | Mandatory `DIRECT` rules (Apple system/APNs, Tesla CN, Plex, niche China corporates, LAN CIDRs) |
| `src/01_direct_fastpath.txt` | Optional China fast-path domains (compiled **only** into `shadowrocket-full.conf`) |
| `src/02_static_ai_news.txt` | `STATIC` rules (Apple News, Google AI overrides, plus commented-out `# Meta` & `# Google Voice` toggles) |
| `src/02_static_fastpath.txt` | Optional US AI fast-path domains (`shadowrocket-full.conf` only) |
| `src/03_streaming.txt` | Custom `STREAMING` rules (Peacock, Paramount+; Netflix/Disney+/Hulu/HBO/Prime Video lists are added automatically) |
| `src/03_streaming_fastpath.txt` | Optional Netflix fast-path domains (`shadowrocket-full.conf` only) |
| `src/04_proxy_overrides.txt` | Mandatory pre-CN `PROXY` overrides (Apple/iCloud global, `kimi.ai`, Google/AMP, GitHub, Microsoft/Bing, LinkedIn, Telegram & Google Voice CIDRs) |
| `src/04_proxy_fastpath.txt` | Optional global fast-path domains (`shadowrocket-full.conf` only) |
| `templates/shadowrocket_general.conf` | Shadowrocket `[General]` block (split DoT/DoH, `hijack-dns`, `block-quic`, `tun-excluded-routes`) |
| `scripts/build.py` | Zero-dependency Python 3 compiler with syntax validation and automatic top-down deduplication |
| `.github/workflows/build.yml` | GitHub Actions workflow that rebuilds and commits `dist/` on every push to `main` |
| `openwrt/sync_pw2_rules.sh` | ImmortalWrt cron sync script with SHA-256 verification and automatic `/etc/config/passwall2.bak` backups |
| `dist/passwall2/manifest.sha256` | SHA-256 checksum used by `sync_pw2_rules.sh` to skip redundant restarts |

---

## Shadowrocket Setup (iOS / iPadOS)

1. **Create persistent Home UI Groups** (so remote config updates never reset your node picks):
  On the Shadowrocket **Home** tab, ensure two server groups (or named nodes) exist with the exact case-sensitive names **`STATIC`** and **`STREAMING`**.
  
2. **Set the Loyalsoldier GeoLite2 database:**
  Go to **Settings → GeoLite2 Database** and set:
  
  ```text
  https://raw.githubusercontent.com/Loyalsoldier/geoip/release/Country-only-cn-private.mmdb
  ```
  
3. **Add the remote configuration URL:**
  Go to **Config → `+` (Add)** and paste your preferred variant:
  
  - **Lean (Recommended):**
    `https://raw.githubusercontent.com/geoxyl/site-rules/refs/heads/main/dist/shadowrocket-lean.conf`
  - **Full / Fast-Path:**
    `https://raw.githubusercontent.com/geoxyl/site-rules/refs/heads/main/dist/shadowrocket-full.conf`
4. **Enable daily background updates:**
  Enable **Background App Refresh** for Shadowrocket in iOS Settings, then turn on daily config updates under **Shadowrocket → Settings → Update → Config**.
  
5. **Verify:**
  Tap the new `.conf` → **Use Configuration**, reconnect Shadowrocket, open **Data → Proxy**, and confirm ChatGPT/Gemini hit `STATIC`, Netflix/Disney+ hit `STREAMING`, Instagram/Google Voice hit `PROXY`, and domestic sites (`cmhk.com`, `sinotrans.com`) hit `DIRECT`.
  

> **Note for macOS + Tailscale Users:**
> By default, `100.64.0.0/10` is included in `tun-excluded-routes` for standard iOS/iPadOS carrier CGNAT compatibility. If you load this `.conf` on macOS alongside Tailscale, edit `templates/shadowrocket_general.conf` to **remove `100.64.0.0/10` from `tun-excluded-routes`** and **add it to `skip-proxy`** instead. This prevents Shadowrocket's `en0` route from hijacking Tailscale's `utun` interface.

---

## ImmortalWrt / PassWall 2 Setup

1. **Confirm `geosite.dat` and `geoip.dat` are current:**
  In **LuCI → Services → PassWall 2 → Rule Manage**, confirm `geosite.dat` and `geoip.dat` point to `Loyalsoldier/v2ray-rules-dat` and `Loyalsoldier/geoip`, then click **Manual Update**.
  
2. **SSH into your ImmortalWrt router and back up your existing config:**
  
  ```sh
  cp /etc/config/passwall2 /etc/config/passwall2.before-sync.bak
  ```
  
3. **Install the auto-sync script:**
  
  ```sh
  curl -fsSL https://raw.githubusercontent.com/geoxyl/site-rules/refs/heads/main/openwrt/sync_pw2_rules.sh -o /u
sr/bin/sync_pw2_rules.sh
  chmod +x /usr/bin/sync_pw2_rules.sh
  ```
  
  *(If your GitHub username or repository name differs from `geoxyl/shunt-rules`, edit `REPO="..."` at the top of `/usr/bin/sync_pw2_rules.sh`.)*
  
4. **Run the initial sync:**
  
  ```sh
  /usr/bin/sync_pw2_rules.sh --force
  ```
  
  Verify with `uci show passwall2 | grep '\.remarks='` that all 7 rules (`1_DIRECT_Overrides` through `7_DIRECT_CN_GeoIP`) exist, and check `logread -e pw2-sync` to confirm SHA-256 validation passed.
  
5. **Bind the 7 rules to your Shunt node once in LuCI:**
  Open **LuCI → Services → PassWall 2 → Node List → edit your Shunt node**:
  
  - Set **Domain Strategy** to **`IPIfNonMatch`** and **Default** to your **`PROXY`** node.
  - Assign the 7 rules as follows (and remove/unbind any obsolete old shunt rules so they do not shadow the new ones):
    - `1_DIRECT_Overrides` (`SR_1_Direct`) → `Direct`
    - `2_STATIC_AI_News` (`SR_2_Static`) → `STATIC` node
    - `3_STREAMING_GeoIP` (`SR_3_Streaming`) → `STREAMING` node
    - `4_PROXY_Overrides` (`SR_4_Proxy`) → `PROXY` (or `Default`)
    - `5_DIRECT_CN_Geosite` (`SR_5_CN_Direct`) → `Direct`
    - `6_PROXY_Overseas_Geosite` (`SR_6_Overseas_Proxy`) → `PROXY` (or `Default`)
    - `7_DIRECT_CN_GeoIP` (`SR_7_CN_GeoIP`) → `Direct`
  - Click **Save & Apply**. Future syncs update those exact UCI IDs in place, so your node bindings remain intact.
6. **Schedule automatic sync via cron (daily at 04:15 AM):**
  
  ```sh
  crontab -l 2>/dev/null | grep -v sync_pw2_rules.sh > /tmp/cron.tmp || true
  echo "15 4 * * * /usr/bin/sync_pw2_rules.sh" >> /tmp/cron.tmp
  crontab /tmp/cron.tmp && rm -f /tmp/cron.tmp
  /etc/init.d/cron restart
  ```
  
  Run `crontab -l` to confirm the job is saved, and check **PassWall 2 → Log** to confirm Xray starts cleanly with zero `geosite` errors.
  

---

## Rule Syntax & How to Modify Rules

Never edit files inside `dist/` directly—GitHub Actions overwrites them on every build. Edit only `src/`, `templates/`, or `scripts/build.py` (via GitHub's web editor or local Git):

### `src/*.txt` Syntax

- `example.com` — Suffix match (`DOMAIN-SUFFIX,example.com` / `domain:example.com`)
- `full:sub.example.com` — Exact host match (`DOMAIN,sub.example.com` / `full:sub.example.com`)
- `192.168.0.0/16` — IP CIDR (`IP-CIDR,...,no-resolve` / PassWall 2 `ip_list`)
- `# comment` — Comment / temporarily disabled rule

### Common Edits

- **Add a domestic override:** Add to `src/01_direct_overrides.txt`.
- **Add an overseas override blocked by `geosite:cn`:** Add to `src/04_proxy_overrides.txt`.
- **Move Meta or Google Voice to `STATIC`:** Uncomment their blocks in `src/02_static_ai_news.txt` and commit. `scripts/build.py` automatically deduplicates matching entries (`telephony.goog`, `74.125.*`, Meta domains) out of Section 4 across both Shadowrocket and PassWall 2.
- **Change Shadowrocket DNS, QUIC, or `tun-excluded-routes`:** Edit `templates/shadowrocket_general.conf` and commit (PassWall 2 is unaffected).
- **Add or swap an upstream geosite category (e.g., TikTok or Spotify):** Add a `(geosite_tag, metacubex_classical_url)` tuple to `STATIC_GEOSITES` or `STREAMING_GEOSITES` in `scripts/build.py` and commit.
- **Propagate immediately:** Wait ~15 seconds for GitHub Actions to commit `dist/`, then tap **Update Configuration** in Shadowrocket and/or run `/usr/bin/sync_pw2_rules.sh` on ImmortalWrt.
- **Validation safety net:** If a malformed domain or CIDR slips into `src/*.txt`, `scripts/build.py` fails fast and aborts the GitHub Action before modifying `dist/`.

---

## Architecture Notes: Shadowrocket vs. PassWall 2

Although both clients share the same routing intent (`src/*.txt`) and Loyalsoldier `geosite`/`geoip` datasets, their compiled configs are intentionally **not** 1:1 identical at the engine layer. Shadowrocket runs as an on-device VPN tunnel (`NEPacketTunnelProvider`), whereas PassWall 2 operates as a transparent Linux gateway (`nftables` + Xray-core):

| Mechanism | Shadowrocket (iOS / iPadOS) | PassWall 2 (ImmortalWrt / Xray-core) | Practical Impact |
| --- | --- | --- | --- |
| **Rule Evaluation Order** | Strictly linear, top-to-bottom. First match wins; any IP/`GEOIP` rule without `no-resolve` triggers DNS immediately at that line. | Under `IPIfNonMatch`, Xray evaluates **all domain rules across every shunt section first**. Only if zero domain rules match does it resolve DNS and run a second pass for IP/`geoip` rules. | Shadowrocket requires strict ordering (e.g., keeping `GEOIP,CN` at the bottom and `no-resolve` on raw CIDRs). In PassWall 2, `geoip:cn` never preempts a lower-priority domain rule unless the client connects by raw IP. |
| **DNS Resolution Timing** | Intercepts DNS inside the app, runs split DoT/DoH lazily, and skips local DNS completely for `PROXY`-matched domain rules. | LAN clients resolve DNS through `dnsmasq`/Xray *before* packets hit `nftables` TProxy; Xray relies on **TLS/HTTP sniffing** to recover hostnames. | Shadowrocket manages DNS via `[General]` (`direct-dns-server`, `dns-server`). PassWall 2 relies on router-level DNS settings and sniffing rather than `.conf` directives. |
| **Local & OS Bypass** | Must explicitly exclude LAN subnets, APNs (`push.apple.com`), captive portals, and `gs-loc-cn.apple.com` via `skip-proxy`, `tun-excluded-routes`, and Section 1. | `nftables` bypasses LAN subnets, router traffic, and broadcast/multicast in the kernel before Xray ever sees the packet. | Shadowrocket needs explicit iOS system and LAN fast-path guards; PassWall 2 handles LAN bypass at the firewall layer. |
| **List & Tag Lookup** | External `.txt`/`.list` files are flat—sub-tags cannot be subtracted inline, so `apple.com,PROXY` and `google.com,PROXY` must sit **above** `direct.txt`. | Xray natively parses compiled `geosite.dat` binary lookups (including `@cn` / `@!cn` attributes), making manual fast-path lists unnecessary. | `scripts/build.py` compiles lean + optional fast-path variants for Shadowrocket, while PassWall 2 always compiles lean native `geosite:*` / `geoip:*` rules. |
| **QUIC / UDP Handling** | Controlled globally via `block-quic = all-proxy` and `udp-policy-not-supported-behaviour = REJECT` in `[General]`. | Controlled via an explicit `udp:443` → `Blackhole` shunt rule (or firewall/node UDP settings) for proxied traffic. | QUIC fallback is handled in `templates/shadowrocket_general.conf` for Shadowrocket, and separately in LuCI/PassWall 2 if desired. |
