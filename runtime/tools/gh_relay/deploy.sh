#!/usr/bin/env bash
# Pasang + jalankan relay noVNC lewat GitHub Actions.
#
#   runtime/tools/gh_relay/deploy.sh [menit]
#
# Workflow dan relay harus sudah di-commit pada branch saat ini.
# Script hanya push branch saat ini dan menjalankan workflow pada branch itu.
set -euo pipefail

REPO=${REPO:-godotomo/arena-novnc}
MINUTES=${1:-${MINUTES:-350}}
HERE=$(cd "$(dirname "$0")" && pwd)

BRANCH=$(git branch --show-current)
if [[ -n $(git status --porcelain -- .github/relay/relay_server.py .github/workflows/novnc-relay.yml) ]]; then
  echo "Commit berkas workflow dan relay sebelum deploy" >&2; exit 1
fi
if ! cmp -s "$HERE/relay_server.py" .github/relay/relay_server.py || ! cmp -s "$HERE/novnc-relay.yml" .github/workflows/novnc-relay.yml; then
  echo "Salinan workflow atau relay belum sinkron" >&2; exit 1
fi
git push origin "$BRANCH"
gh workflow run novnc-relay.yml --repo "$REPO" --ref "$BRANCH" -f minutes="$MINUTES"
sleep 6
gh run list --repo "$REPO" --workflow novnc-relay.yml --branch "$BRANCH" --limit 1 \
  --json databaseId,status,createdAt -q '.[0] | "run \(.databaseId) \(.status)"'
