#!/usr/bin/env python3
"""Watch one Slack channel and hand new requests to the orchestrator in tmux.

  slack_watch.py --channel C0123 --me U0456 --pane example:0.0 --inbox ~/work/widget-wt/slack-inbox
  slack_watch.py --channel C0123 --init        mark everything current as seen, print nothing (run once first)
  slack_watch.py --channel C0123 --dry-run     show what would be handed over, change nothing

Kinds of message picked up (choose with --kinds, default all):
  mention   tags --me              broadcast  @channel / @here
  thread    new reply in a thread --me took part in
  request   any other new human message
Messages written by --me, by bots, or that --me already reacted to / replied after are skipped.

With --pane: one markdown file per message (with thread context) in --inbox, one prompt into the pane,
nothing printed. If the pane is not ready the messages are printed and stay unseen, so they are retried.
Token: SLACK_BOT_TOKEN (env or credentials file). Scopes: channels:history / groups:history, users:read.
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tmux_prompt  # noqa: E402

DEFAULT_CREDS = os.environ.get("AIWF_CREDS", "~/.config/ai-workflow/credentials")
SLACK_API = os.environ.get("AIWF_SLACK_API", "https://slack.com/api")
PROMPT = ("[slack-watch] {n} tin mới trong #{channel}: {files}. Đọc từng file, xử lý theo project flow skill "
          "(trả lời được thì trả lời, việc thì làm end to end), xong báo Telegram.")
TOKEN = None
_names = {}


def creds(path, key):
    if os.environ.get(key):
        return os.environ[key]
    for one in str(path).split(":"):
        p = Path(os.path.expanduser(one))
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                k, _, v = line.partition("=")
                if k.strip() == key and v.strip():
                    return v.strip().strip("'\"")
    sys.exit(f"missing {key} (env or {path})")


def call(method, **params):
    req = urllib.request.Request(f"{SLACK_API}/{method}?" + urllib.parse.urlencode(params),
                                 headers={"Authorization": "Bearer " + TOKEN})
    with urllib.request.urlopen(req, timeout=25) as r:
        d = json.load(r)
    if not d.get("ok"):
        raise RuntimeError(f"slack {method}: {d.get('error')}")
    return d


def name(uid):
    if uid not in _names:
        try:
            u = call("users.info", user=uid)["user"]
            _names[uid] = u.get("real_name") or u.get("name") or uid
        except Exception:
            _names[uid] = uid
    return _names[uid]


def clean(text):
    text = re.sub(r"<@(\w+)>", lambda m: "@" + name(m.group(1)), text or "")
    text = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"\2 (\1)", text)
    return re.sub(r"<(https?://[^>]+)>", r"\1", text).replace("&gt;", ">").replace("&lt;", "<").replace("&amp;", "&")


def fmt(m):
    when = datetime.datetime.fromtimestamp(float(m["ts"])).strftime("%d/%m %H:%M")
    files = ", ".join(f.get("name", "?") for f in m.get("files", []))
    return f"[{when}] {name(m['user']) if m.get('user') else 'bot'}: {clean(m.get('text'))}" + (f"  [files: {files}]" if files else "")


def collect(channel, me, kinds, lookback_days):
    oldest = str(time.time() - lookback_days * 86400)
    out = []
    for p in call("conversations.history", channel=channel, oldest=oldest, limit=200)["messages"]:
        thread = call("conversations.replies", channel=channel, ts=p["ts"], limit=200)["messages"] if p.get("reply_count") else [p]
        for i, m in enumerate(thread):
            if not m.get("user") or m.get("bot_id") or m.get("subtype") or (me and m["user"] == me):
                continue
            text = m.get("text", "")
            if me and f"<@{me}>" in text:
                kind = "mention"
            elif any(t in text for t in ("<!channel>", "<!here>", "<!everyone>")):
                kind = "broadcast"
            elif me and i > 0 and any(x.get("user") == me for x in thread[:i]):
                kind = "thread"
            else:
                kind = "request"
            if kind not in kinds:
                continue
            handled = bool(me) and (any(me in r.get("users", []) for r in m.get("reactions", []))
                                    or any(x.get("user") == me for x in thread[i + 1:]))
            out.append((m, thread, kind, handled))
    return out


def main(argv=None):
    global TOKEN
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--channel", required=True)
    ap.add_argument("--channel-name", default="channel")
    ap.add_argument("--me", help="Slack user id of the person the agent works for")
    ap.add_argument("--kinds", default="mention,broadcast,thread,request")
    ap.add_argument("--lookback-days", type=int, default=7)
    ap.add_argument("--state")
    ap.add_argument("--inbox")
    ap.add_argument("--pane")
    ap.add_argument("--creds", default=DEFAULT_CREDS)
    ap.add_argument("--init", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    TOKEN = creds(a.creds, "SLACK_BOT_TOKEN")
    state_path = Path(os.path.expanduser(a.state or f"~/.config/ai-workflow/state/slack-{a.channel}.json"))
    seen = set(json.loads(state_path.read_text())["seen"]) if state_path.exists() else None

    items = collect(a.channel, a.me, set(a.kinds.split(",")), a.lookback_days)
    if a.init or seen is None:
        if not a.dry_run:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps({"seen": sorted(m["ts"] for m, *_ in items)}))
        return 0

    new = [(m, t, k) for m, t, k, handled in items if m["ts"] not in seen and not handled]
    if not new:
        return 0

    sent, files, text_out = False, [], []
    inbox = Path(os.path.expanduser(a.inbox or "."))
    for m, thread, kind in new:
        ctx = "\n".join(fmt(x) for x in thread[-8:]) if len(thread) > 1 else fmt(m)
        body = (f"# Slack #{a.channel_name} · {kind}\n\nts: {m['ts']} · thread: {m.get('thread_ts', m['ts'])}\n\n"
                f"## Tin cần xử lý\n{fmt(m)}\n\n## Ngữ cảnh\n{ctx}\n")
        text_out.append(body)
        if a.pane and not a.dry_run:
            inbox.mkdir(parents=True, exist_ok=True)
            f = inbox / f"slack-{m['ts'].replace('.', '-')}.md"
            f.write_text(body, encoding="utf-8")
            files.append(str(f))
    if files:
        code, reason = tmux_prompt.pane_state(a.pane)
        if code == 0:
            tmux_prompt.send(a.pane, PROMPT.format(n=len(files), channel=a.channel_name, files=", ".join(files)))
            sent = True
        else:
            print(f"Không giao được cho {a.pane}: {reason}. Tin đang chờ:\n")
    if not sent:
        print("\n---\n".join(text_out))
    if not a.dry_run and (sent or not a.pane):
        seen |= {m["ts"] for m, *_ in new}
        state_path.write_text(json.dumps({"seen": sorted(seen, key=float)[-3000:]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
