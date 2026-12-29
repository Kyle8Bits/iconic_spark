"""Status pages: one public, read-only page per card, served apart from the control page.

- Its own port, and only GET of /s/<token>. It has no sign-in, no form, and no way to reach an action.
- While a card is on its way (Todo to PR, UAT) it shows the column and the live screen of the project's session, as
  text and with known secrets hidden. In Escalation, Done and Cancel it shows one sentence instead.
- The screen belongs to the session, not to the card: while a card waits, it shows the card that is worked on.
- A visit never asks Plane; the screen is read at most every 2 seconds, however many people watch.
"""
import base64
import hashlib
import html
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler

STEPS = ["Todo", "In Queue", "In Progress", "PR", "UAT", "Done"]
WATCHED = ("Todo", "In Queue", "In Progress", "PR", "UAT")  # columns with the live screen
MEANING = {
    "Backlog": "Draft, not started yet", "Todo": "Waiting to be picked up", "In Queue": "Picked up, waiting its turn",
    "In Progress": "Being built", "PR": "Pull request open", "UAT": "On the test site, waiting for approval"}
FINAL = {"Escalation": "This ticket needs Techlead escalation", "Done": "This ticket is done and merged", "Cancel": "This ticket was cancelled"}

KEYLIKE = re.compile(r"""\bsk-[\w-]{16,}|\bxox[abprs]-[\w-]{10,}|\bgh[a-z]_\w{20,}|\bgithub_pat_\w{20,}|\bAKIA[0-9A-Z]{16}\b|\b\d{8,10}:AA[\w-]{30,}
|\bplane_api_\w+|\beyJ[\w-]{10,}\.[\w.-]+|(?<=://)[^\s/:@]*:[^\s/@]+(?=@)|-----BEGIN[ A-Z]*PRIVATE\ KEY-----[\s\S]*?(?:-----END[ A-Z]*-----|\Z)
|(?i:(?<=bearer\ )[\w.~+/-]{12,}=*)""", re.X)
NAMED = re.compile(r"""(?i)([\w-]*(?:password|passwd|secret|token|api_?key|access_?key|private_?key)["']?\s*[:=]\s*["']?)([^\s"'<>{}()]{6,})""")


def hide(text, known=()):
    """Text without the secrets this machine knows and without what looks like one."""
    for value in sorted(known, key=len, reverse=True):
        text = text.replace(value, "(hidden)")
    return NAMED.sub(r"\1(hidden)", KEYLIKE.sub("(hidden)", text))


