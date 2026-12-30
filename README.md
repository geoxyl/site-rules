# Unified Proxy Shunt Rules (Shadowrocket + PassWall 2)

Single-source-of-truth whitelist routing repository driven by [`policy.json`](policy.json) and modular service lists in `src/`. Edit `policy.json` or `src/*.txt`, push to `main`, and GitHub Actions validates and compiles client-specific outputs into `dist/`:

| Client | Output File | Sync Method |
| --- | --- | --- |
| **Shadowrocket — Multi-Exit (`STATIC` / `STREAMING` / `PROXY`)** | `dist/shadowrocket.conf` | Remote Config URL |
| **Shadowrocket — Single-Exit (Default `PROXY` Only)** | `dist/shadowrocket-single.conf` | Remote Config URL *(no Home UI groups needed)* |
| **PassWall 2 (ImmortalWrt / OpenWrt)** | `dist/passwall2/apply_pw2_shunt.sh` | `/usr/bin/sync_pw2_rules.sh` via cron |
| **PassWall 2 (Manual Reference)** | `dist/passwall2/shunt_rules_readable.txt` | View / copy-paste in LuCI |

---

## Rule Hierarchy

Both Shadowrocket and PassWall 2 (Xray-core under `IPIfNonMatch`) evaluate domain rules **strictly top-to-bottom (first match wins)**. Every group is assigned a deterministic tier and policy in `policy.json`:

```mermaid
flowchart TD
    REQ(["Incoming Request"]) --> T0

    T0["Tier 0 · Optional Blocklist (src/reject.txt)"] -->|Match| R(["REJECT / Blackhole"])
    T0 --> T1["Tier 1 · Local, LAN, APNs & gs-loc-cn"]

    T1 -->|Match| D1(["DIRECT"])
    T1 --> T2["Tier 2 · Apple Intelligence & US AI"]

    T2 -->|Match| S(["STATIC"])
    T2 --> T3["Tier 3 · Geo-Locked Streaming"]

    T3 -->|Match| ST(["STREAMING"])
    T3 --> T4["Tier 4 · Apple News (gateway + cvws/cws/media),<br/>US App Store, iMessage Signaling (ess) & Pre-CN Overrides"]

    T4 -->|Match| P1(["PROXY"])
    T4 --> T45["Tier 4.5 · iMessage MMCS Bulk Transfer<br/>(icloud-content.com)"]

    T45 -->|Match| D2(["DIRECT"])
    T45 --> T5["Tier 5 · China Domains<br/>(.cn + Loyalsoldier direct.txt / geosite:cn)"]

    T5 -->|Match| D3(["DIRECT"])
    T5 --> T6["Tier 6 · Post-CN Apple/iCloud & Overseas<br/>(apple.com, icloud.com + proxy.txt / !cn)"]

    T6 -->|Match| P2(["PROXY"])
    T6 --> T7["Tier 7 · Private & China GeoIP<br/>(GEOIP,PRIVATE / GEOIP,CN)"]

    T7 -->|Match| D4(["DIRECT"])
    T7 --> P3(["Tier 8 · Whitelist Fallback → PROXY"])

    classDef reject fill:#cf222e,stroke:#a40e26,color:#ffffff
    classDef direct fill:#1a7f37,stroke:#116329,color:#ffffff
    classDef static fill:#8250df,stroke:#6639ba,color:#ffffff
    classDef stream fill:#bc4c00,stroke:#953800,color:#ffffff
    classDef proxy  fill:#0969da,stroke:#0550ae,color:#ffffff

    class R reject
    class D1,D2,D3,D4 direct
    class S static
    class ST stream
    class P1,P2,P3 proxy
```

> **Why Tier 4.5 sits *below* Tier 4 and *above* Tier 6:**
> - `full:gateway.icloud.com`, `full:cvws.icloud-content.com`, `full:cws.icloud-content.com`, and `full:media.icloud-content.com` (Apple News CloudKit feeds & assets) match **Tier 4 (`PROXY`)** first, so they are never shadowed by `icloud-content.com` in **Tier 4.5 (`DIRECT`)**.
> - `gateway-asset.icloud-content.com`, `uslax2.icloud-content.com`, and `pXX-content.icloud-content.com` (iMessage MMCS bulk uploads) fall through Tier 4 and match **Tier 4.5 (`DIRECT`)** directly.

