#!/usr/bin/env bash
# Make every AI tool on this host load the same host context file.
#
#   context_sync.sh [--src ~/.config/ai-workflow/CONTEXT.md] [--dry-run]
#
# Claude Code: adds an import line "@<src>" to ~/.claude/CLAUDE.md (no copy needed).
# Codex (~/.codex/AGENTS.md) and Gemini/Antigravity (~/.gemini/GEMINI.md), when their folder exists:
#   replaces the block between the markers below with the file's text (appends it the first time).
# Every file it changes is backed up first as <file>.bak.<timestamp>.
set -euo pipefail
SRC="$HOME/.config/ai-workflow/CONTEXT.md" DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --src) SRC=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 64 ;;
  esac
done
[ -s "$SRC" ] || { echo "no context file at $SRC (start from assets/CONTEXT.md.tmpl)" >&2; exit 66; }
BEGIN='<!-- BEGIN ai-workflow host context (auto: context_sync.sh) -->'
END='<!-- END ai-workflow host context -->'
TS=$(date +%Y%m%d-%H%M%S)
SHORT=${SRC/#$HOME/\~}

CL="$HOME/.claude/CLAUDE.md"
if [ -f "$CL" ] && grep -qF "@$SHORT" "$CL"; then
  echo "= $CL already imports $SHORT"
elif [ $DRY = 1 ]; then
  echo "would add '@$SHORT' to $CL"
else
  mkdir -p "$(dirname "$CL")"; [ -f "$CL" ] && cp "$CL" "$CL.bak.$TS"
  printf '\n## Host context\n\n@%s\n' "$SHORT" >> "$CL"
  echo "+ $CL (import added)"
fi

for f in "$HOME/.codex/AGENTS.md" "$HOME/.gemini/GEMINI.md"; do
  [ -d "$(dirname "$f")" ] || continue
  if [ $DRY = 1 ]; then echo "would refresh the context block in $f"; continue; fi
  [ -f "$f" ] && cp "$f" "$f.bak.$TS"
  python3 - "$f" "$SRC" "$BEGIN" "$END" <<'PY'
import pathlib, re, sys
f, src, b, e = sys.argv[1:]
p = pathlib.Path(f)
old = p.read_text() if p.exists() else ""
block = f"{b}\n{pathlib.Path(src).read_text().rstrip()}\n{e}\n"
if b in old:
    new = re.sub(re.escape(b) + r".*?" + re.escape(e) + r"\n?", lambda m: block, old, flags=re.S)
else:
    new = (old.rstrip() + "\n\n" if old.strip() else "") + block
p.write_text(new)
PY
  echo "+ $f"
done
