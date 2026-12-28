#!/usr/bin/env bash
# Wait until the given agents (started by run_worker.sh) have exited, then summarise their reports.
#
#   wait_workers.sh --out <project work dir> --ids CR42-a,CR42-b [--timeout 120m] [--interval 30]
#
# Exit 0: every report's first line is "STATUS: done". Exit 1: a report is missing or blocked, or a
# log ends with an error. Exit 2: timeout (agents still running are listed).
set -uo pipefail

OUT='' IDS='' TIMEOUT=120m INTERVAL=30
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT=$2; shift 2 ;;
    --ids) IDS=$2; shift 2 ;;
    --timeout) TIMEOUT=$2; shift 2 ;;
    --interval) INTERVAL=$2; shift 2 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 64 ;;
  esac
done
[ -n "$OUT" ] && [ -n "$IDS" ] || { echo "need --out and --ids" >&2; exit 64; }
case "$TIMEOUT" in *m) LIMIT=$(( ${TIMEOUT%m} * 60 )) ;; *h) LIMIT=$(( ${TIMEOUT%h} * 3600 )) ;; *) LIMIT=${TIMEOUT%s} ;; esac
IDS=$(echo "$IDS" | tr ',' ' ')

start=$(date +%s)
while :; do
  running=""
  for id in $IDS; do
    f="$OUT/$id.pid"
    [ -f "$f" ] || { echo "no pid file for $id in $OUT" >&2; exit 66; }
    kill -0 "$(cat "$f")" 2>/dev/null && running="$running $id"
  done
  [ -z "$running" ] && break
  if [ $(( $(date +%s) - start )) -ge "$LIMIT" ]; then
    echo "timeout after $TIMEOUT, still running:$running"; exit 2
  fi
  sleep "$INTERVAL"
done

rc=0
for id in $IDS; do
  rep="$OUT/$id-report.md"
  echo "== $id"
  if [ -s "$rep" ]; then
    head -12 "$rep"
    head -1 "$rep" | grep -q "STATUS: done" || rc=1
  else
    echo "(no report) log tail:"; tail -15 "$OUT/$id.log"; rc=1
  fi
  if tail -5 "$OUT/$id.log" | grep -qiE "error|rate limit|quota|overloaded"; then
    echo "(log ends with an error line - check $OUT/$id.log)"; rc=1
  fi
done
exit $rc