---

## Repository Structure

| Path | Purpose |
| --- | --- |
| `policy.json` | Central routing manifest mapping each service group to a policy (`REJECT`, `DIRECT`, `STATIC`, `STREAMING`, `PROXY`) and tier (`pre`, `override`, `post_override`) |
| `src/reject.txt` | Optional Tier 0 blocklist (e.g., commented-out `mask.icloud.com` / `mask-h2.icloud.com` to cleanly opt out of iCloud Private Relay) |
| `src/direct_core.txt` | Tier 1 `DIRECT` rules (LAN CIDRs, `push.apple.com` APNs, `captive.apple.com`, `gs-loc-cn.apple.com`, Plex) |
| `src/ai_extra.txt` | Supplemental US AI & Apple Intelligence domains missing from upstream geosites (`apple-relay.akamaized.net`, `cp4.cloudflare.com`, `aapps.mzstatic.com`, `guzzoni.apple.com`, `smoot.apple.com`, `webpubsub.azure.com`, `client-api.arkoselabs.com`, Google AI) |
| `src/streaming_extra.txt` | Custom `STREAMING` additions (Peacock, Paramount+); upstream `netflix`/`disney`/`hulu`/`hbo`/`primevideo` are attached via `policy.json` |
| `src/apple_news.txt` | Apple News storefront, GeoServices region checks (`gspe*-ssl.ls.apple.com`, `configuration.ls.apple.com`), and CloudKit feeds (`gateway.icloud.com`, `cvws/cws/media.icloud-content.com`, `apple-cloudkit.com`) |
| `src/apple_appstore.txt` | US App Store storefront, purchase APIs, TestFlight & assets (`apps.apple.com`, `itunes.apple.com`, `testflight.apple.com`, `mzstatic.com`, `aaplimg.com`) |
| `src/apple_imessage_signaling.txt` | iMessage registration, key lookup & identity signaling (`ess.apple.com`) |
| `src/apple_bulk_direct.txt` | Tier 4.5 `DIRECT` rules for iMessage/iCloud MMCS bulk uploads (`icloud-content.com`) plus commented-out OTA/binary CDN offload toggles |
| `src/meta.txt` | Modular Meta / Facebook / Instagram / Threads group (1-line toggleable in `policy.json`) |
| `src/google_voice.txt` | Modular Google Voice domains & VoIP/STUN raw CIDRs (1-line toggleable in `policy.json`) |
| `src/proxy_overrides.txt` | Pre-CN collision overrides (`kimi.ai`, Microsoft/Outlook/Office/Bing, Google/AMP, GitHub, LinkedIn) & Telegram raw CIDRs |
| `templates/shadowrocket_general.conf` | Shadowrocket `[General]` block (2-DoH domestic DNS, proxied overseas DoH/DoT, `hijack-dns`, `block-quic = all-proxy`, `tun-excluded-routes`) |
| `scripts/build.py` | Zero-dependency Python 3 compiler with syntax, cross-policy parent-suffix shadowing, `skip-proxy` conflict, and single-exit policy validation |
| `.github/workflows/build.yml` | GitHub Actions workflow that validates and rebuilds `dist/` on pushes to `policy.json`, `src/`, `templates/`, or `scripts/` |
| `openwrt/sync_pw2_rules.sh` | ImmortalWrt cron sync script with `--retry` + jsDelivr fallback, SHA-256 verification, `/etc/config/passwall2.bak` backups, and automatic `uci revert` rollback on error |
| `dist/passwall2/manifest.sha256` | SHA-256 checksum used by `sync_pw2_rules.sh` to verify integrity and skip redundant restarts |

---

## Routing Design & Technical Reference

Key routing behaviors, protocol tradeoffs, and platform constraints shaping this rule set:

