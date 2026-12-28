#!/usr/bin/env bash
# Start the control page in the background (tmux session "dashboard") and print its address.
#
#   scripts/dashboard.sh         start it if it is not running, then print the address
#   scripts/dashboard.sh password    choose the password (kept in .env); without one the link changes at every start
#   scripts/dashboard.sh stop    close the page; other sessions and agents go on
#
# AIWF_DASHBOARD_PORT changes the port (default 8787).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
PORT=${AIWF_DASHBOARD_PORT:-8787}
LINK="$HOME/.config/ai-workflow/state/dashboard-$PORT.link"
running() { tmux has-session -t "=dashboard" 2>/dev/null; }

case "${1:-start}" in
  start) ;;
  stop) if running; then tmux kill-session -t "=dashboard"; echo "closed"; else echo "not running"; fi; exit 0 ;;
  password) exec python3 "$HERE/dashboard.py" --set-password ;;
  -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
  *) echo "unknown command $1 (start, password or stop)" >&2; exit 64 ;;
esac

if ! running; then
  rm -f "$LINK"  # the link of an earlier start no longer works
  tmux new-session -d -s dashboard -c "$HERE/.." "python3 scripts/dashboard.py --port $PORT"
  for _ in $(seq 50); do [ -s "$LINK" ] && break; sleep 0.2; done
fi
[ -s "$LINK" ] || { echo "the page did not start; see why with: python3 $HERE/dashboard.py --port $PORT" >&2; exit 1; }
python3 "$HERE/dashboard.py" --port "$PORT" --link
