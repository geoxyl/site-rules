#!/usr/bin/env python3
"""
Unified Proxy Rule Compiler (Modular policy.json Architecture)
Reads routing policy from policy.json + modular rule lists from src/*.txt
+ Shadowrocket [General] template from templates/shadowrocket_general.conf
and compiles:
  - dist/shadowrocket.conf         (multi-exit: STATIC / STREAMING / PROXY)
  - dist/shadowrocket-single.conf  (single-exit: all custom proxy exits -> PROXY)
  - dist/passwall2/apply_pw2_shunt.sh
  - dist/passwall2/shunt_rules_readable.txt
  - dist/passwall2/manifest.sha256

Built-in safety checks (fail fast in GitHub Actions):
  1. Strict domain / full-host / IP CIDR syntax validation.
  2. Cross-policy parent-suffix shadowing detection (e.g. prevents a broad
     DIRECT suffix from shadowing a lower PROXY/STATIC exact host).
  3. Shadowrocket skip-proxy consistency check (prevents PROXY/STATIC domains
     from being silently bypassed in templates/shadowrocket_general.conf).
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = ROOT / "policy.json"
SRC_DIR = ROOT / "src"
TEMPLATE_DIR = ROOT / "templates"
DIST_DIR = ROOT / "dist"
PW2_DIST_DIR = DIST_DIR / "passwall2"

DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
BUILTIN_POLICIES = {"REJECT", "DIRECT", "PROXY"}
VALID_POLICIES = {"REJECT", "DIRECT", "STATIC", "STREAMING", "PROXY"}
VALID_TIERS = {"pre", "override", "post_override"}


@dataclass
class CompiledGroup:
    group_id: str
    description: str
    policy: str
    tier: str
    entries: List[Tuple[str, str]] = field(default_factory=list)
    geosites: List[Tuple[str, str]] = field(default_factory=list)  # (tag, classical_url)


def parse_src_file(filename: str) -> List[Tuple[str, str]]:
    """
    Parse a src/*.txt file into a list of (kind, value) tuples:
      ('full', 'cvws.icloud-content.com')
      ('domain', 'icloud-content.com')
      ('cidr', '192.168.0.0/16')
    Raises ValueError on malformed lines so GitHub Actions fails fast.
    """
    path = SRC_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Missing source file: {path}")

    entries: List[Tuple[str, str]] = []
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue

        if line.startswith("full:"):
            host = line[5:].strip().lower()
            if not DOMAIN_RE.match(host):
                raise ValueError(f"{filename}:{lineno}: Invalid exact host '{line}'")
            entries.append(("full", host))
            continue

        # Check IP / CIDR first
        try:
            net = ipaddress.ip_network(line, strict=False)
            entries.append(("cidr", str(net)))
            continue
        except ValueError:
            pass

        domain = line.lower()
        if domain.startswith("domain:"):
            domain = domain[7:].strip()
        if not DOMAIN_RE.match(domain):
            raise ValueError(f"{filename}:{lineno}: Invalid domain or CIDR '{line}'")
        entries.append(("domain", domain))

    return entries


def load_policy() -> Tuple[dict, List[CompiledGroup]]:
    if not POLICY_PATH.exists():
        raise FileNotFoundError(f"Missing policy manifest: {POLICY_PATH}")

    raw = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    sr_cfg = raw.get("shadowrocket", {})
    groups_raw = raw.get("groups", [])

    # Validate post_cn_proxy_domains syntax
    for d in sr_cfg.get("post_cn_proxy_domains", []):
        if not DOMAIN_RE.match(d.lower()):
            raise ValueError(f"policy.json: Invalid post_cn_proxy_domains entry '{d}'")

    groups: List[CompiledGroup] = []
    seen_ids: Set[str] = set()
    for g in groups_raw:
        gid = g["id"]
        if gid in seen_ids:
            raise ValueError(f"policy.json: Duplicate group id '{gid}'")
        seen_ids.add(gid)

        policy = g["policy"]
        tier = g["tier"]
        if policy not in VALID_POLICIES:
            raise ValueError(f"policy.json: Group '{gid}' has invalid policy '{policy}'")
        if tier not in VALID_TIERS:
            raise ValueError(f"policy.json: Group '{gid}' has invalid tier '{tier}'")

        entries: List[Tuple[str, str]] = []
        for fn in g.get("files", []):
            entries.extend(parse_src_file(fn))

        geosites: List[Tuple[str, str]] = []
        for gs in g.get("geosites", []):
            geosites.append((gs["tag"], gs["url"]))

        groups.append(
            CompiledGroup(
                group_id=gid,
                description=g.get("description", gid),
                policy=policy,
                tier=tier,
                entries=entries,
                geosites=geosites,
            )
        )

    return sr_cfg, groups


def parent_suffixes(domain: str) -> List[str]:
    """Return domain and all parent suffixes (e.g. a.b.c -> ['a.b.c', 'b.c'])."""
    parts = domain.split(".")
    return [".".join(parts[i:]) for i in range(len(parts) - 1)]


def order_groups_into_tiers(groups: List[CompiledGroup]) -> Dict[str, List[CompiledGroup]]:
    """
    Order modular groups into deterministic evaluation buckets so flipping a
    group's policy in policy.json always lands it in the exact right priority
    slot on both Shadowrocket and PassWall 2.
    """
    buckets: Dict[str, List[CompiledGroup]] = {
        "t0_reject": [],
        "t1_direct": [],
        "t2_static": [],
        "t3_streaming": [],
        "t4_proxy": [],
        "t45_post_direct": [],
    }

    for g in groups:
        if g.tier == "pre":
            if g.policy == "REJECT":
                buckets["t0_reject"].append(g)
            elif g.policy == "DIRECT":
                buckets["t1_direct"].append(g)
            else:
                raise ValueError(
                    f"policy.json: 'pre' tier group '{g.group_id}' must use REJECT or DIRECT, got '{g.policy}'"
                )
        elif g.tier == "override":
            if g.policy == "REJECT":
                buckets["t0_reject"].append(g)
            elif g.policy == "DIRECT":
                buckets["t1_direct"].append(g)
            elif g.policy == "STATIC":
                buckets["t2_static"].append(g)
            elif g.policy == "STREAMING":
                buckets["t3_streaming"].append(g)
            elif g.policy == "PROXY":
                buckets["t4_proxy"].append(g)
        elif g.tier == "post_override":
            if g.policy == "DIRECT":
                buckets["t45_post_direct"].append(g)
            elif g.policy == "PROXY":
                buckets["t4_proxy"].append(g)
            elif g.policy == "STATIC":
                buckets["t2_static"].append(g)
            elif g.policy == "STREAMING":
                buckets["t3_streaming"].append(g)
            elif g.policy == "REJECT":
                buckets["t0_reject"].append(g)

    return buckets


def validate_and_dedupe(
    buckets: Dict[str, List[CompiledGroup]],
    post_cn_proxy_domains: List[str],
) -> None:
    """
    1. Deduplicate identical entries within the same policy (top-down).
    2. Fail fast if a higher-priority suffix rule shadows a lower-priority rule
       with a DIFFERENT policy (e.g., DIRECT icloud-content.com above PROXY
       full:cvws.icloud-content.com).
    3. Fail fast if an exact duplicate appears across two different policies.
    """
    claimed_suffix: Dict[str, Tuple[str, str]] = {}  # suffix -> (policy, group_id)
    claimed_exact: Dict[Tuple[str, str], Tuple[str, str]] = {}  # (kind, val) -> (policy, group_id)

    ordered_keys = [
        "t0_reject",
        "t1_direct",
        "t2_static",
        "t3_streaming",
        "t4_proxy",
        "t45_post_direct",
    ]

    for key in ordered_keys:
        for g in buckets[key]:
            cleaned: List[Tuple[str, str]] = []
            for kind, val in g.entries:
                # Exact duplicate check
                if (kind, val) in claimed_exact:
                    prev_pol, prev_gid = claimed_exact[(kind, val)]
                    if prev_pol == g.policy:
                        continue  # harmless same-policy duplicate
                    raise ValueError(
                        f"CONFLICT: '{kind}:{val}' in group '{g.group_id}' ({g.policy}) "
                        f"is shadowed by earlier group '{prev_gid}' ({prev_pol})."
                    )

                # Parent-suffix shadowing check for domain / full entries
                if kind in ("domain", "full"):
                    for parent in parent_suffixes(val):
                        if parent in claimed_suffix:
                            prev_pol, prev_gid = claimed_suffix[parent]
                            if prev_pol != g.policy:
                                raise ValueError(
                                    f"SHADOWING ERROR: earlier group '{prev_gid}' "
                                    f"(domain:{parent} -> {prev_pol}) shadows "
                                    f"'{kind}:{val}' in group '{g.group_id}' ({g.policy}). "
                                    f"Move the narrower exception above '{prev_gid}'."
                                )

                claimed_exact[(kind, val)] = (g.policy, g.group_id)
                if kind == "domain":
                    claimed_suffix[val] = (g.policy, g.group_id)
                cleaned.append((kind, val))
            g.entries = cleaned

    # Also verify post_cn_proxy_domains aren't shadowed by an earlier broad non-PROXY suffix
    for d in post_cn_proxy_domains:
        dl = d.lower()
        for parent in parent_suffixes(dl):
            if parent in claimed_suffix:
                prev_pol, prev_gid = claimed_suffix[parent]
                if prev_pol != "PROXY":
                    raise ValueError(
                        f"SHADOWING ERROR: earlier group '{prev_gid}' "
                        f"(domain:{parent} -> {prev_pol}) shadows Tier 6 "
                        f"post_cn_proxy_domains entry '{dl}' (PROXY)."
                    )


def validate_skip_proxy(general_text: str, buckets: Dict[str, List[CompiledGroup]]) -> None:
    """
    Ensure hostnames listed in Shadowrocket's skip-proxy directive are not
    assigned to PROXY/STATIC/STREAMING/REJECT in Tiers 0-4.
    """
    skip_hosts: List[str] = []
    for line in general_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("skip-proxy") and "=" in stripped:
            rhs = stripped.split("=", 1)[1]
            for item in rhs.split(","):
                tok = item.strip().lower()
                if not tok or tok in ("localhost", "*.local"):
                    continue
                try:
                    ipaddress.ip_network(tok, strict=False)
                    continue  # IP CIDR
                except ValueError:
                    pass
                skip_hosts.append(tok.lstrip("*."))

    if not skip_hosts:
        return

    # Collect non-DIRECT rules in Tiers 0, 2, 3, 4
    non_direct_suffixes: Dict[str, Tuple[str, str]] = {}
    non_direct_exact: Dict[str, Tuple[str, str]] = {}
    for key in ("t0_reject", "t2_static", "t3_streaming", "t4_proxy"):
        for g in buckets[key]:
            for kind, val in g.entries:
                if kind == "domain":
                    non_direct_suffixes[val] = (g.policy, g.group_id)
                elif kind == "full":
                    non_direct_exact[val] = (g.policy, g.group_id)

    # Also collect Tier 1 DIRECT explicit guards (which safely override lower tiers)
    direct_exact: Set[str] = set()
    direct_suffix: Set[str] = set()
    for g in buckets["t1_direct"]:
        for kind, val in g.entries:
            if kind == "full":
                direct_exact.add(val)
            elif kind == "domain":
                direct_suffix.add(val)

    for host in skip_hosts:
        if host in direct_exact or any(p in direct_suffix for p in parent_suffixes(host)):
            continue
        if host in non_direct_exact:
            pol, gid = non_direct_exact[host]
            raise ValueError(
                f"SKIP-PROXY CONFLICT: '{host}' is in templates/shadowrocket_general.conf "
                f"skip-proxy, but group '{gid}' routes it to {pol}."
            )
        for p in parent_suffixes(host):
            if p in non_direct_suffixes:
                pol, gid = non_direct_suffixes[p]
                raise ValueError(
                    f"SKIP-PROXY CONFLICT: '{host}' is in templates/shadowrocket_general.conf "
                    f"skip-proxy, but group '{gid}' routes '*.{p}' to {pol}."
                )


def resolve_sr_policy(policy: str, single_exit: bool) -> str:
    """Collapse any custom proxy exit policy (e.g. STATIC, STREAMING, future exits) to PROXY."""
    if single_exit and policy not in BUILTIN_POLICIES:
        return "PROXY"
    return policy


def format_sr_entries(entries: List[Tuple[str, str]], policy: str) -> List[str]:
    lines: List[str] = []
    for kind, val in entries:
        if kind == "full":
            lines.append(f"DOMAIN,{val},{policy}")
        elif kind == "domain":
            lines.append(f"DOMAIN-SUFFIX,{val},{policy}")
        elif kind == "cidr":
            ip_type = "IP-CIDR6" if ":" in val else "IP-CIDR"
            lines.append(f"{ip_type},{val},{policy},no-resolve")
    return lines


def emit_sr_bucket(
    groups: List[CompiledGroup],
    single_exit: bool = False,
    seen_rules: Optional[Set[str]] = None,
) -> List[str]:
    lines: List[str] = []
    for g in groups:
        if not g.entries and not g.geosites:
            continue
        policy = resolve_sr_policy(g.policy, single_exit)
        group_rules = format_sr_entries(g.entries, policy)
        for _, url in g.geosites:
            group_rules.append(f"RULE-SET,{url},{policy}")

        if seen_rules is not None:
            deduped: List[str] = []
            for rule in group_rules:
                if rule in seen_rules:
                    continue
                seen_rules.add(rule)
                deduped.append(rule)
            group_rules = deduped

        if not group_rules:
            continue

        lines.append(f"# --- [{g.group_id}] {g.description} ---")
        lines.extend(group_rules)
    return lines


def build_shadowrocket(
    sr_cfg: dict,
    buckets: Dict[str, List[CompiledGroup]],
    general: str,
    single_exit: bool = False,
) -> str:
    if single_exit:
        header = [
            "# AUTO-GENERATED BY scripts/build.py FROM policy.json — DO NOT EDIT DIRECTLY",
            "# Shadowrocket Unified Whitelist Configuration (Single-Exit Build: Default PROXY Only)",
            "# All custom exit policies (STATIC, STREAMING, etc.) are compiled to PROXY — no Home UI groups required",
        ]
    else:
        header = [
            "# AUTO-GENERATED BY scripts/build.py FROM policy.json — DO NOT EDIT DIRECTLY",
            "# Shadowrocket Unified Whitelist Configuration (Multi-Exit Build: STATIC / STREAMING / PROXY)",
            "# Make sure STATIC and STREAMING are defined as Shadowrocket Home UI Groups (or named nodes)",
        ]

    out: List[str] = [
        *header,
        general,
        "",
        "[Rule]",
    ]
    seen_rules: Set[str] = set()

    t0_lines = emit_sr_bucket(buckets["t0_reject"], single_exit=single_exit, seen_rules=seen_rules)
    if t0_lines:
        out.extend([
            "# ==============================================================================",
            "# 0. [REJECT] OPTIONAL BLOCKLIST",
            "# ==============================================================================",
            *t0_lines,
            "",
        ])

    t1_lines = emit_sr_bucket(buckets["t1_direct"], single_exit=single_exit, seen_rules=seen_rules)
    out.extend([
        "# ==============================================================================",
        "# 1. [DIRECT] LAN, PLEX, APPLE SYSTEM/APNs & CHINA OVERRIDES",
        "# ==============================================================================",
        *t1_lines,
        "",
    ])

    t2_lines = emit_sr_bucket(buckets["t2_static"], single_exit=single_exit, seen_rules=seen_rules)
    if t2_lines:
        t2_header = (
            "# 2. [PROXY] APPLE INTELLIGENCE, US AI & PINNED OVERRIDES (collapsed from STATIC)"
            if single_exit
            else "# 2. [STATIC] APPLE INTELLIGENCE, US AI & PINNED STATIC OVERRIDES"
        )
        out.extend([
            "# ==============================================================================",
            t2_header,
            "# ==============================================================================",
            *t2_lines,
            "",
        ])

    t3_lines = emit_sr_bucket(buckets["t3_streaming"], single_exit=single_exit, seen_rules=seen_rules)
    if t3_lines:
        t3_header = (
            "# 3. [PROXY] STRICT GEO-IP STREAMING (collapsed from STREAMING)"
            if single_exit
            else "# 3. [STREAMING] STRICT GEO-IP STREAMING"
        )
        out.extend([
            "# ==============================================================================",
            t3_header,
            "# ==============================================================================",
            *t3_lines,
            "",
        ])

    t4_lines = emit_sr_bucket(buckets["t4_proxy"], single_exit=single_exit, seen_rules=seen_rules)
    out.extend([
        "# ==============================================================================",
        "# 4. [PROXY] APPLE NEWS, US APP STORE, IMESSAGE SIGNALING & PRE-CN OVERRIDES",
        "# ==============================================================================",
        *t4_lines,
        "",
    ])

    t45_lines = emit_sr_bucket(buckets["t45_post_direct"], single_exit=single_exit, seen_rules=seen_rules)
    if t45_lines:
        out.extend([
            "# ==============================================================================",
            "# 4.5. [DIRECT] APPLE / IMESSAGE BULK MEDIA TRANSFER",
            "# ==============================================================================",
            *t45_lines,
            "",
        ])

    cn_lines: List[str] = []
    if sr_cfg.get("china_tld_direct", True):
        cn_lines.append("DOMAIN-SUFFIX,cn,DIRECT")
    cn_url = sr_cfg.get("china_domain_set_url")
    if cn_url:
        cn_lines.append(f"DOMAIN-SET,{cn_url},DIRECT")

    out.extend([
        "# ==============================================================================",
        "# 5. [DIRECT] CHINA DOMAIN FALLBACK (.cn + Loyalsoldier direct.txt / geosite:cn)",
        "# ==============================================================================",
        *cn_lines,
        "",
    ])

    post_proxy_lines: List[str] = []
    for d in sr_cfg.get("post_cn_proxy_domains", []):
        post_proxy_lines.append(f"DOMAIN-SUFFIX,{d.lower()},PROXY")
    proxy_url = sr_cfg.get("proxy_domain_set_url")
    if proxy_url:
        post_proxy_lines.append(f"DOMAIN-SET,{proxy_url},PROXY")

    out.extend([
        "# ==============================================================================",
        "# 6. [PROXY] GENERAL OVERSEAS & POST-CN APPLE/ICLOUD (Loyalsoldier proxy.txt / !cn)",
        "# ==============================================================================",
        *post_proxy_lines,
        "",
        "# ==============================================================================",
        "# 7. [DIRECT] PRIVATE & CHINA GEOIP FALLBACK (Loyalsoldier Country-only-cn-private.mmdb)",
        "# ==============================================================================",
        "GEOIP,PRIVATE,DIRECT",
        "GEOIP,CN,DIRECT",
        "",
        "# ==============================================================================",
        "# 8. [PROXY] WHITELIST FALLBACK",
        "# ==============================================================================",
        "FINAL,PROXY,dns-failed",
        "",
    ])
    return "\n".join(out)


def split_pw2_groups(groups: List[CompiledGroup]) -> Tuple[List[str], List[str]]:
    domains: List[str] = []
    ips: List[str] = []
    for g in groups:
        for kind, val in g.entries:
            if kind == "full":
                domains.append(f"full:{val}")
            elif kind == "domain":
                domains.append(f"domain:{val}")
            elif kind == "cidr":
                ips.append(val)
        for tag, _ in g.geosites:
            domains.append(f"geosite:{tag}")
    return domains, ips


def build_passwall2(sr_cfg: dict, buckets: Dict[str, List[CompiledGroup]]) -> Tuple[str, str]:
    """
    Build PassWall 2 shunt rules using native Xray-core binary geosite.dat / geoip.dat.
    Preserves the 7 existing UCI IDs (SR_1_Direct .. SR_7_CN_GeoIP) so existing
    LuCI Shunt node bindings require zero manual reconfiguration:
      - Tier 4.5 (apple_bulk_direct -> DIRECT) is prepended into SR_5_CN_Direct
        (already bound to Direct right below SR_4_Proxy).
      - Optional Tier 0 (SR_0_Reject) is emitted only when src/reject.txt has active rules.
    """
    d0, i0 = split_pw2_groups(buckets["t0_reject"])
    d1, i1 = split_pw2_groups(buckets["t1_direct"])
    d2, i2 = split_pw2_groups(buckets["t2_static"])
    d3, i3 = split_pw2_groups(buckets["t3_streaming"])
    d4, i4 = split_pw2_groups(buckets["t4_proxy"])
    d45, i45 = split_pw2_groups(buckets["t45_post_direct"])

    d5 = [*d45, "geosite:cn"]
    i5 = list(i45)

    d6 = [f"domain:{d.lower()}" for d in sr_cfg.get("post_cn_proxy_domains", [])]
    d6.append("geosite:geolocation-!cn")

    rules = []
    if d0 or i0:
        rules.append({
            "id": "SR_0_Reject",
            "remarks": "0_REJECT_Block",
            "target": "Blackhole (_blackhole)",
            "domains": d0,
            "ips": i0,
        })

    rules.extend([
        {
            "id": "SR_1_Direct",
            "remarks": "1_DIRECT_Overrides",
            "target": "Direct (_direct)",
            "domains": d1,
            "ips": i1,
        },
        {
            "id": "SR_2_Static",
            "remarks": "2_STATIC_AI_Overrides",
            "target": "STATIC node",
            "domains": d2,
            "ips": i2,
        },
        {
            "id": "SR_3_Streaming",
            "remarks": "3_STREAMING_GeoIP",
            "target": "STREAMING node",
            "domains": d3,
            "ips": i3,
        },
        {
            "id": "SR_4_Proxy",
            "remarks": "4_PROXY_Overrides",
            "target": "PROXY / Default node",
            "domains": d4,
            "ips": i4,
        },
        {
            "id": "SR_5_CN_Direct",
            "remarks": "5_DIRECT_AppleBulk_CN",
            "target": "Direct (_direct)",
            "domains": d5,
            "ips": i5,
        },
        {
            "id": "SR_6_Overseas_Proxy",
            "remarks": "6_PROXY_Overseas_Geosite",
            "target": "PROXY / Default node",
            "domains": d6,
            "ips": [],
        },
        {
            "id": "SR_7_CN_GeoIP",
            "remarks": "7_DIRECT_CN_GeoIP",
            "target": "Direct (_direct)",
            "domains": [],
            "ips": ["geoip:private", "geoip:cn"],
        },
    ])

    # 1) OpenWrt UCI shell script (POSIX / BusyBox ash safe)
    sh_lines: List[str] = [
        "#!/bin/sh",
        "# AUTO-GENERATED BY scripts/build.py FROM policy.json — DO NOT EDIT DIRECTLY",
        "# Applies PassWall 2 shunt_rules to /etc/config/passwall2 via UCI.",
        "# Existing node bindings in your Shunt node remain intact for SR_1_Direct .. SR_7_CN_GeoIP.",
        "set -e",
        "",
    ]

    for r in rules:
        rid = r["id"]
        sh_lines.append(f"# {r['remarks']} -> Bind to: {r['target']}")
        sh_lines.append(f"uci set passwall2.{rid}=shunt_rules")
        sh_lines.append(f"uci set passwall2.{rid}.remarks='{r['remarks']}'")
        if r["domains"]:
            joined_d = "\n".join(r["domains"])
            sh_lines.append(f"uci set passwall2.{rid}.domain_list='{joined_d}'")
        else:
            sh_lines.append(f"uci -q delete passwall2.{rid}.domain_list || true")

        if r["ips"]:
            joined_i = "\n".join(r["ips"])
            sh_lines.append(f"uci set passwall2.{rid}.ip_list='{joined_i}'")
        else:
            sh_lines.append(f"uci -q delete passwall2.{rid}.ip_list || true")
        sh_lines.append("")

    sh_lines.extend([
        "uci commit passwall2",
        "/etc/init.d/passwall2 restart",
        "echo '[pw2-sync] PassWall 2 shunt rules applied and service restarted.'",
        "",
    ])

    # 2) Human-readable reference file
    txt_lines: List[str] = [
        "# AUTO-GENERATED BY scripts/build.py FROM policy.json — DO NOT EDIT DIRECTLY",
        "# PassWall 2 Shunt Rules (Human-Readable LuCI Reference)",
        "# Routing Strategy: IPIfNonMatch | Default Fallback: PROXY",
        "",
    ]
    for r in rules:
        txt_lines.append("=" * 78)
        txt_lines.append(f"ID: {r['id']}  |  Remarks: {r['remarks']}  |  Target: {r['target']}")
        txt_lines.append("=" * 78)
        txt_lines.append("--- Domain List ---")
        txt_lines.extend(r["domains"] if r["domains"] else ["(empty)"])
        txt_lines.append("--- IP List ---")
        txt_lines.extend(r["ips"] if r["ips"] else ["(empty)"])
        txt_lines.append("")

    return "\n".join(sh_lines), "\n".join(txt_lines)


def validate_single_exit_policies(sr_single_conf: str) -> None:
    """Fail fast if any active rule in dist/shadowrocket-single.conf references a non-builtin policy."""
    in_rule = False
    for lineno, raw in enumerate(sr_single_conf.splitlines(), start=1):
        line = raw.strip()
        if line == "[Rule]":
            in_rule = True
            continue
        if not in_rule or not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        policy = parts[1] if parts[0] == "FINAL" else parts[2]
        if policy not in BUILTIN_POLICIES:
            raise ValueError(
                f"SINGLE-EXIT POLICY ERROR (line {lineno}): unexpected non-builtin policy '{policy}' in '{line}'"
            )


def main() -> int:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    PW2_DIST_DIR.mkdir(parents=True, exist_ok=True)

    general = (TEMPLATE_DIR / "shadowrocket_general.conf").read_text(encoding="utf-8").strip()
    sr_cfg, groups = load_policy()
    buckets = order_groups_into_tiers(groups)

    validate_and_dedupe(buckets, sr_cfg.get("post_cn_proxy_domains", []))
    validate_skip_proxy(general, buckets)

    sr_conf = build_shadowrocket(sr_cfg, buckets, general, single_exit=False)
    sr_single_conf = build_shadowrocket(sr_cfg, buckets, general, single_exit=True)
    validate_single_exit_policies(sr_single_conf)
    pw2_uci, pw2_txt = build_passwall2(sr_cfg, buckets)

    sr_path = DIST_DIR / "shadowrocket.conf"
    sr_path.write_text(sr_conf, encoding="utf-8", newline="\n")

    sr_single_path = DIST_DIR / "shadowrocket-single.conf"
    sr_single_path.write_text(sr_single_conf, encoding="utf-8", newline="\n")

    uci_path = PW2_DIST_DIR / "apply_pw2_shunt.sh"
    uci_path.write_text(pw2_uci, encoding="utf-8", newline="\n")
    (PW2_DIST_DIR / "shunt_rules_readable.txt").write_text(pw2_txt, encoding="utf-8", newline="\n")

    sha256 = hashlib.sha256(uci_path.read_bytes()).hexdigest()
    (PW2_DIST_DIR / "manifest.sha256").write_text(f"{sha256}  apply_pw2_shunt.sh\n", encoding="utf-8", newline="\n")

    print("Build succeeded (all syntax, shadowing, skip-proxy & single-exit checks passed):")
    print(f"  - dist/shadowrocket.conf ({len(sr_conf.splitlines())} lines)")
    print(f"  - dist/shadowrocket-single.conf ({len(sr_single_conf.splitlines())} lines)")
    print(f"  - dist/passwall2/apply_pw2_shunt.sh (sha256: {sha256[:12]}...)")
    print("  - dist/passwall2/shunt_rules_readable.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
