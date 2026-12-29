#!/usr/bin/env python3
"""The Plane board of a pilot-mode project: create it, read cards, move them. Standard library only.

  plane_board.py --workspace acme --project WID setup --name "Widget"          show what is missing
  plane_board.py --workspace acme --project WID setup --name "Widget" --apply  create it (never deletes)
  plane_board.py --workspace acme --project WID check                         columns and labels (read-only)
  plane_board.py --workspace acme --project WID list [column ...]             cards per column
  plane_board.py --workspace acme --project WID show WID-12                   one card with its comments
  plane_board.py --workspace acme --project WID move WID-12 "In Progress" [--comment "..."]
  plane_board.py --workspace acme --project WID comment WID-12 "..."

move follows the workflow and refuses the rest: only people put cards in Backlog, Todo or Cancel;
Escalation needs a comment with the question; Done needs --approval <id>, an approved record in
<workdir>/approvals/ whose text names the card.
A project without UAT adds --done-on <org/repo>:<branch>: the board has no UAT column, and Done means
merged into that branch. Done then needs --pr <url> of a merged pull request that names the card.

Token: PLANE_API_TOKEN from the environment, the credentials file (--creds) or the macOS keychain
item plane-api-token. It is never printed. PLANE_API_URL overrides https://api.plane.so.
Exit codes: 0 ok, 1 Plane error or board incomplete, 3 move refused, 78 no token.
"""
import argparse
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

DEFAULT_CREDS = os.environ.get("AIWF_CREDS", "~/.config/ai-workflow/credentials")
AGENT = "[agent]"  # starts every comment written here, so a person's answer stands out even on a shared account
# name -> (Plane state group, colour, meaning), in board order
COLUMNS = {
    "Backlog": ("backlog", "#94A3B8", "Draft; agents ignore it"),
    "Todo": ("unstarted", "#64748B", "Approved by a person; an agent may start"),
    "In Queue": ("unstarted", "#0891B2", "Picked up by the watcher, waiting its turn"),
    "In Progress": ("started", "#2563EB", "An agent is working on it"),
    "PR": ("started", "#7C3AED", "Pull request open; CI and review"),
    "UAT": ("started", "#D97706", "Merged and deployed on UAT"),
    "Escalation": ("started", "#DC2626", "Needs an answer from a person; the question is in a comment"),
    "Done": ("completed", "#16A34A", "Released"),
    "Cancel": ("cancelled", "#6B7280", "Dropped by a person"),
}
ALIASES = {"cancelled": "Cancel", "canceled": "Cancel"}  # Plane's own default column
LABELS = {"bug": "#DC2626", "feature": "#16A34A", "update": "#2563EB", "chore": "#6B7280",
          "ui": "#DB2777", "api": "#7C3AED", "db": "#D97706", "infra": "#0891B2"}
MOVES = {  # what the orchestrator may do; everything else is a person's move
    "In Queue": ["In Progress", "Escalation"],
    "In Progress": ["PR", "Escalation"],
    "PR": ["In Progress", "UAT", "Escalation"],
    "UAT": ["In Progress", "Done", "Escalation"],
    "Escalation": ["In Progress"],
}


class PlaneError(Exception):
    def __init__(self, msg, status=None):
        super().__init__(msg)
        self.status = status


def canonical(name):
    known = {c.lower(): c for c in COLUMNS}
    return known.get(name.strip().lower()) or ALIASES.get(name.strip().lower())


