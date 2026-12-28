#!/usr/bin/env python3
"""Pilot mode: take approved cards from a Plane board and hand them to the orchestrator, one at a time.

  plane_watch.py --workspace acme --project WID --pane widget:0.0 --inbox ~/work/widget-wt/inbox
  plane_watch.py --workspace acme --project WID --dry-run      show what it would do, change nothing

Each run:
  1. a card an agent already had that a person cancelled, pulled back to Backlog or deleted
     -> tells the orchestrator to stop (and revert, if it was merged)
  2. every card in Todo -> In Queue
  3. nothing In Progress or PR -> writes the top card of In Queue (priority, then oldest) with its
     comments to --inbox and types one prompt into the pane. The orchestrator moves the card on.
A card handed over but still In Queue after --retry-after minutes is handed over again.

There is no --init: the board itself says what is waiting. Prints nothing when all is well; if the
pane is not ready it says so once, keeps everything pending and tries again next run.
Token: see plane_board.py. It is never printed.
"""
import argparse
import fcntl
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plane_board as pb  # noqa: E402
import tmux_prompt  # noqa: E402

LIVE = ["Todo", "In Queue", "In Progress", "PR", "UAT", "Escalation"]
WORKED = ["In Progress", "PR", "UAT", "Escalation"]  # an agent has touched the card
RANK = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
TAKE = ("[plane-watch] {key}: {title}. Details: {file}. Follow the project flow skill; the first step is to move the "
        "card to In Progress. If it has left In Queue or you are already on it, ignore this message.")
STOP = ("[plane-watch] {key}: {title} was {what} (it was in {column}). Stop its agent and all work on it; if it was "
        "already merged, revert it as the project flow skill says, then report.")


def clean(text):
    return "".join(ch if ch.isprintable() else " " for ch in text)[:120]


class Watch:
    def __init__(self, a, board, state):
        self.a, self.b, self.state = a, board, state
        self.cards = state.setdefault("cards", {})  # card id -> key, title, column last seen, from

    def deliver(self, text):
        if self.a.dry_run:
            print("would type:", text)
            return True
        tmux_prompt.send(self.a.pane, text)
        return True

    def ready(self):
        if self.a.dry_run:
            return True
        code, reason = tmux_prompt.pane_state(self.a.pane)
        if code and self.state.get("warned") != reason:
            print(f"Plane watcher cannot hand over work: {reason}. Cards wait on the board; it will try again.")
        self.state["warned"] = reason if code else None
        return code == 0

    def gone(self, cid, status):
        """Plane answers 404 or 403 for a deleted card; with 403 the full list tells it from a lost permission."""
        return status == 404 or status == 403 and all(x["id"] != cid for x in self.b.listing(self.b.path("work-items/")))

    def pulled(self, live):
        """Cards an agent had that are no longer in a live column. True when a stop prompt was due."""
        handed = (self.state.get("handed") or {}).get("id")
        due = []
        for cid in [c for c in self.cards if c not in live]:
            old = self.cards[cid]
            try:
                now = self.columns.get(self.b.card(cid)["state_id"], "?")
            except pb.PlaneError as e:
                if not self.gone(cid, e.status):
                    raise
                now = None
            what = {None: "deleted", "Cancel": "cancelled", "Backlog": "moved back to Backlog"}.get(now)
            if what and (old["column"] in WORKED or cid == handed):
                due.append((cid, STOP.format(key=old["key"], title=clean(old["title"]), what=what, column=old["column"])))
            else:
                del self.cards[cid]
        if due and self.ready():
            for cid, text in due:
                self.deliver(text)
                del self.cards[cid]
                if cid == handed:
                    self.state["handed"] = None
        return bool(due)

    def run(self):
        cols = self.b.columns()
        missing = [c for c in self.b.names if c not in cols]
        if missing:
            raise pb.PlaneError(f"board {self.b.ws}/{self.b.key} has no column {', '.join(missing)} (plane_board.py setup)")
        self.columns = {v: k for k, v in cols.items()}
        items = {x["id"]: x for x in self.b.cards([cols[c] for c in LIVE if c in cols])}
        stopped = self.pulled(items)

        for cid, x in items.items():
            old = self.cards.get(cid, {})
            col = self.columns[x["state_id"]]
            came = old.get("column") if col == "Todo" and old.get("column") in WORKED else old.get("from")
            if col == "Todo" and cid == (self.state.get("handed") or {}).get("id"):
                self.state["handed"] = None  # taken, worked on and sent back between two runs
                came = came or "In Queue"
            self.cards[cid] = {"key": x["identifier"], "title": x["name"], "column": col, "from": came}
            if col == "Todo":
                if self.a.dry_run:
                    print(f"would move {x['identifier']} Todo -> In Queue")
                else:
                    self.b.set_column(cid, cols["In Queue"])
                self.cards[cid]["column"] = "In Queue"
            elif col != "In Queue":
                self.cards[cid]["from"] = None

        column = {cid: c["column"] for cid, c in self.cards.items() if cid in items}
        handed = self.state.get("handed")
        if handed and column.get(handed["id"]) != "In Queue":
            handed = self.state["handed"] = None
        if stopped or any(c in ("In Progress", "PR") for c in column.values()):
            return  # one card at a time; after a stop, let the orchestrator clean up first
        queue = sorted((x for x in items.values() if column[x["id"]] == "In Queue"),
                       key=lambda x: (RANK.get(x.get("priority"), 4), x["sequence_id"]))
        if handed:
            if time.time() - handed["at"] < self.a.retry_after * 60:
                return
            queue = [items[handed["id"]]]
        if not queue or not self.ready():
            return
        self.hand_over(queue[0], again=bool(handed))

    def hand_over(self, x, again):
        text = self.b.render({"id": x["id"]}, "In Queue")
        came = self.cards[x["id"]]["from"]
        if came:
            text += f"\n## Note\nThis card came back from {came}: read the newest comment and check the old branch/PR before starting.\n"
        f = Path(os.path.expanduser(self.a.inbox or ".")) / f"plane-{x['identifier']}.md"
        if not self.a.dry_run:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
        self.deliver(TAKE.format(key=x["identifier"], title=clean(x["name"]), file=f))
        self.state["handed"] = {"id": x["id"], "at": time.time()}
        if again:
            print(f"{x['identifier']} is still In Queue after {self.a.retry_after:g} minutes; handed over again to {self.a.pane}.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--project", required=True, help="project identifier, the WID in WID-12")
    ap.add_argument("--done-on", metavar="ORG/REPO:BRANCH", help="project without a UAT column; see plane_board.py")
    ap.add_argument("--pane")
    ap.add_argument("--inbox")
    ap.add_argument("--state")
    ap.add_argument("--creds", default=pb.DEFAULT_CREDS)
    ap.add_argument("--retry-after", type=float, default=30, metavar="MIN")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if not a.dry_run and not (a.pane and a.inbox):
        ap.error("give --pane and --inbox, or --dry-run")
    try:
        board = pb.Board(a.workspace, a.project, pb.find_token(a.creds), a.done_on)
        path = Path(os.path.expanduser(
            a.state or f"~/.config/ai-workflow/state/plane-{board.ws}-{board.key}.json"))
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if a.dry_run:
            Watch(a, board, state).run()
            return 0
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(f"{path}.lock", "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return 0  # the previous run is still going
            state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            try:
                Watch(a, board, state).run()
            finally:  # also after an error half way: what was already done must be remembered
                tmp = Path(f"{path}.tmp")
                tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
                tmp.replace(path)
    except pb.PlaneError as e:
        print(f"plane watcher: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
