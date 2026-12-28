#!/usr/bin/env bash
# Make sure every project's orchestrator session is running (tmux + Claude Code).
#
#   sessions_up.sh [--conf ~/.config/ai-workflow/sessions.conf] [--dry-run] [--no-notify]
#
# sessions.conf, one line per session:   name|workdir|command[|config_dir]
#   no tmux session          -> create it detached in workdir and run command
#   pane is a plain shell    -> run command in it (Claude Code exited or crashed)
#   Claude Code running      -> leave it alone, and remember its conversation id
#                               (<config_dir>/sessions/<pid>.json, config_dir default ~/.claude)
# "{resume}" in command becomes "--resume <remembered id>", or "--continue" when none is known yet.
# Prints and notifies (AIWF_NOTIFY_TO, default telegram,slack) only when it acted or failed.
set -uo pipefail

CONF="$HOME/.config/ai-workflow/sessions.conf" DRY=0 NOTIFY=1
while [ $# -gt 0 ]; do
  case "$1" in
    --conf) CONF=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --no-notify) NOTIFY=0; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 64 ;;
  esac
done
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
TMUX_BIN=$(command -v tmux) || { echo "tmux not found" >&2; exit 69; }
[ -f "$CONF" ] || exit 0
HERE=$(cd "$(dirname "$0")" && pwd)
NOTIFY_PY="$HERE/../../notify-approve/scripts/notify.py"
STATE_DIR="$HOME/.config/ai-workflow/state"; mkdir -p "$STATE_DIR"

track() {  # remember the conversation id of a healthy session: track <name> <config_dir>
  local name=$1 cfg=$2 shell pid id
  shell=$("$TMUX_BIN" display-message -p -t "$name:0.0" '#{pane_pid}' 2>/dev/null) || return 0
  for pid in $(pgrep -P "$shell"); do
    [ -f "$cfg/sessions/$pid.json" ] || continue
    id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("sessionId",""))' \
         "$cfg/sessions/$pid.json" 2>/dev/null)
    [ -n "$id" ] && printf '%s\n' "$id" > "$STATE_DIR/session-$name"
    return 0
  done
}

launch_cmd() {  # command with {resume} filled in
  local name=$1 cmd=$2 id=""
  [ -f "$STATE_DIR/session-$name" ] && id=$(cat "$STATE_DIR/session-$name")
  if [ -n "$id" ]; then printf '%s' "${cmd//\{resume\}/--resume $id}"; else printf '%s' "${cmd//\{resume\}/--continue}"; fi
}

acted="" failed=""
while IFS='|' read -r name workdir cmd cfg; do
  case "$name" in ''|\#*) continue ;; esac
  workdir=${workdir/#\~/$HOME}; cfg=${cfg:-$HOME/.claude}; cfg=${cfg/#\~/$HOME}
  if [ ! -d "$workdir" ]; then failed="$failed $name(workdir missing)"; continue; fi
  if ! "$TMUX_BIN" has-session -t "=$name" 2>/dev/null; then
    run=$(launch_cmd "$name" "$cmd")
    if [ $DRY = 1 ]; then acted="$acted $name(would create: $run)"; continue; fi
    "$TMUX_BIN" new-session -d -s "$name" -c "$workdir"
    sleep 2
    "$TMUX_BIN" send-keys -t "$name:0.0" -l "$run"; "$TMUX_BIN" send-keys -t "$name:0.0" Enter
    acted="$acted $name(new session)"
    continue
  fi
  cur=$("$TMUX_BIN" display-message -p -t "$name:0.0" '#{pane_current_command}' 2>/dev/null)
  case "$cur" in
    zsh|bash|sh|fish|-zsh|-bash|login)
      run=$(launch_cmd "$name" "$cmd")
      if [ $DRY = 1 ]; then acted="$acted $name(would restart: $run)"; continue; fi
      # a restart within 15 minutes of the last one means the launcher itself is failing
      last="$STATE_DIR/recover-$name"
      if [ -f "$last" ] && [ $(( $(date +%s) - $(cat "$last") )) -lt 900 ]; then
        failed="$failed $name(claude exits right after start)"; continue
      fi
      date +%s > "$last"
      "$TMUX_BIN" send-keys -t "$name:0.0" -l "cd \"$workdir\" && $run"; "$TMUX_BIN" send-keys -t "$name:0.0" Enter
      acted="$acted $name(claude restarted)"
      ;;
    *)
      [ $DRY = 0 ] && track "$name" "$cfg"
      ;;
  esac
done < "$CONF"

[ -z "$acted$failed" ] && exit 0
msg="session-recovery on $(hostname -s):"
[ -n "$acted" ] && msg="$msg recovered:$acted."
[ -n "$failed" ] && msg="$msg FAILED:$failed."
echo "$(date '+%F %T') $msg"
if [ $DRY = 0 ] && [ $NOTIFY = 1 ] && [ -f "$NOTIFY_PY" ]; then
  level=info; [ -n "$failed" ] && level=alert
  python3 "$NOTIFY_PY" --to "${AIWF_NOTIFY_TO:-telegram,slack}" --level "$level" \
    "$msg Vào xem rồi nhắn 'tiếp tục' nếu đang dở việc." || true
fi
[ -z "$failed" ]
