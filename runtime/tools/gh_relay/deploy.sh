#!/usr/bin/env bash
# Pasang + jalankan relay noVNC lewat GitHub Actions.
#
#   runtime/tools/gh_relay/deploy.sh [menit]
#
# Yang dilakukan:
#   1. menaruh .github/relay/relay_server.py dan .github/workflows/novnc-relay.yml
#      di branch main repo (butuh izin contents:write; token gh yang dipakai
#      sekarang memilikinya),
#   2. memicu workflow_dispatch,
#   3. menunggu status.json di branch `bus` lalu mencetak URL viewer + kunci.
set -euo pipefail

REPO=${REPO:-godotomo/arena-novnc}
MINUTES=${1:-${MINUTES:-350}}
HERE=$(cd "$(dirname "$0")" && pwd)

put() { # <path-di-repo> <file-lokal>
  local remote=$1 file=$2 sha b64
  sha=$(gh api "repos/$REPO/contents/$remote?ref=main" -q .sha 2>/dev/null || true)
  b64=$(base64 -w0 < "$file")
  if [ -n "$sha" ]; then
    gh api -X PUT "repos/$REPO/contents/$remote" \
      -f message="relay: perbarui $remote" -f content="$b64" -f sha="$sha" \
      -f branch=main >/dev/null
  else
    gh api -X PUT "repos/$REPO/contents/$remote" \
      -f message="relay: tambah $remote" -f content="$b64" -f branch=main >/dev/null
  fi
  echo "  ok  $remote"
}

echo "== pasang berkas relay di $REPO =="
put .github/relay/relay_server.py "$HERE/relay_server.py"
put .github/workflows/novnc-relay.yml "$HERE/novnc-relay.yml"

probe_sha=$(gh api "repos/$REPO/contents/.github/workflows/relay-probe.yml?ref=main" \
  -q .sha 2>/dev/null || true)
if [[ "$probe_sha" =~ ^[0-9a-f]{40}$ ]]; then
  gh api -X DELETE "repos/$REPO/contents/.github/workflows/relay-probe.yml" \
    -f message="relay: hapus workflow probe" -f sha="$probe_sha" -f branch=main >/dev/null
  echo "  ok  probe dihapus"
fi

echo "== picu workflow (${MINUTES} menit) =="
gh workflow run novnc-relay.yml --repo "$REPO" --ref main -f minutes="$MINUTES"
sleep 6
gh run list --repo "$REPO" --workflow novnc-relay.yml --limit 1 \
  --json databaseId,status,createdAt -q '.[0] | "run \(.databaseId) \(.status)"'