def find_token(creds):
    if os.environ.get("PLANE_API_TOKEN", "").strip():
        return os.environ["PLANE_API_TOKEN"].strip()
    for one in str(creds).split(":"):
        p = Path(os.path.expanduser(one))
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                k, _, v = line.partition("=")
                if k.strip() == "PLANE_API_TOKEN" and v.strip().strip("'\""):
                    return v.strip().strip("'\"")
    if sys.platform == "darwin":
        r = subprocess.run(["security", "find-generic-password", "-s", "plane-api-token", "-w"],
                           capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    print(f"missing PLANE_API_TOKEN (env, {creds} or keychain plane-api-token)", file=sys.stderr)
    sys.exit(78)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # following one would send the token to another address
        return None


class Text(HTMLParser):
    """Readable text from Plane's rich text."""
    SKIP = {"script", "style"}

    def __init__(self):
        super().__init__()
        self.out, self.skip, self.href = [], 0, None

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        if tag in self.SKIP:
            self.skip += 1
        elif re.fullmatch(r"h[1-6]", tag):
            self.out.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in ("p", "div", "pre", "blockquote", "tr"):
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag == "br":
            self.out.append("\n")
        elif tag == "a":
            self.href = at.get("href")
        elif tag in ("img", "image-component"):
            self.out.append(f"\n[image: {at.get('alt') or at.get('src') or 'see the card'}]\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "a" and self.href:
            self.out.append(f" ({self.href})")
            self.href = None

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def to_text(markup):
    p = Text()
    p.feed(markup or "")
    p.close()
    text = re.sub(r"\n- \s*\n", "\n- ", "".join(p.out))  # <li><p>x</p></li>
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class Board:
    def __init__(self, workspace, project, token, done_on=None):
        if done_on and not re.fullmatch(r"[\w.-]+/[\w.-]+:[\w./-]+", done_on):
            raise PlaneError("--done-on looks like org/repo:branch")
        self.done_on = done_on
        self.names = [c for c in COLUMNS if c != "UAT" or not done_on]
        if not re.fullmatch(r"[\w-]+", workspace) or not re.fullmatch(r"\w+", project):
            raise PlaneError("--workspace is the slug from app.plane.so/<slug>/, --project the WID in WID-12")
        self.ws, self.key, self.token = workspace, project.upper(), token
        self._pid = None

    def api(self, method, path, params=None, body=None):
        base = os.environ.get("PLANE_API_URL", "https://api.plane.so").rstrip("/")
        url = f"{base}/api/v2/workspaces/{self.ws}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"X-Api-Key": self.token, "Content-Type": "application/json",
                                              "User-Agent": "ai-workflow"})
        for last in (False, True):
            try:
                with urllib.request.build_opener(NoRedirect).open(req, timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429 and not last:  # throttled: the request was not carried out
                    wait = e.headers.get("Retry-After") or ""
                    time.sleep(min(int(wait) if wait.isdigit() else 5, 60))
                    continue
                detail = e.read().decode(errors="replace")[:400]
                raise PlaneError(f"Plane answered HTTP {e.code} to {method} {path}: {detail}", e.code)
            except (OSError, ValueError) as e:
                raise PlaneError(f"cannot reach Plane: {getattr(e, 'reason', e)}")

    def listing(self, path, **params):
        items, offset = [], 0
        while True:
            page = self.api("GET", path, {**params, "per_page": 100, "offset": offset})
            items += page["data"]
            offset = page.get("next")
            if not offset:
                return items

    def find_project(self):
        for p in self.listing("projects/"):
            if p["identifier"].upper() == self.key:
                return p["id"]
        return None

    def path(self, rest):
        self._pid = self._pid or self.find_project()
        if not self._pid:
            raise PlaneError(f"no project {self.key} in workspace {self.ws} (run setup, or check access)")
        return f"projects/{self._pid}/{rest}"

    def states(self):
        return self.listing(self.path("states/"))

    def columns(self):
        """column name -> state id, for the columns the board has."""
        out = {}
        for s in self.states():
            name = canonical(s["name"])
            if name in self.names and (name not in out or s["name"].lower() == name.lower()):
                out[name] = s["id"]
        return out

    def cards(self, state_ids):
        return self.listing(self.path("work-items/"), state_id__in=",".join(state_ids)) if state_ids else []

    def card(self, ref):
        return self.api("GET", self.path(f"work-items/{ref}/"))

    def comments(self, card_id):
        found = self.listing(self.path(f"work-items/{card_id}/comments/"))
        return sorted((c for c in found if not c.get("hidden_at")), key=lambda c: c["created_at"])

    def set_column(self, card_id, state_id):
        self.api("PATCH", self.path(f"work-items/{card_id}/"), body={"state_id": state_id})

    def add_comment(self, card_id, text, link=""):
        body = html.escape(f"{AGENT} {text.strip()}").replace("\n", "<br>")
        if link:
            shown = html.escape(link)
            body = body.replace(shown, f'<a href="{shown}">{shown}</a>')
        self.api("POST", self.path(f"work-items/{card_id}/comments/"), body={"comment_html": f"<p>{body}</p>"})

    def url(self, identifier):
        return f"{os.environ.get('PLANE_WEB_URL', 'https://app.plane.so').rstrip('/')}/{self.ws}/browse/{identifier}/"

    def render(self, card, column):
        """The card as Markdown, for the inbox file and `show`."""
        full = card if "description_html" in card else self.card(card["id"])
        names = {x["id"]: x["name"] for x in self.listing(self.path("labels/"))}
        labels = ", ".join(names.get(i, "?") for i in full.get("label_ids") or []) or "-"
        parts = [f"# {full['identifier']}: {full['name']}",
                 f"{self.url(full['identifier'])}\ncolumn: {column} | priority: {full.get('priority') or 'none'} | labels: {labels}",
                 to_text(full.get("description_html")) or "(no description)"]
        comments = self.comments(full["id"])
        if comments:
            parts.append(f"## Comments ({AGENT} = written by the orchestrator)")
            parts += [f"### {c['created_at']}\n{to_text(c.get('comment_html'))}" for c in comments]
        return "\n\n".join(parts) + "\n"


# Plane shows an empty page instead of the columns while a project has no card; the watcher never takes cards from Backlog
SAMPLE = "Sample card: keeps the board visible, no work to do"
SAMPLE_TEXT = "Example only. It stays in Backlog, so no agent picks it up. Do not move it to Todo."


def has_sample(b):
    return any(x["name"] == SAMPLE for x in b.listing(b.path("work-items/")))


def missing_labels(b):
    have = {x["name"].lower() for x in b.listing(b.path("labels/"))}
    return [n for n in LABELS if n not in have]


def cmd_setup(b, a):
    """Create what is missing; what exists is left as it is."""
    pid = b.find_project()
    if not pid:
        print(f"{'create' if a.apply else 'would create'} project {b.key} \"{a.name or b.key}\" in {b.ws}")
        if a.apply:
            pid = b.api("POST", "projects/", body={"name": a.name or b.key, "identifier": b.key})["id"]
    b._pid = pid
    seq = {}
    for s in (b.states() if pid else []):
        seq.setdefault(canonical(s["name"]) or s["name"], s.get("sequence") or 0)
    order, prev = b.names, 0
    for i, name in enumerate(order):
        if name in seq:
            prev = seq[name]
            continue
        after = [seq[n] for n in order[i + 1:] if n in seq and seq[n] > prev]
        prev = seq[name] = (prev + min(after)) / 2 if after else prev + 10000
        group, colour, meaning = COLUMNS[name]
        print(f"{'create' if a.apply else 'would create'} column {name} ({group})")
        if a.apply:
            b.api("POST", b.path("states/"), body={"name": name, "group": group, "color": colour,
                                                   "description": meaning, "sequence": prev})
    for n in (missing_labels(b) if pid else LABELS):
        print(f"{'create' if a.apply else 'would create'} label {n}")
        if a.apply:
            b.api("POST", b.path("labels/"), body={"name": n, "color": LABELS[n]})
    if not pid or not has_sample(b):
        print(f"{'create' if a.apply else 'would create'} the sample card in Backlog")
        if a.apply:
            b.api("POST", b.path("work-items/"), body={"name": SAMPLE, "state_id": b.columns()["Backlog"], "priority": "none",
                                                       "description_html": f"<p>{SAMPLE_TEXT}</p>"})
    if a.apply:
        return cmd_check(b, a)
    print("nothing was changed; add --apply to create what is listed")
    return 0


def cmd_check(b, a):
    cols = b.columns()
    missing = [c for c in b.names if c not in cols]
    labels = missing_labels(b)
    print(f"project {b.ws}/{b.key}: ok")
    print("columns " + ("ok" if not missing else "MISSING " + ", ".join(missing)))
    print("labels  " + ("ok" if not labels else "MISSING " + ", ".join(labels)))
    return 1 if missing or labels else 0


def need(cols, name):
    want = canonical(name)
    if not want:
        raise PlaneError(f"unknown column {name}; one of: {', '.join(COLUMNS)}")
    if want not in cols:
        raise PlaneError(f"the board has no column {want} (run setup)")
    return want


def cmd_list(b, a):
    cols = b.columns()
    wanted = [need(cols, c) for c in a.columns] or [c for c in COLUMNS if c in cols and c not in ("Backlog", "Done", "Cancel")]
    names = {cols[c]: c for c in wanted}
    cards = b.cards(list(names))
    for c in wanted:
        for x in sorted((x for x in cards if names.get(x["state_id"]) == c), key=lambda x: x["sequence_id"]):
            print(f"{c:<12} {x['identifier']}  [{x.get('priority') or 'none'}]  {x['name']}")
    return 0


def cmd_show(b, a):
    card = b.card(a.card)
    name = {v: k for k, v in b.columns().items()}.get(card["state_id"], "?")
    print(b.render(card, name), end="")
    return 0


def names_card(key, text):
    return re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", text or "", re.I)


def not_merged(b, a, card):
    """Why --pr does not prove that the card is merged, or None."""
    repo, branch = b.done_on.split(":", 1)
    if not re.fullmatch(rf"https://github\.com/{re.escape(repo)}/pull/\d+", a.pr or "", re.I):
        return f"Done means merged into {branch}: give --pr https://github.com/{repo}/pull/<number>"
    try:
        r = subprocess.run(["gh", "pr", "view", a.pr, "--json", "state,baseRefName,headRefName,title"],
                           capture_output=True, text=True, timeout=60)
        pr = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pr = None
    if not pr:
        return f"cannot read {a.pr} with gh"
    if pr["state"] != "MERGED" or pr["baseRefName"] != branch:
        return f"{a.pr} is {pr['state']} into {pr['baseRefName']}, not merged into {branch}"
    if not (names_card(card["identifier"], pr["title"]) or names_card(card["identifier"], re.sub(r"(?<=\d)-.*", "", pr["headRefName"]))):
        return f"{a.pr} does not name {card['identifier']} in its title or branch"
    return None


def refusal(b, a, card, now, to):
    """Why this move is not allowed, or None."""
    moves = MOVES.get(now, [])
    if b.done_on:
        moves = ["Done" if m == "UAT" else m for m in moves]
    if to not in moves:
        allowed = ", ".join(moves) or "nothing: a person moves it"
        return f"{card['identifier']} is in {now}; from there you may move it to: {allowed}"
    if to == "Escalation" and not a.comment:
        return "Escalation needs --comment with the question for the person"
    if to == "Done" and b.done_on:
        return not_merged(b, a, card)
    if to == "Done":
        if not a.approval or not re.fullmatch(r"[\w.-]+", a.approval):
            return "Done means on PROD: give --approval <id> of the approved release"
        f = Path(a.workdir).expanduser() / "approvals" / f"{a.approval}.json"
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return f"no approval record {f}"
        if rec.get("status") != "approved":
            return f"approval {a.approval} is {rec.get('status')}, not approved"
        if not names_card(card["identifier"], rec.get("what")):
            return f"approval {a.approval} does not name {card['identifier']}; ask again with the full list of cards"
    return None


def cmd_move(b, a):
    cols = b.columns()
    to = need(cols, a.column)
    card = b.card(a.card)
    now = {v: k for k, v in cols.items()}.get(card["state_id"], "a column outside the workflow")
    if now == to:
        print(f"{card['identifier']} is already in {to}")
        return 0
    why = refusal(b, a, card, now, to)
    if why:
        print(f"refused: {why}", file=sys.stderr)
        return 3
    if a.comment:  # first, so a card never sits in Escalation without its question
        b.add_comment(card["id"], a.comment)
    b.set_column(card["id"], cols[to])
    print(f"{card['identifier']}: {now} -> {to}")
    return 0


def cmd_comment(b, a):
    card = b.card(a.card)
    b.add_comment(card["id"], a.text)
    print(f"commented on {card['identifier']}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", required=True, help="slug from app.plane.so/<slug>/")
    ap.add_argument("--project", required=True, help="project identifier, the WID in WID-12")
    ap.add_argument("--creds", default=DEFAULT_CREDS)
    ap.add_argument("--done-on", metavar="ORG/REPO:BRANCH", help="project without UAT: Done = merged into this branch")
    ap.add_argument("--workdir", default=".", help="project work dir, where approvals/ is")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("setup")
    p.add_argument("--name", help="project name when it has to be created")
    p.add_argument("--apply", action="store_true")
    p.set_defaults(fn=cmd_setup)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    p = sub.add_parser("list")
    p.add_argument("columns", nargs="*")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("show")
    p.add_argument("card")
    p.set_defaults(fn=cmd_show)
    p = sub.add_parser("move")
    p.add_argument("card")
    p.add_argument("column")
    p.add_argument("--comment")
    p.add_argument("--approval", help="id of the approved release (for Done)")
    p.add_argument("--pr", help="url of the merged pull request (for Done with --done-on)")
    p.set_defaults(fn=cmd_move)
    p = sub.add_parser("comment")
    p.add_argument("card")
    p.add_argument("text")
    p.set_defaults(fn=cmd_comment)
    a = ap.parse_args(argv)
    ref = getattr(a, "card", None)
    if ref and not re.fullmatch(rf"{re.escape(a.project)}-\d+", ref, re.I):
        ap.error(f"card must look like {a.project.upper()}-12")
    try:
        return a.fn(Board(a.workspace, a.project, find_token(a.creds), a.done_on), a)
    except PlaneError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