### 1. iMessage Split Routing & Bulk Media Transfer (Tier 4.5)
- **Control Plane vs. Bulk Data Plane:** iMessage push notifications use APNs (`push.apple.com` → Tier 1 `DIRECT`), registration and key lookup use `ess.apple.com` (Tier 4 `PROXY`), CloudKit token allocation uses `gateway.icloud.com` (Tier 4 `PROXY` — lightweight JSON metadata also required on `PROXY` by Apple News), and photo/video attachments transfer via Apple's MMCS edge clusters (`gateway-asset.icloud-content.com`, `uslax2.icloud-content.com`, `pXX-content.icloud-content.com`).
- **Direct Bulk Offload vs. Proxied Transfer:** Apple's `17.0.0.0/8` MMCS endpoints are directly reachable without GFW interference. Routing `icloud-content.com` through **Tier 4.5 (`DIRECT`)** avoids proxy latency and VPS bandwidth consumption on multi-MB media transfers, while keeping `full:gateway.icloud.com` and `full:cvws/cws/media.icloud-content.com` in **Tier 4 (`PROXY`)** for Apple News.
- **Client-Side Media Encoding Note:** Immediate send failures on both direct and proxied connections for specific third-party videos are typically caused by local iOS pre-send transcoding (`AVAssetExportSession` rejecting non-standard MP4/VFR streams) rather than network routing.

### 2. Apple News Routing & Regional Detection
- **CloudKit Feed Gateway (`gateway.icloud.com` → `PROXY`):** Apple News fetches channel and article feeds from CloudKit container `com.apple.news.public` via `gateway.icloud.com`. Routing `gateway.icloud.com` directly causes partial loading with *"Feed Unavailable — There may be a problem with the server or network"* on individual feeds and articles.
- **Wi-Fi Positioning Endpoint (`gs-loc-cn.apple.com` → `DIRECT`):** `gs-loc-cn.apple.com` is Apple's China Wi-Fi/Cell positioning API (`/clls/wloc`), which resolves coordinates from **nearby Wi-Fi BSSIDs in the request payload rather than exit IP**. Keeping it `DIRECT` preserves low-latency indoor positioning (Weather, Find My, Maps) without affecting Apple News region eligibility.
- **Wireless vs. Wired Regional Signals:**
  1. **Wi-Fi 802.11d Country Code (`countryd`):** Even with Location Services off, Wi-Fi-capable Apple devices read 802.11d Country IE beacons from both the connected AP and surrounding APs (wired Ethernet hosts receive no 802.11d beacons). Controlled APs should broadcast Country Code **`US`** (not `CN` or `00`); in multi-AP environments broadcasting mixed `CN`/`US` codes, `countryd` majority voting can cause intermittent region flips.
  2. **System Daemon Isolation (`bypass-system` omitted):** Leaving `bypass-system` unset in `templates/shadowrocket_general.conf` prevents Apple system daemons (`geod`, `newsd`) from bypassing the tunnel and leaking direct region checks; APNs, captive portals, and `gs-loc-cn.apple.com` are excluded explicitly via `skip-proxy` and Tier 1 `DIRECT`.
  3. **IPv6 & Tracking Protections:** Because `gspe1-ssl.ls.apple.com` serves AAAA records, unproxied LAN IPv6 can bypass IPv4-only proxy paths. Preventing direct ISP IPv6 leaks on LANs—and disabling **Limit IP Address Tracking** on Wi-Fi where needed—keeps region checks inside the proxy.
  4. **Region Cache Persistence:** `locationd`/`geod` retains an in-memory region cache that brief network toggles may not clear; rebooting the device flushes stale region state after network or router changes.
- **Exit Policy Flexibility:** `apple_news` defaults to `PROXY` (compatible with standard US proxy nodes) and can be assigned to `STATIC` in `policy.json` if a dedicated residential IP is preferred.

