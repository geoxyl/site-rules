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
BASE_URL="https://raw.githubusercontent.com/${REPO}/refs/heads/${BRANCH}/dist/passwall2"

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

mkdir -p "${TMP_DIR}"
trap 'rm -rf "${TMP_DIR}"' EXIT

fetch() {
    url="${MIRROR}${1}"
    out="$2"
    if command -v curl >/dev/null 2>&1; then
        if ! curl -fsSL --connect-timeout 15 --max-time 45 "$url" -o "$out"; then
            logger -t "$LOG_TAG" "ERROR: Failed to fetch ${url}"
            echo "[${LOG_TAG}] ERROR: Failed to fetch ${url}" >&2
            exit 1
        fi
    elif command -v wget >/dev/null 2>&1; then
        if ! wget -q -T 30 -O "$out" "$url"; then
            logger -t "$LOG_TAG" "ERROR: Failed to fetch ${url}"
            echo "[${LOG_TAG}] ERROR: Failed to fetch ${url}" >&2
            exit 1
        fi
    else
        logger -t "$LOG_TAG" "ERROR: neither curl nor wget is installed."
        echo "[${LOG_TAG}] ERROR: neither curl nor wget is installed." >&2
        exit 1
    fi
}

logger -t "$LOG_TAG" "Checking for PassWall 2 rule updates from ${REPO}@${BRANCH}..."
fetch "${BASE_URL}/manifest.sha256" "${TMP_MANIFEST}"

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

fetch "${BASE_URL}/apply_pw2_shunt.sh" "${TMP_SCRIPT}"

# Verify SHA-256 before modifying /etc/config/passwall2
ACTUAL_HASH=$(sha256sum "${TMP_SCRIPT}" | awk '{print $1}')
if [ "${ACTUAL_HASH}" != "${REMOTE_HASH}" ]; then
    logger -t "$LOG_TAG" "ERROR: Checksum mismatch (expected ${REMOTE_HASH}, got ${ACTUAL_HASH}). Aborting."
    echo "[${LOG_TAG}] ERROR: Checksum mismatch (expected ${REMOTE_HASH}, got ${ACTUAL_HASH}). Aborting." >&2
    exit 1
fi

# Backup current PassWall 2 config before applying
cp /etc/config/passwall2 /etc/config/passwall2.bak

sh "${TMP_SCRIPT}"
echo "${REMOTE_HASH}" > "${STATE_FILE}"
logger -t "$LOG_TAG" "Successfully updated PassWall 2 shunt rules to ${REMOTE_HASH}."
