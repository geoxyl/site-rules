#!/bin/sh
# ==============================================================================
# ImmortalWrt / OpenWrt PassWall 2 Auto-Sync Script
# Install to: /usr/bin/sync_pw2_rules.sh (chmod +x)
# Usage:
#   /usr/bin/sync_pw2_rules.sh          # Sync only if SHA-256 changed
#   /usr/bin/sync_pw2_rules.sh --force  # Force re-apply even if hash matches
# ==============================================================================
set -e

REPO="geoxyl/site-rules"
BRANCH="main"
PRIMARY_BASE_URL="https://raw.githubusercontent.com/${REPO}/refs/heads/${BRANCH}/dist/passwall2"
FALLBACK_BASE_URL="https://cdn.jsdelivr.net/gh/${REPO}@${BRANCH}/dist/passwall2"

# Optional: set a mirror prefix if raw.githubusercontent.com is blocked during bootstrap
# Example: MIRROR="" (leave empty if PassWall 2 already proxies GitHub)
MIRROR=""

STATE_FILE="/etc/passwall2_rules.sha256"
TMP_DIR="/tmp/pw2_sync"
TMP_SCRIPT="${TMP_DIR}/apply_pw2_shunt.sh"
TMP_MANIFEST="${TMP_DIR}/manifest.sha256"
LOG_TAG="pw2-sync"

FORCE=0
[ "$1" = "--force" ] && FORCE=1

APPLY_STARTED=0
cleanup() {
    rc=$?
    if [ "${APPLY_STARTED}" -eq 1 ] && [ "${rc}" -ne 0 ]; then
        uci revert passwall2 2>/dev/null || true
        logger -t "$LOG_TAG" "ERROR: Applying rules failed (exit ${rc}); reverted uncommitted UCI changes."
    fi
    rm -rf "${TMP_DIR}"
}

mkdir -p "${TMP_DIR}"
trap cleanup EXIT

fetch_url() {
    url="$1"
    out="$2"
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --retry 3 --retry-delay 2 --connect-timeout 15 --max-time 45 "$url" -o "$out"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -T 30 -O "$out" "$url"
    else
        logger -t "$LOG_TAG" "ERROR: neither curl nor wget is installed."
        echo "[${LOG_TAG}] ERROR: neither curl nor wget is installed." >&2
        exit 1
    fi
}

fetch() {
    rel_path="$1"
    out="$2"
    primary="${MIRROR}${PRIMARY_BASE_URL}/${rel_path}"
    fallback="${FALLBACK_BASE_URL}/${rel_path}"
    if fetch_url "$primary" "$out"; then
        return 0
    fi
    logger -t "$LOG_TAG" "WARN: Primary fetch failed (${primary}); trying jsDelivr fallback..."
    if fetch_url "$fallback" "$out"; then
        return 0
    fi
    logger -t "$LOG_TAG" "ERROR: Failed to fetch ${rel_path} from both primary and fallback."
    echo "[${LOG_TAG}] ERROR: Failed to fetch ${rel_path} from both primary and fallback." >&2
    exit 1
}

logger -t "$LOG_TAG" "Checking for PassWall 2 rule updates from ${REPO}@${BRANCH}..."
fetch "manifest.sha256" "${TMP_MANIFEST}"

REMOTE_HASH=$(awk '{print $1}' "${TMP_MANIFEST}")
if [ -z "${REMOTE_HASH}" ] || [ "${#REMOTE_HASH}" -ne 64 ]; then
    logger -t "$LOG_TAG" "ERROR: Invalid manifest.sha256 received. Aborting."
    echo "[${LOG_TAG}] ERROR: Invalid manifest.sha256 received. Aborting." >&2
    exit 1
fi

LOCAL_HASH=""
[ -f "${STATE_FILE}" ] && LOCAL_HASH=$(cat "${STATE_FILE}")

if [ "${FORCE}" -eq 0 ] && [ "${REMOTE_HASH}" = "${LOCAL_HASH}" ]; then
    logger -t "$LOG_TAG" "Rules already up to date (${REMOTE_HASH})."
    exit 0
fi

fetch "apply_pw2_shunt.sh" "${TMP_SCRIPT}"

# Verify SHA-256 before modifying /etc/config/passwall2
ACTUAL_HASH=$(sha256sum "${TMP_SCRIPT}" | awk '{print $1}')
if [ "${ACTUAL_HASH}" != "${REMOTE_HASH}" ]; then
    logger -t "$LOG_TAG" "ERROR: Checksum mismatch (expected ${REMOTE_HASH}, got ${ACTUAL_HASH}). Aborting."
    echo "[${LOG_TAG}] ERROR: Checksum mismatch (expected ${REMOTE_HASH}, got ${ACTUAL_HASH}). Aborting." >&2
    exit 1
fi

# Backup current PassWall 2 config before applying
cp /etc/config/passwall2 /etc/config/passwall2.bak

APPLY_STARTED=1
sh "${TMP_SCRIPT}"
APPLY_STARTED=0

echo "${REMOTE_HASH}" > "${STATE_FILE}"
logger -t "$LOG_TAG" "Successfully updated PassWall 2 shunt rules to ${REMOTE_HASH}."