### 3. US App Store & TestFlight (`PROXY`)
- Apple's China CDN edge for `apps.apple.com` filters or returns empty responses for restricted US App Store apps (documented in `v2fly/domain-list-community#503`), and `testflight.apple.com` / `buy.itunes.apple.com` can stall over direct connections.
- Placing `src/apple_appstore.txt` (`apps.apple.com`, `itunes.apple.com`, `testflight.apple.com`, `beta.apple.com`, `mzstatic.com`, `aaplimg.com`) in Tier 4 `PROXY` ensures consistent US App Store access across both Shadowrocket and PassWall 2 before downstream China domain or GeoIP fallbacks run. Optional commented-out rules in `src/apple_bulk_direct.txt` allow offloading large OS update or `.ipa` binary CDNs to `DIRECT`.

### 4. Shadowrocket 50 MB Tunnel Memory Budget & Dataset Tradeoffs
iOS enforces a hard **50 MB RAM limit** (`ActiveHard 50 MB`) on `NEPacketTunnelProvider`. Because Shadowrocket runs a native C/Objective-C engine that compiles `DOMAIN-SET` into a reversed-label trie/DFA backed by an `O(1)` result cache, Loyalsoldier's core `direct.txt` + `proxy.txt` (~136k domains / ~1.87 MB raw) fits within the 50 MB ceiling as long as memory-heavy additions (such as `reject.txt` at ~222k domains / 4.76 MB, MITM HTTPS decryption, JS rewrite scripts, and full multi-MB global GeoIP databases) are omitted:
- **China Domains (Tier 5):** `DOMAIN-SUFFIX,cn,DIRECT` + Loyalsoldier `direct.txt` (**~108.6k domains / 1.44 MB**, 99.9% non-`.cn` domains), paired with `GEOIP,CN,DIRECT` (`Country-only-cn-private.mmdb`, ~278 KB). Matching domestic `.com`/`.net` domains directly at Tier 5 avoids falling through to `GEOIP,CN`, eliminating unnecessary proxied overseas DoH queries and preventing domestic/HK-edge services from misrouting to `FINAL,PROXY`.
- **Overseas Domains (Tier 6):** `apple.com`, `icloud.com` + Loyalsoldier `proxy.txt` (**~27.1k domains / 412 KB**), short-circuiting `GEOIP,CN` so common overseas domains skip local DNS lookups before `FINAL,PROXY` catches all remaining traffic (protected from DNS poisoning via `#proxy` DoH/DoT).
- **Lean Split DNS:** `direct-dns-server` and `proxy-dns-server` use two HTTP/2 DoH resolvers (`223.5.5.5` and `1.12.12.12` with `#no-h3`) to keep TLS socket and memory overhead minimal within iOS's 50 MB tunnel budget while avoiding QUIC DNS overhead.
- **Cross-Client Parity & Lean Alternative:** Both Shadowrocket (`dist/shadowrocket.conf`, `dist/shadowrocket-single.conf`) and PassWall 2 (`geosite:cn` + `geosite:geolocation-!cn`) draw from the same `Loyalsoldier/v2ray-rules-dat` upstream dataset. On memory-constrained iOS devices—or when adding MITM or large ad-block modules—`china_domain_set_url` and `proxy_domain_set_url` in `policy.json` can be swapped to lightweight lists (such as `blackmatrix7` `China_Domain.list` + `gfw.txt`, ~8.2k domains / ~114 KB) to maximize Jetsam headroom.

### 5. QUIC / UDP 443 Handling (`block-quic = all-proxy`)
- Blocking QUIC **only for proxied traffic** (`block-quic = all-proxy`) avoids TCP-over-TCP congestion stalls on YouTube, Instagram, and Apple services as well as GFW SNI-based QUIC 180-second blackholing, triggering immediate fallback to HTTP/2 over TCP/443.
- Direct Chinese HTTP/3 traffic, FaceTime (UDP 16384–16402), Google Voice VoIP (UDP 19302–19309), and WireGuard/Tailscale are unaffected. On PassWall 2, Xray outbounds using `xtls-rprx-vision` reject proxied UDP/443 natively.

