#!/usr/bin/env python3
"""
Unified Proxy Rule Compiler
Reads shared policy intent from src/*.txt + platform templates from templates/
and compiles:
  - dist/shadowrocket-pruned.conf
  - dist/shadowrocket-full.conf
  - dist/passwall2/apply_pw2_shunt.sh
  - dist/passwall2/shunt_rules_readable.txt
  - dist/passwall2/manifest.sha256
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import sys
from pathlib import Path
from typing import List, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
TEMPLATE_DIR = ROOT / "templates"
DIST_DIR = ROOT / "dist"
PW2_DIST_DIR = DIST_DIR / "passwall2"

DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")

# Upstream rule-sets mapped cleanly per platform
STATIC_GEOSITES = [
    ("apple-intelligence", "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/classical/apple-intelligence.list"),
    ("category-ai-!cn", "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/classical/category-ai-!cn.list"),
]

STREAMING_GEOSITES = [
    ("netflix", "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/classical/netflix.list"),
    ("disney", "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/classical/disney.list"),
    ("hulu", "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/classical/hulu.list"),
    ("hbo", "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/classical/hbo.list"),
    ("primevideo", "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/meta/geo/geosite/classical/primevideo.list"),
]

LOYALSOLDIER_DIRECT_URL = "https://raw.githubusercontent.com/Loyalsoldier/surge-rules/release/direct.txt"
LOYALSOLDIER_PROXY_URL = "https://raw.githubusercontent.com/Loyalsoldier/surge-rules/release/proxy.txt"


def parse_src_file(filename: str) -> List[Tuple[str, str]]:
    """
    Parse a src/*.txt file into a list of (kind, value) tuples:
      ('full', 'voice.google.com')
      ('domain', 'apple.com')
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


def dedupe_against(entries: List[Tuple[str, str]], seen: Set[Tuple[str, str]]) -> List[Tuple[str, str]]:
    """Keep order, remove duplicates already claimed by higher-priority rules."""
    result: List[Tuple[str, str]] = []
    for item in entries:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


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


def build_shadowrocket(include_fastpath: bool) -> str:
    variant = "Full / Fast-Path" if include_fastpath else "Pruned / Lean"
    general = (TEMPLATE_DIR / "shadowrocket_general.conf").read_text(encoding="utf-8").strip()

    seen: Set[Tuple[str, str]] = set()

    # Load and deduplicate top-to-bottom by priority
    s1 = parse_src_file("01_direct_overrides.txt")
    if include_fastpath:
        s1 += parse_src_file("01_direct_fastpath.txt")
    s1 = dedupe_against(s1, seen)

    s2 = parse_src_file("02_static_ai_news.txt")
    if include_fastpath:
        s2 += parse_src_file("02_static_fastpath.txt")
    s2 = dedupe_against(s2, seen)

    s3 = parse_src_file("03_streaming.txt")
    if include_fastpath:
        s3 += parse_src_file("03_streaming_fastpath.txt")
    s3 = dedupe_against(s3, seen)

    s4 = parse_src_file("04_proxy_overrides.txt")
    if include_fastpath:
        s4 += parse_src_file("04_proxy_fastpath.txt")
    s4 = dedupe_against(s4, seen)

    out: List[str] = [
        "# AUTO-GENERATED BY scripts/build.py — DO NOT EDIT DIRECTLY",
        f"# Shadowrocket Unified Whitelist Configuration ({variant})",
        general,
        "",
        "[Rule]",
        "# ==============================================================================",
        "# 1. [DIRECT] LAN, PLEX, APPLE SYSTEM & CHINA OVERRIDES",
        "# ==============================================================================",
        *format_sr_entries(s1, "DIRECT"),
        "",
        "# ==============================================================================",
        "# 2. [STATIC] APPLE NEWS, APPLE INTELLIGENCE & US AI SERVICES",
        "# ==============================================================================",
        *format_sr_entries(s2, "STATIC"),
        *[f"RULE-SET,{url},STATIC" for _, url in STATIC_GEOSITES],
        "",
        "# ==============================================================================",
        "# 3. [STREAMING] STRICT GEO-IP STREAMING",
        "# ==============================================================================",
        *format_sr_entries(s3, "STREAMING"),
        *[f"RULE-SET,{url},STREAMING" for _, url in STREAMING_GEOSITES],
        "",
        "# ==============================================================================",
        "# 4. [PROXY] PRE-CN OVERRIDES & RAW-IP RULES",
        "# ==============================================================================",
        *format_sr_entries(s4, "PROXY"),
        "",
        "# ==============================================================================",
        "# 5. [DIRECT] CHINA DOMAIN FALLBACK (geosite:cn)",
        "# ==============================================================================",
        f"DOMAIN-SET,{LOYALSOLDIER_DIRECT_URL},DIRECT",
        "",
        "# ==============================================================================",
        "# 6. [PROXY] GENERAL OVERSEAS DOMAINS (geosite:geolocation-!cn)",
        "# ==============================================================================",
        f"DOMAIN-SET,{LOYALSOLDIER_PROXY_URL},PROXY",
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
    ]
    return "\n".join(out)


def split_pw2_entries(entries: List[Tuple[str, str]]) -> Tuple[List[str], List[str]]:
    domains: List[str] = []
    ips: List[str] = []
    for kind, val in entries:
        if kind == "full":
            domains.append(f"full:{val}")
        elif kind == "domain":
            domains.append(f"domain:{val}")
        elif kind == "cidr":
            ips.append(val)
    return domains, ips


def build_passwall2() -> Tuple[str, str]:
    """
    Build PassWall 2 rules (always pruned — Xray-core geosite.dat is compiled
    binary lookup and does not need manual fast-path lists).
    Returns (uci_shell_script, readable_text).
    """
    seen: Set[Tuple[str, str]] = set()
    s1 = dedupe_against(parse_src_file("01_direct_overrides.txt"), seen)
    s2 = dedupe_against(parse_src_file("02_static_ai_news.txt"), seen)
    s3 = dedupe_against(parse_src_file("03_streaming.txt"), seen)
    s4 = dedupe_against(parse_src_file("04_proxy_overrides.txt"), seen)

    d1, i1 = split_pw2_entries(s1)
    d2, i2 = split_pw2_entries(s2)
    d2.extend([f"geosite:{tag}" for tag, _ in STATIC_GEOSITES])

    d3, i3 = split_pw2_entries(s3)
    d3.extend([f"geosite:{tag}" for tag, _ in STREAMING_GEOSITES])

    d4, i4 = split_pw2_entries(s4)

    rules = [
        {
            "id": "SR_1_Direct",
            "remarks": "1_DIRECT_Overrides",
            "target": "Direct (_direct)",
            "domains": d1,
            "ips": i1,
        },
        {
            "id": "SR_2_Static",
            "remarks": "2_STATIC_AI_News",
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
            "remarks": "5_DIRECT_CN_Geosite",
            "target": "Direct (_direct)",
            "domains": ["geosite:cn"],
            "ips": [],
        },
        {
            "id": "SR_6_Overseas_Proxy",
            "remarks": "6_PROXY_Overseas_Geosite",
            "target": "PROXY / Default node",
            "domains": ["geosite:geolocation-!cn"],
            "ips": [],
        },
        {
            "id": "SR_7_CN_GeoIP",
            "remarks": "7_DIRECT_CN_GeoIP",
            "target": "Direct (_direct)",
            "domains": [],
            "ips": ["geoip:private", "geoip:cn"],
        },
    ]

    # 1) OpenWrt UCI shell script (POSIX / BusyBox ash safe)
    sh_lines: List[str] = [
        "#!/bin/sh",
        "# AUTO-GENERATED BY scripts/build.py — DO NOT EDIT DIRECTLY",
        "# Applies all 7 PassWall 2 shunt_rules to /etc/config/passwall2 via UCI.",
        "# Existing node bindings in your Shunt node remain intact once mapped to these IDs.",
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
        "# AUTO-GENERATED BY scripts/build.py — DO NOT EDIT DIRECTLY",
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


def main() -> int:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    PW2_DIST_DIR.mkdir(parents=True, exist_ok=True)

    sr_pruned = build_shadowrocket(include_fastpath=False)
    sr_full = build_shadowrocket(include_fastpath=True)
    pw2_uci, pw2_txt = build_passwall2()

    (DIST_DIR / "shadowrocket-pruned.conf").write_text(sr_pruned, encoding="utf-8", newline="\n")
    (DIST_DIR / "shadowrocket-full.conf").write_text(sr_full, encoding="utf-8", newline="\n")

    uci_path = PW2_DIST_DIR / "apply_pw2_shunt.sh"
    uci_path.write_text(pw2_uci, encoding="utf-8", newline="\n")
    (PW2_DIST_DIR / "shunt_rules_readable.txt").write_text(pw2_txt, encoding="utf-8", newline="\n")

    sha256 = hashlib.sha256(uci_path.read_bytes()).hexdigest()
    (PW2_DIST_DIR / "manifest.sha256").write_text(f"{sha256}  apply_pw2_shunt.sh\n", encoding="utf-8", newline="\n")

    print("Build succeeded:")
    print(f"  - dist/shadowrocket-pruned.conf ({len(sr_pruned.splitlines())} lines)")
    print(f"  - dist/shadowrocket-full.conf   ({len(sr_full.splitlines())} lines)")
    print(f"  - dist/passwall2/apply_pw2_shunt.sh (sha256: {sha256[:12]}...)")
    print("  - dist/passwall2/shunt_rules_readable.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
