#!/usr/bin/env python3
"""Audit the knowledge base of one project (and the host layer) for gaps, bloat and leaked secrets.

  kb_audit.py --workdir ~/work/widget-wt --repo ~/work/widget [--workspace ~/work] [--memory DIR]

Prints one line per check: OK / WARN / FAIL. Exit 1 when any FAIL.
Secret findings print file:line and the kind of secret, never the value.
"""
import argparse
import re
import sys
from pathlib import Path

SECRET = [
    ("Anthropic/OpenAI-style key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("GitHub token", re.compile(r"\b(ghp|gho|ghs|ghu)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Telegram bot token", re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}")),
    ("password assignment", re.compile(r"(?i)\b(password|passwd|secret)\s*[:=]\s*['\"]?[^\s'\"<>{}]{8,}")),
]
BUDGET = {"host context": 150, "workspace map": 150, "repo CLAUDE.md": 500, "work dir CLAUDE.md": 80,
          "flow skill": 300, "common.md": 25}
results = []


def note(level, what, detail=""):
    results.append((level, what, detail))


def check_file(kind, path, required=True):
    if not path.exists():
        note("FAIL" if required else "WARN", kind, f"missing: {path}")
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    n = text.count("\n") + 1
    limit = BUDGET.get(kind)
    if limit and n > limit:
        note("WARN", kind, f"{n} lines (budget ~{limit}): move detail to docs/ or references/ with a pointer")
    else:
        note("OK", kind, f"{n} lines")
    return text


def scan_secrets(paths):
    hits = 0
    for p in paths:
        if not p or not p.exists():
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for kind, rx in SECRET:
                if rx.search(line) and "<" not in line:
                    note("FAIL", "secret?", f"{p}:{i} looks like a {kind}: move the value to keychain/credentials, keep the name")
                    hits += 1
    if not hits:
        note("OK", "secret scan", f"{len([p for p in paths if p and p.exists()])} files clean")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--repo")
    ap.add_argument("--workspace", help="folder whose CLAUDE.md is the workspace map")
    ap.add_argument("--context", default="~/.config/ai-workflow/CONTEXT.md")
    ap.add_argument("--global-claude", default="~/.claude/CLAUDE.md")
    ap.add_argument("--memory", help="a Claude memory dir (with MEMORY.md) to check links in")
    a = ap.parse_args(argv)
    wd = Path(a.workdir).expanduser()
    scanned = []

    ctx = Path(a.context).expanduser()
    if check_file("host context", ctx, required=False) is not None:
        scanned.append(ctx)
        g = Path(a.global_claude).expanduser()
        short = "@" + str(ctx).replace(str(Path.home()), "~")
        if g.exists() and (short in g.read_text() or "@" + str(ctx) in g.read_text()):
            note("OK", "host context import", f"{g} imports it")
        else:
            note("WARN", "host context import", "not imported by ~/.claude/CLAUDE.md: run context_sync.sh")
    if a.workspace:
        p = Path(a.workspace).expanduser() / "CLAUDE.md"
        if check_file("workspace map", p, required=False) is not None:
            scanned.append(p)
    if a.repo:
        p = Path(a.repo).expanduser() / "CLAUDE.md"
        if check_file("repo CLAUDE.md", p) is not None:
            scanned.append(p)
    for kind, p in (("work dir CLAUDE.md", wd / "CLAUDE.md"), ("common.md", wd / "common.md")):
        if check_file(kind, p) is not None:
            scanned.append(p)
    flows = sorted((wd / ".claude" / "skills").glob("*-flow/SKILL.md"))
    if not flows:
        note("FAIL", "flow skill", f"no <slug>-flow skill under {wd}/.claude/skills (run scaffold_project.py)")
    for f in flows:
        text = check_file("flow skill", f)
        scanned.append(f)
        if text is None:
            continue
        if not text.startswith("---") or "\ndescription:" not in text.split("---")[1]:
            note("FAIL", "flow skill", f"{f}: frontmatter needs name + description")
        todo = len(re.findall(r"\bTODO\b", text))
        ph = sorted(set(re.findall(r"<[^<>\n]{3,60}>", text)) - {"<id>", "<slug>"})
        if todo or ph:
            note("WARN", "flow skill unfinished", f"{todo} TODO, placeholders: {', '.join(ph[:6])}{' ...' if len(ph) > 6 else ''}")
    reqs = sorted(wd.glob("*-common.md"))
    note("OK", "request files", f"{len(reqs)} <id>-common.md in work dir")

    if a.memory:
        md = Path(a.memory).expanduser()
        idx = md / "MEMORY.md"
        if idx.exists():
            links = re.findall(r"\]\(([^)]+\.md)\)", idx.read_text())
            broken = [l for l in links if not (md / l).exists()]
            orphan = [p.name for p in md.glob("*.md") if p.name != "MEMORY.md" and p.name not in links]
            note("WARN" if broken or orphan else "OK", "memory index",
                 f"broken: {broken or '-'}; not indexed: {orphan or '-'}")
            scanned += [md / l for l in links if (md / l).exists()]
        else:
            note("WARN", "memory index", f"no MEMORY.md in {md}")

    scan_secrets(scanned)
    width = max(len(w) for _, w, _ in results)
    for level, what, detail in results:
        print(f"{level:4}  {what:<{width}}  {detail}")
    return 1 if any(l == "FAIL" for l, _, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