### 6. Supplemental US AI & Apple Intelligence Domains
- Upstream `geosite:apple-intelligence` contains only 5 domains, and upstream `category-ai-!cn` relies on a `DOMAIN-REGEX` rule for ChatGPT async WebSockets (`*.webpubsub.azure.com`) which Shadowrocket does not evaluate.
- `src/ai_extra.txt` supplements both clients with `apple-relay.akamaized.net`, `cp4.cloudflare.com`, `aapps.mzstatic.com`, `guzzoni.apple.com`, `smoot.apple.com`, `webpubsub.azure.com`, `client-api.arkoselabs.com`, and Google AI overrides (`gemini.google.com`, `aistudio.google.com`, `notebooklm.google.com`).

---

## Shadowrocket Setup (iOS / iPadOS)

Choose the build that matches your proxy nodes:
- **Multi-Exit (`dist/shadowrocket.conf`):** Routes AI/Apple Intelligence via `STATIC`, geo-locked streaming via `STREAMING`, and general overseas traffic via `PROXY`.
- **Single-Exit (`dist/shadowrocket-single.conf`):** Automatically compiles `STATIC`, `STREAMING`, and any future custom exit policies to your default **`PROXY`** node—no custom Home UI groups required.

1. **Create persistent Home UI Groups *(Multi-Exit only — skip if using `shadowrocket-single.conf`)*:**
   On the Shadowrocket **Home** tab, ensure two server groups (or named nodes) exist with the exact case-sensitive names **`STATIC`** and **`STREAMING`**.

2. **Set the Loyalsoldier GeoLite2 database:**
   Go to **Settings → GeoLite2 Database** and set:

   ```text
   https://raw.githubusercontent.com/Loyalsoldier/geoip/release/Country-only-cn-private.mmdb
   ```

3. **Add the remote configuration URL:**
   Go to **Config → `+` (Add)** and paste **one** of:

   - **Multi-Exit (`STATIC` / `STREAMING` / `PROXY`):**
     ```text
     https://raw.githubusercontent.com/geoxyl/site-rules/refs/heads/main/dist/shadowrocket.conf
     ```
   - **Single-Exit (Default `PROXY` only):**
     ```text
     https://raw.githubusercontent.com/geoxyl/site-rules/refs/heads/main/dist/shadowrocket-single.conf
     ```

4. **Enable daily background updates:**
   Enable **Background App Refresh** for Shadowrocket in iOS Settings, then turn on daily config updates under **Shadowrocket → Settings → Update → Config**.

5. **Verify:**
   Tap the config → **Use Configuration**, reconnect Shadowrocket, open **Data → Proxy**, and confirm ChatGPT/Gemini hit `STATIC` *(or `PROXY` in single-exit)*, Netflix/Disney+ hit `STREAMING` *(or `PROXY`)*, Apple News (`gateway.icloud.com`, `cvws.icloud-content.com`)/App Store/Google hit `PROXY`, and iMessage media (`*.icloud-content.com`) & domestic sites hit `DIRECT`.

> **Transient Rule-Set Update Errors:**
> External `RULE-SET` and `DOMAIN-SET` URLs hosted on `raw.githubusercontent.com` can occasionally return transient HTTP 503 / `Invalid status` errors due to CDN throttling or regional connectivity hiccups. Triggering a manual **Update** (or retrying once connected through a proxy) resolves the error.
>
> **Note for macOS + Tailscale Users:**
> By default, `100.64.0.0/10` is included in `tun-excluded-routes` for standard iOS/iPadOS carrier CGNAT compatibility. If you load this `.conf` on macOS alongside Tailscale, edit `templates/shadowrocket_general.conf` to **remove `100.64.0.0/10` from `tun-excluded-routes`** and **add it to `skip-proxy`** instead.

---

## ImmortalWrt / PassWall 2 Setup

1. **Confirm `geosite.dat` and `geoip.dat` are current:**
   In **LuCI → Services → PassWall 2 → Rule Manage**, confirm `geosite.dat` and `geoip.dat` point to `Loyalsoldier/v2ray-rules-dat` and `Loyalsoldier/geoip`, then click **Manual Update**.

2. **SSH into your ImmortalWrt router and back up your existing config:**

   ```sh
   cp /etc/config/passwall2 /etc/config/passwall2.before-sync.bak
   ```

