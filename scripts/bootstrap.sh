#!/usr/bin/env bash
# One command for a new agent host (or after `git pull` on this repo):
#   bash scripts/bootstrap.sh [--to ~/.claude/skills] [--project <slug>]
# 1) installs/updates the workflow skills of this repo into ~/.claude/skills
#    (skills edited locally are reported and left alone)
# 2) runs the prerequisite check (tools, gh login, keys by name, recovery)
set -uo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
SKILLS="$HERE/.claude/skills"
TO="$HOME/.claude/skills" PROJECT=
while [ $# -gt 0 ]; do
  case "$1" in
    --to) TO=$2; shift 2 ;;
    --project) PROJECT=$2; shift 2 ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 64 ;;
  esac
done
echo "== skills -> $TO"
python3 "$SKILLS/common-skills/scripts/sync_skills.py" --from "$SKILLS" --to "$TO"
echo
echo "== prerequisites"
if [ -n "$PROJECT" ]; then
  bash "$SKILLS/ai-workflow-setup/scripts/check_prereqs.sh" --project "$PROJECT"
else
  bash "$SKILLS/ai-workflow-setup/scripts/check_prereqs.sh"
fi
rc=$?
echo
echo "Next: read the skill ai-workflow-setup (or docs/AI-SETUP.md) and continue with step 1."
exit $rc
