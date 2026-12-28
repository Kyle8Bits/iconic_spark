#!/usr/bin/env python3
"""Sync skills from a source folder (their source of truth) into a target folder, safely.

  sync_skills.py --from SRC --list                         name + description of each skill in SRC
  sync_skills.py --from SRC --to DST --status              new / outdated / modified / up to date
  sync_skills.py --from SRC --to DST [--only a,b] [--dry-run] [--force]

SRC and DST are skills folders (each skill = a subfolder with SKILL.md), e.g.
  --from ~/work/iconic_spark/.claude/skills --to ~/.claude/skills
  --from ~/work/<org-skills-repo>/.claude/skills --to ~/work/widget-wt/.claude/skills --only wiki

DST/.skill-sync.json remembers the hash of what was last copied. A target that changed since then
is "modified" and is skipped (edit the source instead), unless --force.
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

IGNORE = {"__pycache__", ".venv", "venv", "node_modules", ".DS_Store", ".skill-sync.json"}


def files(root):
    return sorted(p for p in root.rglob("*") if p.is_file() and not (set(p.relative_to(root).parts) & IGNORE)
                  and p.suffix != ".pyc")


def digest(root):
    h = hashlib.sha256()
    for p in files(root):
        h.update(str(p.relative_to(root)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def describe(skill_dir):
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines()[1:15]:
        if line.startswith("description:"):
            return line.split(":", 1)[1].strip().strip('"')
    return ""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--to", dest="dst")
    ap.add_argument("--only", help="comma-separated skill names")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)

    src = Path(a.src).expanduser()
    skills = sorted(d for d in src.iterdir() if (d / "SKILL.md").is_file())
    if a.only:
        want = {x.strip() for x in a.only.split(",") if x.strip()}
        missing = want - {d.name for d in skills}
        if missing:
            sys.exit(f"not in {src}: {', '.join(sorted(missing))}")
        skills = [d for d in skills if d.name in want]
    if a.list:
        for d in skills:
            print(f"{d.name:24} {describe(d)[:110]}")
        return 0
    if not a.dst:
        ap.error("--to is needed unless --list")

    dst = Path(a.dst).expanduser()
    man_path = dst / ".skill-sync.json"
    manifest = json.loads(man_path.read_text()) if man_path.exists() else {}
    rc = 0
    for d in skills:
        target = dst / d.name
        s_hash = digest(d)
        if not target.exists():
            state = "new"
        else:
            t_hash = digest(target)
            last = manifest.get(d.name, {}).get("hash")
            if t_hash == s_hash:
                state = "up to date"
            elif last == t_hash:
                state = "outdated"
            else:
                state = "modified"
        act = state in ("new", "outdated") or (state == "modified" and a.force)
        note = " (local edits will be discarded)" if state == "modified" and a.force else \
               " -> skipped: edit the source, or --force" if state == "modified" else ""
        print(f"{d.name:24} {state}{note}")
        if state == "modified" and not a.force:
            rc = 1
        if a.status or a.dry_run or not act:
            if state == "up to date" and not a.status and not a.dry_run:
                manifest.setdefault(d.name, {}).update(hash=s_hash, source=str(d))
            continue
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(d, target, ignore=shutil.ignore_patterns(*IGNORE, "*.pyc"))
        manifest[d.name] = {"hash": s_hash, "source": str(d)}
    if not (a.status or a.dry_run):
        dst.mkdir(parents=True, exist_ok=True)
        man_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    return rc


if __name__ == "__main__":
    sys.exit(main())