3. **Install or update the auto-sync script:**

   ```sh
   curl -fsSL --retry 3 --retry-delay 2 https://raw.githubusercontent.com/geoxyl/site-rules/refs/heads/main/openwrt/sync_pw2_rules.sh -o /usr/bin/sync_pw2_rules.sh \
     || curl -fsSL https://cdn.jsdelivr.net/gh/geoxyl/site-rules@main/openwrt/sync_pw2_rules.sh -o /usr/bin/sync_pw2_rules.sh
   chmod +x /usr/bin/sync_pw2_rules.sh
   ```

   *(The script itself also retries and automatically falls back to `cdn.jsdelivr.net` if `raw.githubusercontent.com` returns transient 503 errors. If your GitHub username or repository name differs from `geoxyl/site-rules`, edit `REPO="..."` at the top of `/usr/bin/sync_pw2_rules.sh`.)*

4. **Run the sync:**

   ```sh
   /usr/bin/sync_pw2_rules.sh --force
   ```

   Verify with `uci show passwall2 | grep '\.remarks='` that all 7 rules (`1_DIRECT_Overrides` through `7_DIRECT_CN_GeoIP`) exist, and check `logread -e pw2-sync` to confirm SHA-256 validation passed.

5. **Confirm the 7 Shunt node bindings in LuCI:**
   Open **LuCI → Services → PassWall 2 → Node List → edit your Shunt node**:
   - Set **Domain Strategy** to **`IPIfNonMatch`** and **Default** to your **`PROXY`** node.
   - Bind the 7 stable UCI shunt rules (`SR_1_Direct` .. `SR_7_CN_GeoIP` persist across sync updates without requiring LuCI re-binding):
     - `1_DIRECT_Overrides` (`SR_1_Direct`) → `Direct`
     - `2_STATIC_AI_Overrides` (`SR_2_Static`) → `STATIC` node
     - `3_STREAMING_GeoIP` (`SR_3_Streaming`) → `STREAMING` node
     - `4_PROXY_Overrides` (`SR_4_Proxy`) → `PROXY` (or `Default`)
     - `5_DIRECT_AppleBulk_CN` (`SR_5_CN_Direct`) → `Direct` *(includes Tier 4.5 Apple bulk transfer + `geosite:cn`)*
     - `6_PROXY_Overseas_Geosite` (`SR_6_Overseas_Proxy`) → `PROXY` (or `Default`) *(includes post-CN `apple.com`/`icloud.com` + `geosite:geolocation-!cn`)*
     - `7_DIRECT_CN_GeoIP` (`SR_7_CN_GeoIP`) → `Direct`
   - *(Optional)* If you ever uncomment rules in `src/reject.txt`, `apply_pw2_shunt.sh` will create `0_REJECT_Block` (`SR_0_Reject`)—bind it to `Blackhole` above `SR_1_Direct`.
   - Click **Save & Apply**.

6. **Schedule automatic sync via cron (daily at 04:15 AM):**

   ```sh
   crontab -l 2>/dev/null | grep -v sync_pw2_rules.sh > /tmp/cron.tmp || true
   echo "15 4 * * * /usr/bin/sync_pw2_rules.sh" >> /tmp/cron.tmp
   crontab /tmp/cron.tmp && rm -f /tmp/cron.tmp
   /etc/init.d/cron restart
   ```

---

## How to Modify Rules & Policies

Never edit files inside `dist/` directly—GitHub Actions overwrites them on every build.

### `src/*.txt` Syntax
- `example.com` — Suffix match (`DOMAIN-SUFFIX,example.com` / `domain:example.com`)
- `full:sub.example.com` — Exact host match (`DOMAIN,sub.example.com` / `full:sub.example.com`)
- `192.168.0.0/16` — IP CIDR (`IP-CIDR,...,no-resolve` / PassWall 2 `ip_list`)
- `# comment` — Comment / temporarily disabled rule

