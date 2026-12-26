#!/usr/bin/env bash
# Smoke test of a running PDF Gateway (batch 8): `docker compose up`, then
#
#   scripts/smoke.sh [http://localhost:8080]
#
# Continues as a guest, checks the bundled 12-page sample and expects NEEDS_REVIEW on
# pages 4 and 9. In Docker that also proves the parsing worker runs with its network
# blocked (if the block failed, the file would be BLOCKED). Then checks a page image and
# the UI's security headers. Needs curl and python3.
# (On Windows Git Bash: PYTHON=python scripts/smoke.sh ...)
set -euo pipefail

BASE="${1:-http://localhost:8080}"
API="$BASE/api"
JAR="$(mktemp)"
trap 'rm -f "$JAR"' EXIT
curl_() { curl -fsS --max-time 60 -c "$JAR" -b "$JAR" -H "Origin: $BASE" "$@"; }
field() { "${PYTHON:-python3}" -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

echo "health: $(curl_ "$API/health")"
curl_ -X POST "$API/auth/guest" >/dev/null
CSRF="$(awk '$6 == "gw_csrf" { print $7 }' "$JAR")"
[ -n "$CSRF" ] || { echo "no CSRF cookie after continuing as a guest" >&2; exit 1; }

ID="$(curl_ -X POST -H "X-CSRF-Token: $CSRF" "$API/scans/sample" | field 'd["id"]')"
echo "sample scan: $ID"
for _ in $(seq 1 150); do
  STATUS="$(curl_ "$API/scans/$ID" | field 'd["status"]')"
  case "$STATUS" in queued|checking) ;; *) break ;; esac
  sleep 2
done
REPORT="$(curl_ "$API/scans/$ID")"
VERDICT="$(echo "$REPORT" | field 'd["verdict"]')"
PAGES="$(echo "$REPORT" | field 'sorted({p for f in d["findings"] for p in f["pages"]})')"
echo "status: $STATUS, verdict: $VERDICT, pages with differences: $PAGES"
[ "$STATUS" = "done" ] && [ "$VERDICT" = "needs_review" ] && [ "$PAGES" = "[4, 9]" ] \
  || { echo "unexpected result" >&2; exit 1; }

TYPE="$(curl_ -o /dev/null -w '%{content_type}' "$API/scans/$ID/pages/4")"
[ "$TYPE" = "image/png" ] || { echo "page image: $TYPE" >&2; exit 1; }

HEADERS="$(curl -fsSI --max-time 10 "$BASE/")"
for h in content-security-policy x-frame-options x-content-type-options referrer-policy; do
  echo "$HEADERS" | grep -qi "^$h:" || { echo "UI is missing $h" >&2; exit 1; }
done
echo "smoke test passed"
