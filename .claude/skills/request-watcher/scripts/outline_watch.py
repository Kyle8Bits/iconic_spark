#!/usr/bin/env python3
"""Watch an Outline wiki collection for new/updated pages and new comments; hand them to the orchestrator.

  outline_watch.py --collection <id> [--author "<BA name>"] --pane example:0.0 --inbox ~/work/widget-wt/inbox
  outline_watch.py --collection <id> --init        remember the current state, print nothing (run once first)
  outline_watch.py --collection <id> --dry-run     show what is new, change nothing

With --pane: writes one markdown file per change into --inbox, types one prompt into the pane, and
prints nothing (so a cron job in no-agent mode stays silent). If the pane is not ready it prints the
changes instead and keeps them pending, so they are retried next run and nothing is lost.
Without --pane: prints the changes as markdown (for a cron job that hands output to an agent).

Credentials: OUTLINE_URL and OUTLINE_API_KEY from the environment or the credentials file
(--creds, default $AIWF_CREDS or ~/.config/ai-workflow/credentials). Values are never printed.
"""
import argparse
import datetime
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tmux_prompt  # noqa: E402

DEFAULT_CREDS = os.environ.get("AIWF_CREDS", "~/.config/ai-workflow/credentials")
PROMPT = ("[wiki-watch] {n} thay đổi mới trên wiki ({titles}). Chi tiết: {files}. "
          "Đọc rồi chạy theo project flow skill: cái gì tự quyết được thì làm luôn, chỗ mâu thuẫn ghi câu hỏi cho BA, "
          "xong báo về Telegram.")


def creds(path, *keys):
    vals = {k: os.environ.get(k) for k in keys}
    for one in str(path).split(":"):
        p = Path(os.path.expanduser(one))
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                k, _, v = line.partition("=")
                if k.strip() in vals and not vals[k.strip()] and v.strip():
                    vals[k.strip()] = v.strip().strip("'\"")
    missing = [k for k, v in vals.items() if not v]
    if missing:
        sys.exit(f"missing {', '.join(missing)} (env or {path})")
    return vals


def api(base, key, method, payload):
    req = urllib.request.Request(f"{base.rstrip('/')}/api/{method}", data=json.dumps(payload).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.load(r).get("data", [])


def comment_text(node):
    if isinstance(node, dict):
        parts = [str(node["text"])] if node.get("text") else []
        parts += [comment_text(c) for c in node.get("content") or []]
        return " ".join(p for p in parts if p).strip()
    if isinstance(node, list):
        return " ".join(comment_text(x) for x in node).strip()
    return ""


def by(item, field):
    return ((item.get(field) or {}).get("name") or "").strip()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--collection", required=True)
    ap.add_argument("--author", action="append", default=[], help="only changes by people whose name contains this (repeatable)")
    ap.add_argument("--state")
    ap.add_argument("--inbox")
    ap.add_argument("--pane")
    ap.add_argument("--creds", default=DEFAULT_CREDS)
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-chars", type=int, default=8000, help="per page body in the inbox file")
    a = ap.parse_args(argv)

    c = creds(a.creds, "OUTLINE_URL", "OUTLINE_API_KEY")
    base, key = c["OUTLINE_URL"], c["OUTLINE_API_KEY"]
    state_path = Path(os.path.expanduser(a.state or f"~/.config/ai-workflow/state/outline-{a.collection}.json"))
    authors = [x.lower() for x in a.author]

    def wanted(name):
        return not authors or any(x in name.lower() for x in authors)

    docs = api(base, key, "documents.list", {"collectionId": a.collection, "sort": "updatedAt",
                                               "direction": "DESC", "limit": 40})
    try:
        comments = api(base, key, "comments.list", {"collectionId": a.collection, "sort": "createdAt",
                                                     "direction": "DESC", "limit": 40})
    except Exception:
        comments = []
    doc_ids = {d["id"] for d in docs}
    now_docs = {d["id"]: d.get("updatedAt", "") for d in docs if wanted(by(d, "updatedBy"))}
    now_cmts = {x["id"]: x.get("createdAt", "") for x in comments
                if wanted(by(x, "createdBy")) and (not x.get("documentId") or x.get("documentId") in doc_ids)}

    prev = json.loads(state_path.read_text()) if state_path.exists() else None
    if a.init or prev is None:
        if not a.dry_run:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps({"docs": now_docs, "comments": now_cmts}, indent=1))
        return 0

    new_docs = [d for d in docs if d["id"] in now_docs and prev["docs"].get(d["id"]) != now_docs[d["id"]]]
    new_cmts = [x for x in comments if x["id"] in now_cmts and x["id"] not in prev["comments"]]
    if not new_docs and not new_cmts:
        return 0

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    blocks, titles = [], []
    for d in new_docs:
        titles.append(d.get("title", "?"))
        blocks.append(f"## Trang: {d.get('title')}\n{base.rstrip('/')}{d.get('url', '')}\n"
                      f"cập nhật bởi {by(d, 'updatedBy')} lúc {d.get('updatedAt')}\n\n{(d.get('text') or '')[:a.max_chars]}")
    for x in new_cmts:
        titles.append("comment")
        blocks.append(f"## Comment của {by(x, 'createdBy')} lúc {x.get('createdAt')} (doc {x.get('documentId')})\n\n"
                      f"{comment_text(x.get('data'))}")
    body = "\n\n".join(blocks)

    sent = False
    files = []
    if a.pane and not a.dry_run:
        inbox = Path(os.path.expanduser(a.inbox or "."))
        inbox.mkdir(parents=True, exist_ok=True)
        f = inbox / f"wiki-{stamp}.md"
        f.write_text(body, encoding="utf-8")
        files.append(str(f))
        code, reason = tmux_prompt.pane_state(a.pane)
        if code == 0:
            short = ", ".join(re.sub(r"\s+", " ", t)[:60] for t in titles[:5])
            tmux_prompt.send(a.pane, PROMPT.format(n=len(titles), titles=short, files=", ".join(files)))
            sent = True
        else:
            print(f"Không giao được cho {a.pane}: {reason}. Thay đổi đang chờ:\n")
    if not sent:
        print(body)
    if not a.dry_run and (sent or not a.pane):
        state_path.write_text(json.dumps({"docs": {**prev["docs"], **now_docs},
                                          "comments": {**prev["comments"], **now_cmts}}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