STYLE = """<style>:root{--bg:#fff;--card:#f5f5eb;--line:#d2d2c8;--text:#14140f;--soft:#66665c;color-scheme:light dark}
@media(prefers-color-scheme:dark){:root{--bg:#14140f;--card:#24241e;--line:#4a4a41;--text:#f5f5eb;--soft:#b9b9ad}}
body{margin:0;min-height:100vh;display:grid;place-content:center;padding:20px 0;box-sizing:border-box;background:var(--bg);color:var(--text);font:16px/1.45 Inter,system-ui,sans-serif}
main{box-sizing:border-box;width:min(1000px,94vw);background:var(--card);border-radius:28px;padding:32px;display:grid;gap:20px}
h1{margin:0;font-size:44px;font-weight:500;letter-spacing:-.03em;line-height:1}p{margin:0}.soft{color:var(--soft)}
.now{background:#beff50;color:#14140f;border-radius:20px;padding:16px 20px}.now b{display:block;font-size:24px;font-weight:500}
ol{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}li{border:1px solid var(--line);border-radius:99px;padding:3px 12px;font-size:14px;color:var(--soft)}
li.past{color:var(--text);border-color:var(--text)}li[aria-current]{background:var(--text);color:var(--bg);border-color:var(--text)}"""
SCRIPT = """const main=document.querySelector('main'),down=()=>{const p=main.querySelector('pre');if(p)p.scrollTop=p.scrollHeight};down()
setInterval(async()=>{if(document.hidden)return;try{const r=await fetch(location.pathname+'/live',{cache:'no-store'}),t=await r.text();if(!r.ok&&r.status!=404)throw 0;if(t!=main.dataset.was){main.dataset.was=t;main.innerHTML=t;down()}document.body.className=''}catch(e){document.body.className='lost'}},3000)"""
CSP = ("default-src 'none'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'; "
       f"script-src 'sha256-{base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()}'")
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Live status</title>
STYLE
h1.end{font-size:clamp(34px,6vw,64px);max-width:14em}.head{display:flex;flex-wrap:wrap;gap:20px;align-items:end;justify-content:space-between}
.ask{border:2px solid var(--text);border-radius:20px;padding:14px 20px;font-weight:500}pre{margin:0;background:#0b0b07;color:#e4e4da;border-radius:20px;padding:16px 18px;height:min(56vh,560px);overflow:auto;font:12.5px/1.42 ui-monospace,Menlo,Consolas,monospace;white-space:pre}
.lost main::after{content:"Connection lost, trying again"}</style><body><main>%s</main><script>""".replace("STYLE", STYLE) + SCRIPT + "</script></body></html>"
ENDED = '<h1 class="end">This link is closed</h1><p class="soft">The card was deleted, or the link was closed by its owner.</p>'


class Links:
    """token -> {slug, card, closed, posted}, kept in a file so that links outlive a restart of the program.

    `live(slug)` gives {"screen", "session"}. The boards come in through seen()."""

    def __init__(self, file, live, clock=time.time):
        self.file, self.live, self.clock = file, live, clock
        self.lock, self.boards = threading.RLock(), {}
        try:
            old = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        self.links, self.since = old.get("links", {}), old.get("since", "")

    def save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        part = self.file.with_suffix(".part")
        part.unlink(missing_ok=True)
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump({"links": self.links, "since": self.since}, f)
        part.replace(self.file)

    def find(self, slug, card):
        return next(((t, x) for t, x in self.links.items() if (x["slug"], x["card"]) == (slug, card)), (None, None))

    def add(self, slug, card):
        with self.lock:
            token, link = self.find(slug, card)
            if link and not link["closed"]:
                return token
            self.links.pop(token, None)  # after End link the old address stays dead
            token = secrets.token_urlsafe(24)
            self.links[token] = {"slug": slug, "card": card, "closed": False, "posted": ""}
            self.save()
            return token

    def end(self, slug, card):
        with self.lock:
            link = self.find(slug, card)[1]
            if link:
                link["closed"] = True  # remembered, so that it is not attached to the card again by itself
                self.save()

    def shared(self):
        with self.lock:
            return [{"slug": x["slug"], "card": x["card"]} for x in self.links.values() if not x["closed"]]

    def posted(self, token, base):
        with self.lock:
            if token in self.links:
                self.links[token]["posted"] = base
                self.save()

    def start_attaching(self):
        """Cards made from now on get their link by themselves; older ones once they are in Todo or further."""
        with self.lock:
            if not self.since:
                self.since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(self.clock()))
                self.save()

    def seen(self, slug, project, columns, cards, person_merges):
        """What the board looks like now; cards is {key: column}."""
        with self.lock:
            self.boards[slug] = {"project": project, "columns": columns, "cards": cards, "person_merges": person_merges, "at": self.clock()}

    def body(self, token):
        """The inside of a page, or None when the link is closed or never was."""
        with self.lock:
            link = self.links.get(token)
            if not link or link["closed"]:
                return None
            slug, card, board = link["slug"], link["card"], self.boards.get(link["slug"])
        e = html.escape
        if not board:
            return f'<h1>{e(card)}</h1><p class="soft">Reading the board…</p>'
        col = board["cards"].get(card)
        if not col:
            return None
        name = f'<div><p class="soft">{e(board["project"])}</p><h1>{e(card)}</h1></div>'
        old = int(self.clock() - board["at"])
        late = f'<p class="soft">The board was last read {old // 60} min ago.</p>' if old >= 120 else ""
        if col in FINAL:
            return f'<p class="soft">{e(board["project"])}, {e(card)}</p><h1 class="end">{FINAL[col]}</h1>{late}'
        steps = [s for s in STEPS if s in board["columns"]]
        at = steps.index(col) if col in steps else -1
        out = f'<div class="head">{name}<div class="now"><b>{e(col)}</b>{e(MEANING.get(col, ""))}</div></div>'
        out += "<ol>" + "".join(f'<li{" class=past" if i < at else " aria-current=step" if i == at else ""}>{e(s)}</li>' for i, s in enumerate(steps)) + "</ol>"
        if col == "PR":
            out += '<p class="ask">' + ("Ask your Techlead to allow the merge on Telegram." if board["person_merges"] else "It is merged by itself once the checks pass.") + "</p>"
        if col in WATCHED:
            now = self.live(slug)
            other = next((c for c, k in board["cards"].items() if k in ("In Progress", "PR") and c != card), "")
            about = f"{now['session']}. " + (f"The screen shows {other}, the card before this one." if other and col in ("Todo", "In Queue") else "Read-only.")
            out += f'<p class="soft">{e(about)}</p>' + (f'<pre tabindex="0" aria-label="Live screen">{e(now["screen"])}</pre>' if now["screen"] else "")
        return out + late


def handler(links):
    class Handler(BaseHTTPRequestHandler):
        timeout = 10  # a visitor that sends nothing does not hold a thread
        server_version, sys_version = "status", ""

        def do_GET(self):
            m = re.fullmatch(r"/s/([\w-]{20,64})(/live)?", self.path)
            body = links.body(m[1]) if m else None
            data = (body or ENDED) if m and m[2] else PAGE.replace("%s", body or ENDED, 1)
            data = data.encode("utf-8", "replace")
            self.send_response(200 if body else 404)
            for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                         ("X-Robots-Tag", "noindex, nofollow"), ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff"),
                         ("Content-Security-Policy", CSP)):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    return Handler
