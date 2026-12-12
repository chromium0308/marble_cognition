#!/bin/bash
# Fake Lychee runtime for testing the menu bar. Usage: fake_lychee.sh [--status-file PATH]
# Writes status.json cycling silent -> hint -> offer -> ask every 2 s; on SIGTERM writes running:false and exits 0.
STATUS="${LYCHEE_STATUS_FILE:-out/lychee/status.json}"
while [ $# -gt 0 ]; do
  case "$1" in
    --status-file) STATUS="$2"; shift 2 ;;
    *) shift ;;
  esac
done
mkdir -p "$(dirname "$STATUS")"
MODES=(silent hint offer ask)
REASONS=("Quiet: you typed 0.8 s ago" "Hint: looks like a past run" "Offer: matched a past run at a pause" "Ask: two priorities fit")
write() { # running mode reason matched
  local tmp="$STATUS.tmp.$$"
  printf '{"running": %s, "pid": %d, "mode": "%s", "reason": "%s", "matched_runs": %d, "updated": "%s"}\n' \
    "$1" "$$" "$2" "$3" "$4" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$tmp" && mv "$tmp" "$STATUS"
}
CHILD=""
cleanup() {
  [ -n "$CHILD" ] && kill "$CHILD" 2>/dev/null
  write false silent "Stopped" 5
  echo "fake_lychee: stopped"
  exit 0
}
trap cleanup TERM INT
echo "fake_lychee: started pid $$ status=$STATUS"
i=0
while true; do
  write true "${MODES[$((i % 4))]}" "${REASONS[$((i % 4))]}" 5
  i=$((i + 1))
  sleep 2 & CHILD=$!
  wait "$CHILD"
done
