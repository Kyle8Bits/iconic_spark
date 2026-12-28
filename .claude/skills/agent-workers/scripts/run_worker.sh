#!/usr/bin/env bash
# Start one headless Claude Code agent in the background.
#
#   run_worker.sh --id <id> --worktree <dir> --prompt <file> [--out <dir>] [--model opus|sonnet|<name>]
#                 [--effort low|medium|high] [--auth litellm|subscription|keychain:<service>|env]
#                 [--config-dir <dir>] [--creds <file[:file]>] [--dry-run]
#
# --auth defaults to AIWF_AUTH (env or creds file), else litellm. "subscription" uses the Claude login
# of this machine (`claude auth login`), the same account as the orchestrator session.
#
# The agent runs inside --worktree. Its log, pid and report go to --out (default: the folder that
# holds the worktree, i.e. the project work dir), so nothing lands in the git tree:
#   <out>/<id>.log  <out>/<id>.pid  <out>/<id>-report.md (written by the agent, as the prompt asks)
# Prints the pid. Secrets go into the child's environment only; nothing is echoed.
set -euo pipefail

ID='' WT='' PROMPT='' OUT='' MODEL=opus EFFORT=high AUTH='' CONFIG_DIR='' DRY=0
CREDS="${AIWF_CREDS:-$HOME/.config/ai-workflow/credentials}"
PERM="${AIWF_PERMISSION_MODE:-bypassPermissions}"

while [ $# -gt 0 ]; do
  case "$1" in
    --id) ID=$2; shift 2 ;;
    --worktree|--workdir) WT=$2; shift 2 ;;
    --prompt) PROMPT=$2; shift 2 ;;
    --out) OUT=$2; shift 2 ;;
    --model) MODEL=$2; shift 2 ;;
    --effort) EFFORT=$2; shift 2 ;;
    --auth) AUTH=$2; shift 2 ;;
    --config-dir) CONFIG_DIR=$2; shift 2 ;;
    --creds) CREDS=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 64 ;;
  esac
done
[ -n "$ID" ] && [ -n "$WT" ] && [ -n "$PROMPT" ] || { echo "need --id, --worktree, --prompt" >&2; exit 64; }
[ -d "$WT" ] || { echo "no such worktree: $WT" >&2; exit 66; }
[ -s "$PROMPT" ] || { echo "empty or missing prompt file: $PROMPT" >&2; exit 66; }
WT=$(cd "$WT" && pwd)
PROMPT=$(cd "$(dirname "$PROMPT")" && pwd)/$(basename "$PROMPT")
OUT=${OUT:-$(dirname "$WT")}
CLAUDE_BIN=$(command -v claude || echo "$HOME/.local/bin/claude")

cred() {  # value of KEY from env or the credentials file list (a:b, first hit wins); never printed
  local k=$1 v f
  v=$(printenv "$k" || true)
  if [ -z "$v" ]; then
    local IFS=:
    for f in $CREDS; do
      f=${f/#\~/$HOME}
      [ -f "$f" ] || continue
      v=$(grep -E "^$k=" "$f" | tail -1 | cut -d= -f2- | sed -e "s/^[\"']//" -e "s/[\"']\$//")
      [ -n "$v" ] && break
    done
  fi
  printf '%s' "$v"
}

AUTH=${AUTH:-$(cred AIWF_AUTH)}
AUTH=${AUTH:-litellm}
ENVV=()
case "$AUTH" in
  litellm)
    url=$(cred AIWF_LITELLM_URL); key=$(cred AIWF_LITELLM_KEY)
    [ -n "$url" ] && [ -n "$key" ] || { echo "AIWF_LITELLM_URL / AIWF_LITELLM_KEY not set (env or $CREDS)" >&2; exit 78; }
    ENVV+=("ANTHROPIC_BASE_URL=$url" "ANTHROPIC_AUTH_TOKEN=$key" "CLAUDE_CODE_OAUTH_TOKEN=")
    opus=$(cred AIWF_OPUS_MODEL); sonnet=$(cred AIWF_SONNET_MODEL)
    [ -n "$opus" ] && ENVV+=("ANTHROPIC_DEFAULT_OPUS_MODEL=$opus")
    [ -n "$sonnet" ] && ENVV+=("ANTHROPIC_DEFAULT_SONNET_MODEL=$sonnet")
    ;;
  subscription)
    # an inherited gateway URL, API key or token would win over the stored login: drop them all
    for v in ANTHROPIC_BASE_URL ANTHROPIC_AUTH_TOKEN ANTHROPIC_API_KEY CLAUDE_CODE_OAUTH_TOKEN \
             CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX \
             ANTHROPIC_DEFAULT_OPUS_MODEL ANTHROPIC_DEFAULT_SONNET_MODEL; do
      ENVV+=(-u "$v")
    done
    ;;
  keychain:*)
    svc=${AUTH#keychain:}
    tok=$(security find-generic-password -s "$svc" -w 2>/dev/null) || { echo "keychain item $svc not found (or keychain locked: run inside the tmux/GUI session)" >&2; exit 78; }
    ENVV+=("CLAUDE_CODE_OAUTH_TOKEN=$tok" "ANTHROPIC_BASE_URL=" "ANTHROPIC_AUTH_TOKEN=")
    ;;
  env) ENVV+=("AIWF_AUTH=env") ;;  # keep whatever the current shell already has
  *) echo "unknown --auth $AUTH" >&2; exit 64 ;;
esac
[ -n "$CONFIG_DIR" ] && ENVV+=("CLAUDE_CONFIG_DIR=$CONFIG_DIR")
if [ "$AUTH" = subscription ] && ! env "${ENVV[@]}" "$CLAUDE_BIN" auth status >/dev/null 2>&1 < /dev/null; then
  echo "Claude is not logged in: run 'claude auth login' (or keychain locked: run inside the tmux/GUI session)" >&2
  exit 78
fi

mkdir -p "$OUT"
LOG="$OUT/$ID.log"
if [ "$DRY" = 1 ]; then
  echo "would run in $WT: claude -p <$(basename "$PROMPT")> --model $MODEL --effort $EFFORT --permission-mode $PERM (auth $AUTH) > $LOG"
  exit 0
fi

cd "$WT"
nohup env "${ENVV[@]}" "$CLAUDE_BIN" -p "$(cat "$PROMPT")" --model "$MODEL" --effort "$EFFORT" \
  --permission-mode "$PERM" > "$LOG" 2>&1 < /dev/null &
PID=$!
echo "$PID" > "$OUT/$ID.pid"
echo "$PID"
