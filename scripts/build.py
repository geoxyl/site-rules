import os
from pathlib import Path

SRC_DIR = Path("src")
DIST_DIR = Path("dist")

TARGETS = {
    "shadowrocket": DIST_DIR / "shadowrocket",
    "passwall2": DIST_DIR / "passwall2",
    "passwall": DIST_DIR / "passwall",
    "clash": DIST_DIR / "clash",
}


def parse_line(raw_line: str):
    """Return (match_type, domain) where match_type is 'full' or 'domain'."""
    line = raw_line.split("#", 1)[0].strip()
    if not line:
        return None

    if line.startswith("full:"):
        return ("full", line[5:].strip())
    if line.startswith("domain:"):
        return ("domain", line[7:].strip())
    return ("domain", line)


def compile_file(src_file: Path):
    entries = []
    seen = set()

    with src_file.open("r", encoding="utf-8") as f:
        for raw_line in f:
            parsed = parse_line(raw_line)
            if parsed and parsed not in seen:
                seen.add(parsed)
                entries.append(parsed)

    stem = src_file.stem

    # 1. Shadowrocket (.list)
    sr_lines = [
        f"DOMAIN,{dom}" if mtype == "full" else f"DOMAIN-SUFFIX,{dom}"
        for mtype, dom in entries
    ]
    (TARGETS["shadowrocket"] / f"{stem}.list").write_text(
        "\n".join(sr_lines) + "\n", encoding="utf-8"
    )

    # 2. Passwall2 (.txt - explicit Xray/Sing-box prefixes)
    pw2_lines = [f"{mtype}:{dom}" for mtype, dom in entries]
    (TARGETS["passwall2"] / f"{stem}.txt").write_text(
        "\n".join(pw2_lines) + "\n", encoding="utf-8"
    )

    # 3. Passwall v1 (.txt - bare domains only)
    pw1_lines = [dom for _, dom in entries]
    (TARGETS["passwall"] / f"{stem}.txt").write_text(
        "\n".join(pw1_lines) + "\n", encoding="utf-8"
    )

    # 4. Clash (.yaml - classical payload)
    clash_lines = ["payload:"] + [
        f"  - DOMAIN,{dom}" if mtype == "full" else f"  - DOMAIN-SUFFIX,{dom}"
        for mtype, dom in entries
    ]
    (TARGETS["clash"] / f"{stem}.yaml").write_text(
        "\n".join(clash_lines) + "\n", encoding="utf-8"
    )


def main():
    for folder in TARGETS.values():
        folder.mkdir(parents=True, exist_ok=True)

    for src_file in sorted(SRC_DIR.glob("*.txt")):
        compile_file(src_file)
        print(f"Compiled: {src_file.name}")


if __name__ == "__main__":
    main()
