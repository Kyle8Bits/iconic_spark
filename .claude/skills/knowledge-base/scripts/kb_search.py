#!/usr/bin/env python3
"""Local full-text search over what agents and people already wrote: Claude session transcripts,
memory files, CLAUDE.md files and extra note folders. SQLite FTS5, accent-insensitive, incremental.

  kb_search.py update [--full]                 index new/changed files
  kb_search.py search "render deploy fail" [-n 10] [--kind transcript|memory|doc]
  kb_search.py show <id> [--max 4000]          print one indexed chunk
  kb_search.py sources                         what is indexed, counts per kind

Sources: ~/.claude*/projects/*/*.jsonl (user + assistant text only, no tool output),
~/.claude*/projects/*/memory/*.md, ~/.claude*/CLAUDE.md, and every folder listed one per line in
~/.config/ai-workflow/kb-roots (all *.md below it). Index: ~/.config/ai-workflow/kb-index.sqlite (chmod 600):
transcripts can contain anything that was pasted into a session, so the index never leaves the host.
search/show run a quick update first unless --no-update.
"""
import argparse
import glob
import json
import os
import sqlite3
import sys
from pathlib import Path

HOME = Path.home()
DB = HOME / ".config" / "ai-workflow" / "kb-index.sqlite"
ROOTS = HOME / ".config" / "ai-workflow" / "kb-roots"
CHUNK = 3000
SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "dist", "build"}


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    new = not DB.exists()
    db = sqlite3.connect(DB)
    if new:
        os.chmod(DB, 0o600)
    db.executescript("""
      CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, mtime REAL, size INTEGER, kind TEXT);
      CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(
        body, path UNINDEXED, kind UNINDEXED, title UNINDEXED,
        tokenize = 'unicode61 remove_diacritics 2');
    """)
    return db


def sources():
    out = []
    for base in glob.glob(str(HOME / ".claude*")):
        out += [(p, "transcript") for p in glob.glob(f"{base}/projects/*/*.jsonl")]
        out += [(p, "memory") for p in glob.glob(f"{base}/projects/*/memory/*.md")]
        out += [(p, "doc") for p in glob.glob(f"{base}/CLAUDE.md")]
    if ROOTS.exists():
        for line in ROOTS.read_text().splitlines():
            root = Path(line.strip()).expanduser()
            if not line.strip() or line.startswith("#") or not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
                out += [(os.path.join(dirpath, f), "doc") for f in filenames if f.endswith(".md")]
    return out


def transcript_text(path):
    parts = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("type") not in ("user", "assistant"):
                continue
            content = (rec.get("message") or {}).get("content")
            if isinstance(content, str):
                texts = [content]
            elif isinstance(content, list):
                texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
            else:
                texts = []
            for t in texts:
                t = t.strip()
                if t and not t.startswith("<system-reminder>"):
                    parts.append(f"[{rec['type']}] {t}")
    return "\n\n".join(parts)


def update(db, full=False):
    if full:
        db.execute("DELETE FROM files"); db.execute("DELETE FROM chunks")
    known = {p: (m, s) for p, m, s in db.execute("SELECT path, mtime, size FROM files")}
    seen, changed = set(), 0
    for path, kind in sources():
        try:
            st = os.stat(path)
        except OSError:
            continue
        seen.add(path)
        if known.get(path) == (st.st_mtime, st.st_size):
            continue
        text = transcript_text(path) if kind == "transcript" else Path(path).read_text(encoding="utf-8", errors="replace")
        db.execute("DELETE FROM chunks WHERE path = ?", (path,))
        title = Path(path).stem
        for i in range(0, len(text), CHUNK):
            db.execute("INSERT INTO chunks(body, path, kind, title) VALUES (?,?,?,?)", (text[i:i + CHUNK], path, kind, title))
        db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?)", (path, st.st_mtime, st.st_size, kind))
        changed += 1
    for gone in set(known) - seen:
        db.execute("DELETE FROM chunks WHERE path = ?", (gone,)); db.execute("DELETE FROM files WHERE path = ?", (gone,))
    db.commit()
    return changed


def short(p):
    return p.replace(str(HOME), "~")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("update"); u.add_argument("--full", action="store_true")
    s = sub.add_parser("search"); s.add_argument("query"); s.add_argument("-n", type=int, default=10)
    s.add_argument("--kind"); s.add_argument("--no-update", action="store_true")
    sh = sub.add_parser("show"); sh.add_argument("id", type=int); sh.add_argument("--max", type=int, default=4000)
    sub.add_parser("sources")
    a = ap.parse_args(argv)
    db = connect()

    if a.cmd == "update":
        print(f"indexed {update(db, a.full)} changed files")
    elif a.cmd == "sources":
        for kind, n, c in db.execute("SELECT f.kind, COUNT(DISTINCT f.path), COUNT(c.rowid) FROM files f "
                                     "LEFT JOIN chunks c ON c.path = f.path GROUP BY f.kind"):
            print(f"{kind:11} {n:6} files {c:7} chunks")
    elif a.cmd == "search":
        if not a.no_update:
            update(db)
        q = " ".join(f'"{w}"' for w in a.query.replace('"', " ").split())
        sql = ("SELECT rowid, path, kind, snippet(chunks, 0, '[', ']', ' … ', 18) FROM chunks "
               "WHERE chunks MATCH ?" + (" AND kind = ?" if a.kind else "") + " ORDER BY rank LIMIT ?")
        args = [q] + ([a.kind] if a.kind else []) + [a.n]
        for rid, path, kind, snip in db.execute(sql, args):
            print(f"{rid:>7}  {kind:10} {short(path)}\n         {' '.join(snip.split())}\n")
    elif a.cmd == "show":
        row = db.execute("SELECT path, body FROM chunks WHERE rowid = ?", (a.id,)).fetchone()
        if not row:
            sys.exit(f"no chunk {a.id}")
        print(short(row[0]) + "\n" + row[1][:a.max])
    return 0


if __name__ == "__main__":
    sys.exit(main())