### Common One-Line Policy Edits (via `policy.json`)
- **Route US AI / Apple Intelligence via `PROXY`:** Change `"policy": "STATIC"` → `"policy": "PROXY"` under `"id": "ai_us"` in `policy.json`. (`SR_2_Static` cleanly empties out without breaking LuCI.)
- **Pin Apple News, Meta, or Google Voice to `STATIC`:** Change `"policy": "PROXY"` → `"policy": "STATIC"` under `"apple_news"`, `"meta"`, or `"google_voice"` in `policy.json`.
- **Route iMessage bulk media transfer via `PROXY`:** Change `"policy": "DIRECT"` → `"policy": "PROXY"` under `"apple_bulk_direct"` in `policy.json`.
- **Enable Tier 0 `REJECT` (e.g., disable iCloud Private Relay):** Uncomment `full:mask.icloud.com` / `full:mask-h2.icloud.com` in `src/reject.txt`.
- **Add a new upstream geosite (e.g., TikTok or Spotify):** Append a `{"tag": "...", "url": "..."}` entry to the appropriate group's `"geosites"` array in `policy.json`.

### Built-In CI Safety Nets (`scripts/build.py`)
Every build runs four fail-fast validations before writing `dist/`:
1. **Strict Syntax Check:** Rejects malformed domains, exact hosts, or IP CIDRs.
2. **Cross-Policy Shadowing Check:** Fails if a higher-priority suffix rule would shadow a lower-priority rule with a different policy (e.g., placing `icloud-content.com -> DIRECT` above `full:cvws.icloud-content.com -> PROXY`).
3. **`skip-proxy` Conflict Check:** Fails if any hostname bypassed in `templates/shadowrocket_general.conf` conflicts with a `PROXY`/`STATIC`/`STREAMING`/`REJECT` rule.
4. **Single-Exit Policy Check:** Fails if any active rule in `dist/shadowrocket-single.conf` references a non-builtin policy (anything other than `DIRECT`, `PROXY`, or `REJECT`).

---

## Architecture Notes: Shadowrocket vs. PassWall 2

Although both clients compile from the same `policy.json` + `src/*.txt`, their engines differ at the transport layer:

| Mechanism | Shadowrocket (iOS / iPadOS) | PassWall 2 (ImmortalWrt / Xray-core) | Practical Impact |
| --- | --- | --- | --- |
| **Rule Evaluation Order** | Strictly linear, top-to-bottom. First match wins; any IP/`GEOIP` rule without `no-resolve` triggers DNS immediately. | Under `IPIfNonMatch`, Xray evaluates **all domain rules top-to-bottom first** (first match wins). Only if zero domain rules match does it resolve DNS and run a second pass for IP/`geoip` rules. | Both engines require narrow exceptions (e.g., `full:cvws.icloud-content.com`) to sit *above* broad opposite-policy suffixes (`icloud-content.com`). |
| **DNS Resolution Timing** | Intercepts DNS inside the app, runs 2-DoH direct DNS lazily, and skips local DNS for `PROXY`-matched domain rules. | LAN clients resolve DNS through `dnsmasq`/Xray *before* packets hit `nftables` TProxy; Xray relies on **TLS/HTTP sniffing** to recover hostnames. | Shadowrocket manages DNS via `[General]`; PassWall 2 relies on router DNS & sniffing (disable direct LAN IPv6 leaks). |
| **Domain Dataset Weight** | Runs inside iOS's 50 MB tunnel sandbox: uses Loyalsoldier `DOMAIN-SET` (`direct.txt` ~108.6k + `proxy.txt` ~27.1k) and compact `Country-only-cn-private.mmdb` (~278 KB), with no MITM or large ad-block lists. | Runs on router with compiled binary `geosite.dat` / `geoip.dat` (`geosite:cn` + `geosite:geolocation-!cn`). | Near-1:1 routing parity across both clients from the same upstream dataset; `policy.json` allows swapping to lightweight lists when extra iOS memory headroom is needed. |
| **QUIC / UDP Handling** | Controlled globally via `block-quic = all-proxy` and `udp-policy-not-supported-behaviour = REJECT`. | Outbounds using `xtls-rprx-vision` drop proxied UDP/443 natively; non-Vision nodes can add a post-`DIRECT` `udp:443` Blackhole rule. | Both avoid TCP-over-TCP QUIC stalls without stripping HTTP/3 from direct domestic sites. |
