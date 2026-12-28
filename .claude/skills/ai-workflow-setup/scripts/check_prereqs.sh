#!/usr/bin/env bash
# Check that a host is ready to run the agent workflow. Prints SET/MISSING for secrets, never values.
#
#   check_prereqs.sh [--creds file[:file]] [--keys A,B,...] [--keychain name,name] [--project slug]
#
# --project example  = --creds ~/.config/ai-workflow/projects/example.creds:~/.config/ai-workflow/credentials
# With AIWF_AUTH=subscription (env or creds file) the AIWF_* gateway keys are not required; the Claude
# login of this machine is checked instead. With AIWF_MODE=pilot (the scaffold writes it in the project
# creds file) the Plane token is required instead of the Outline keys.
# Exit 1 when something REQUIRED is missing. Run it inside the tmux session the agents use: on macOS
# the login keychain (gh, keychain tokens) is often locked over a plain SSH login.
set -uo pipefail

CREDS="${AIWF_CREDS:-$HOME/.config/ai-workflow/credentials}"
KEYS="AIWF_LITELLM_URL,AIWF_LITELLM_KEY,AIWF_OPUS_MODEL,AIWF_SONNET_MODEL,OUTLINE_URL,OUTLINE_API_KEY,SLACK_BOT_TOKEN,SLACK_NOTIFY_CHANNEL"
KEYCHAIN="render-api-key"
while [ $# -gt 0 ]; do
  case "$1" in
    --creds) CREDS=$2; shift 2 ;;
    --keys) KEYS=$2; shift 2 ;;
    --keychain) KEYCHAIN=$2; shift 2 ;;
    --project) CREDS="$HOME/.config/ai-workflow/projects/$2.creds:$HOME/.config/ai-workflow/credentials"; shift 2 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 64 ;;
  esac
done
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
bad=0
row() { printf '  %-9s %-26s %s\n' "$1" "$2" "$3"; }

echo "Tools"
for t in claude tmux git gh python3; do
  if command -v "$t" >/dev/null; then row ok "$t" "$("$t" --version 2>/dev/null | head -1)"; else row MISSING "$t" "REQUIRED"; bad=1; fi
done
for t in node docker jq uv mosh hermes; do
  if command -v "$t" >/dev/null; then row ok "$t" "$("$t" --version 2>/dev/null | head -1)"; else row missing "$t" "recommended"; fi
done
if command -v node >/dev/null; then
  major=$(node -v | sed 's/^v//; s/\..*//')
  [ "$major" = 22 ] || row warn "node $major" "CI uses Node 22: frontend tests may differ"
fi

setting() {  # value of a non-secret setting from the environment or the first creds file that has it
  local v f
  v=$(printenv "$1" || true)
  local IFS=:
  for f in $CREDS; do
    [ -n "$v" ] && break
    f=${f/#\~/$HOME}
    [ -f "$f" ] && v=$(grep -E "^$1=" "$f" | tail -1 | cut -d= -f2- | tr -d "\"'")
  done
  echo "$v"
}
auth=$(setting AIWF_AUTH)
if [ "$(setting AIWF_MODE)" = pilot ]; then
  KEYS=$(echo "$KEYS" | sed 's/OUTLINE_URL,OUTLINE_API_KEY/PLANE_API_TOKEN/')
fi
if [ "$auth" = subscription ]; then
  KEYS=$(echo "$KEYS" | tr ',' '\n' | grep -vE '^AIWF_(LITELLM_URL|LITELLM_KEY|OPUS_MODEL|SONNET_MODEL)$' | tr '\n' ',')
  echo "Claude agents (AIWF_AUTH=subscription)"
  if claude auth status >/dev/null 2>&1 < /dev/null; then row ok "claude login" ""; else row MISSING "claude login" "REQUIRED: claude auth login"; bad=1; fi
fi

echo "GitHub"
if gh auth status >/dev/null 2>&1; then row ok "gh auth" "$(gh api user -q .login 2>/dev/null)"; else row MISSING "gh auth" "REQUIRED: gh auth login (inside tmux/GUI session)"; bad=1; fi

echo "Credentials ($CREDS)"
OLDIFS=$IFS; IFS=:
for f in $CREDS; do
  f=${f/#\~/$HOME}
  if [ -f "$f" ]; then
    perm=$(stat -f %Lp "$f" 2>/dev/null || stat -c %a "$f")
    [ "$perm" = 600 ] || row warn "$(basename "$f")" "permissions $perm, run chmod 600"
  fi
done
IFS=$OLDIFS
for k in $(echo "$KEYS" | tr ',' ' '); do
  v=$(printenv "$k" || true)
  if [ -z "$v" ]; then
    IFS=:
    for f in $CREDS; do
      f=${f/#\~/$HOME}
      [ -f "$f" ] && grep -qE "^$k=.+" "$f" && v="set" && break
    done
    IFS=$OLDIFS
  fi
  if [ -z "$v" ] && [ "$k" = PLANE_API_TOKEN ]; then
    security find-generic-password -s plane-api-token >/dev/null 2>&1 && v="set"
  fi
  if [ -n "$v" ]; then row SET "$k" ""; else row MISSING "$k" "see references/keys-and-access.md"; bad=1; fi
done

echo "Keychain"
for k in $(echo "$KEYCHAIN" | tr ',' ' '); do
  if security find-generic-password -s "$k" >/dev/null 2>&1; then row SET "$k" ""; else row missing "$k" "security add-generic-password -a \"\$USER\" -s $k -w"; fi
done

echo "Recovery"
[ -f "$HOME/.config/ai-workflow/sessions.conf" ] && row ok sessions.conf "" || row missing sessions.conf "session-recovery skill"
launchctl print "gui/$(id -u)/dev.ai-workflow.sessions-up" >/dev/null 2>&1 && row ok launchagent "" || row missing launchagent "session-recovery: install_launchagent.sh --apply"
exit $bad
