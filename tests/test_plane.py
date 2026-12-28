"""Pilot mode against an in-memory Plane: board setup, card moves, the watcher's hand-over."""
import json
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from helpers import HAS_TMUX, Sandbox

COLUMNS = ["Backlog", "Todo", "In Queue", "In Progress", "PR", "UAT", "Escalation", "Done", "Cancel"]
TOKEN = "test-plane-token"


class FakePlane:
    """The few v2 routes the scripts use, with the paging envelope (2 rows a page, to exercise paging)."""

    def __init__(self, project=True, columns=COLUMNS):
        self.projects = [{"id": "p0", "identifier": "OTHER", "name": "Other"}]
        self.states, self.labels, self.items, self.comments, self.writes = [], [], {}, {}, []
        self.fail_patch = self.throttle = 0
        self.gone = 404  # what a deleted card answers; the real Plane says 403
        self.closed = set()  # cards that are listed but may not be read
        self.bad_auth = False
        if project:
            self.projects.append({"id": "p1", "identifier": "WID", "name": "Widget"})
            for i, c in enumerate(columns):
                self.states.append({"id": f"s-{c}", "name": c, "sequence": (i + 1) * 1000, "group": "x"})
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, code, body, **headers):
                data = json.dumps(body).encode()
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k.replace("_", "-"), v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def serve(self):
                url = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(url.query))
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "null")
                fake.bad_auth |= self.headers.get("X-Api-Key") != TOKEN
                if fake.throttle:
                    fake.throttle -= 1
                    return self.reply(429, {"code": "rate_limited"}, Retry_After="0")
                out = fake.handle(self.command, url.path, q, body)
                if out is None:
                    return self.reply(404, {"code": "not_found"})
                if isinstance(out, int):
                    return self.reply(out, {"code": "error"})
                if isinstance(out, list):
                    at = int(q.get("offset", 0))
                    out = {"data": out[at:at + 2], "next": at + 2 if at + 2 < len(out) else None}
                self.reply(200, out)

            do_GET = do_POST = do_PATCH = serve

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def handle(self, method, path, q, body):
        prefix = "/api/v2/workspaces/acme/projects/"
        if not path.startswith(prefix):
            return None
        parts = path[len(prefix):].strip("/").split("/")
        if method != "GET":
            self.writes.append((method, "/".join(parts), body))
        if parts == [""]:
            if method == "POST":
                self.projects.append({"id": "p1", **body})
                return self.projects[-1]
            return self.projects
        if parts[0] != "p1":
            return None
        rest = parts[1:]
        if rest[0] in ("states", "labels"):
            rows = getattr(self, rest[0])
            if method == "POST":
                rows.append({"id": f"{rest[0]}-{body['name']}", **body})
                return rows[-1]
            return rows
        if len(rest) == 1:
            if method == "POST":
                n = 900 + len(self.items)
                self.items[n] = {"id": f"i{n}", "sequence_id": n, "identifier": f"WID-{n}", "label_ids": [], **body}
                return self.items[n]
            wanted = q["state_id__in"].split(",") if "state_id__in" in q else [s["id"] for s in self.states]
            return [{k: v for k, v in x.items() if k != "description_html"}
                    for x in self.items.values() if x["state_id"] in wanted]
        item = next((x for x in self.items.values() if rest[1] in (x["id"], x["identifier"])), None)
        if not item or item["id"] in self.closed:
            return self.gone
        if len(rest) == 3:
            mine = self.comments.setdefault(item["id"], [])
            if method == "POST":
                mine.append({"created_at": f"2026-12-01T00:00:0{len(mine)}Z", **body})
                return mine[-1]
            return mine
        if method == "PATCH":
            if self.fail_patch:
                self.fail_patch -= 1
                return 500
            item.update(body)
        return item

    def add(self, n, column="Todo", priority="none", **kw):
        self.items[n] = {"id": f"i{n}", "sequence_id": n, "identifier": f"WID-{n}", "name": f"Việc số {n}",
                         "priority": priority, "state_id": f"s-{column}", "label_ids": [],
                         "description_html": f"<h2>Yêu cầu</h2><ul><li><p>làm {n}</p></li></ul>", **kw}

    def put(self, n, column):
        self.items[n]["state_id"] = f"s-{column}"

    def where(self, n):
        return self.items[n]["state_id"].replace("s-", "")


class PlaneCase(Sandbox):
    def start(self, **kw):
        self.plane = FakePlane(**kw)
        self.addCleanup(self.plane.close)
        self.env = {k: v for k, v in self.env.items() if not k.startswith("PLANE_")}
        self.env.update(PLANE_API_URL=self.plane.url, PLANE_API_TOKEN=TOKEN)

    def board(self, *args, **kw):
        return self.py("request-watcher", "plane_board.py", "--workspace", "acme", "--project", "WID",
                       "--workdir", self.tmp, *args, **kw)


class TestPlaneBoard(PlaneCase):
    def test_setup_new_project(self):
        self.start(project=False)
        r = self.board("setup", "--name", "Widget", check=0)
        self.assertIn("would create column Escalation", r.stdout)
        self.assertEqual(self.plane.writes, [], "without --apply nothing is written")
        self.board("setup", "--name", "Widget", "--apply", check=0)
        by_order = [s["name"] for s in sorted(self.plane.states, key=lambda s: s["sequence"])]
        self.assertEqual(by_order, COLUMNS)
        self.assertEqual(len(self.plane.labels), 8)
        self.assertEqual(self.board("list", "Backlog", check=0).stdout.count("Sample card"), 1)
        self.assertEqual(self.board("list", check=0).stdout, "", "the sample is not in a column agents take cards from")
        before = len(self.plane.writes)
        self.board("setup", "--apply", check=0)
        self.assertEqual(len(self.plane.writes), before, "a second run creates nothing")
        self.assertFalse(self.plane.bad_auth)

    def test_setup_fills_gaps_in_an_existing_board(self):
        self.start(columns=["Backlog", "Todo", "In Progress", "Done", "Cancelled"])
        self.plane.add(1)
        self.assertEqual(self.board("check").returncode, 1)
        self.assertIn("would create the sample card in Backlog", self.board("setup", check=0).stdout)
        self.board("setup", "--apply", check=0)
        by_order = [s["name"] for s in sorted(self.plane.states, key=lambda s: s["sequence"])]
        self.assertEqual(by_order, COLUMNS[:-1] + ["Cancelled"], "Plane's own Cancelled is used as Cancel")
        self.assertTrue(all(m == "POST" for m, _, _ in self.plane.writes), "existing columns are left alone")

    def test_moves_follow_the_workflow(self):
        self.start()
        self.plane.add(1, "In Queue")
        self.board("move", "WID-1", "in progress", check=0)
        for column in ("Todo", "Backlog", "Cancel", "Done", "UAT"):
            self.assertEqual(self.board("move", "WID-1", column).returncode, 3, column)
        self.assertEqual(self.plane.where(1), "In Progress")

        self.assertEqual(self.board("move", "WID-1", "Escalation").returncode, 3, "needs the question")
        self.board("move", "WID-1", "Escalation", "--comment", "Giá <b> tính sao?", check=0)
        self.assertEqual(self.plane.where(1), "Escalation")
        self.assertIn("[agent] Giá &lt;b&gt; tính sao?", self.plane.comments["i1"][0]["comment_html"])
        self.assertIn("[agent] Giá <b> tính sao?", self.board("show", "WID-1", check=0).stdout)

        self.plane.put(1, "Cancel")
        self.assertEqual(self.board("move", "WID-1", "In Progress").returncode, 3, "a cancelled card stays cancelled")

    def test_done_needs_an_approval_that_names_the_card(self):
        self.start()
        self.plane.add(1, "UAT")
        rec = self.tmp / "approvals" / "r1.json"
        rec.parent.mkdir()
        move = ("move", "WID-1", "Done", "--approval", "r1")
        for status, what in (("pending", "WID-1"), ("rejected", "WID-1"), ("approved", "WID-12, XWID-1")):
            rec.write_text(json.dumps({"status": status, "what": what}))
            self.assertEqual(self.board(*move).returncode, 3, (status, what))
        self.assertEqual(self.board("move", "WID-1", "Done").returncode, 3)
        rec.write_text(json.dumps({"status": "approved", "what": "Release WID-1, WID-2"}))
        self.board(*move, check=0)
        self.assertEqual(self.plane.where(1), "Done")

    def test_board_without_uat(self):
        self.start(columns=["Backlog", "Todo", "In Progress", "Done", "Cancelled"])
        no_uat = ("--done-on", "acme/widget:dev")
        self.board(*no_uat, "setup", "--apply", check=0)
        self.assertNotIn("UAT", [s["name"] for s in self.plane.states])
        pr_state = next(s["id"] for s in self.plane.states if s["name"] == "PR")
        self.plane.add(1, "PR")
        self.plane.items[1]["state_id"] = pr_state
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        path = {"PATH": f"{bin_dir}:{self.env['PATH']}"}
        url = "https://github.com/acme/widget/pull/7"

        def done(pr=url, **answer):
            data = {"state": "MERGED", "baseRefName": "dev", "headRefName": "feature/wid-1-x", "title": "t", **answer}
            gh.write_text(f"#!/bin/sh\ncat <<'X'\n{json.dumps(data)}\nX\n")
            gh.chmod(0o755)
            return self.board(*no_uat, "move", "WID-1", "Done", "--pr", pr, env=path).returncode

        self.assertEqual(self.board(*no_uat, "move", "WID-1", "Done", env=path).returncode, 3)
        self.assertEqual(self.board(*no_uat, "move", "WID-1", "UAT", env=path).returncode, 1)
        self.assertEqual(done(pr="https://github.com/other/widget/pull/7"), 3)
        for wrong in ({"state": "OPEN"}, {"baseRefName": "stg"}, {"headRefName": "feature/wid-12-x"}):
            self.assertEqual(done(**wrong), 3, wrong)
        self.assertEqual(done(), 0)
        self.assertEqual(self.plane.where(1), "Done")

    def test_errors_and_token(self):
        self.start()
        self.plane.throttle = 1
        self.board("list", check=0)
        r = self.board("show", "WID-9")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn(TOKEN, r.stdout + r.stderr)
        creds = self.tmp / "creds"
        creds.write_text(f"PLANE_API_TOKEN={TOKEN}\n")
        self.board("--creds", creds, "list", env={"PLANE_API_TOKEN": ""}, check=0)
        self.assertFalse(self.plane.bad_auth)


class TestPlaneWatchDry(PlaneCase):
    def test_dry_run_changes_nothing(self):
        self.start()
        self.plane.add(1)
        r = self.py("request-watcher", "plane_watch.py", "--workspace", "acme", "--project", "WID", "--dry-run", check=0)
        self.assertIn("would move WID-1 Todo -> In Queue", r.stdout)
        self.assertIn("would type: [plane-watch] WID-1", r.stdout)
        self.assertEqual(self.plane.writes, [])
        self.assertFalse((self.home / ".config").exists())

    def test_incomplete_board(self):
        self.start(columns=["Backlog", "Todo", "Done"])
        r = self.py("request-watcher", "plane_watch.py", "--workspace", "acme", "--project", "WID", "--dry-run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("In Queue", r.stderr)


@unittest.skipUnless(HAS_TMUX, "tmux not installed")
class TestPlaneWatch(PlaneCase):
    def setUp(self):
        super().setUp()
        self.start()
        self.inbox = self.tmp / "inbox"
        self.state = self.tmp / "state.json"

    def watch(self, *extra, check=0):
        return self.py("request-watcher", "plane_watch.py", "--workspace", "acme", "--project", "WID", "--pane", "proj:0.0",
                       "--inbox", self.inbox, "--state", self.state, *extra, check=check)

    def pane(self):
        self.new_session("proj", "cat")
        self.wait_for(lambda: self.pane_command("proj") == "cat", what="cat running")

    def typed(self, text):
        # cat echoes what was typed, so every prompt shows twice; wrapped lines are joined by -J
        return self.screen("proj").count(text) // 2

    def test_one_card_at_a_time_by_priority(self):
        self.pane()
        self.plane.add(1)
        self.plane.add(2, priority="urgent")
        self.plane.add(3, "Backlog", priority="urgent")
        self.assertEqual(self.watch().stdout, "")
        self.assertEqual([self.plane.where(n) for n in (1, 2, 3)], ["In Queue", "In Queue", "Backlog"])
        self.assertIn("- làm 2", (self.inbox / "plane-WID-2.md").read_text())
        self.assertEqual(self.typed("[plane-watch] WID-2"), 1)

        self.watch()                                   # not taken yet: wait, do not repeat
        for column in ("In Progress", "PR"):
            self.plane.put(2, column)
            self.watch()
        self.assertEqual((self.typed("[plane-watch] WID-2"), self.typed("[plane-watch] WID-1")), (1, 0))
        self.plane.put(2, "UAT")
        self.watch()
        self.assertEqual(self.typed("[plane-watch] WID-1"), 1)

    def test_not_taken_is_handed_over_again(self):
        self.pane()
        self.plane.add(1)
        self.watch()
        self.assertIn("handed over again", self.watch("--retry-after", "0").stdout)
        self.assertEqual(self.typed("[plane-watch] WID-1"), 2)

    def test_pane_not_ready_warns_once_and_keeps_the_card(self):
        self.plane.add(1)
        self.assertIn("cannot hand over", self.watch().stdout)
        self.assertEqual(self.watch().stdout, "")
        self.assertFalse(self.inbox.exists())
        self.pane()
        self.watch()
        self.assertEqual(self.typed("[plane-watch] WID-1"), 1)

    def test_answered_escalation_comes_back_with_its_comments(self):
        self.pane()
        self.plane.add(1, "Escalation")
        self.watch()
        self.plane.comments["i1"] = [{"created_at": "2026-12-01T00:00:00Z", "comment_html": "<p>Lấy giá mới</p>"}]
        self.plane.put(1, "Todo")
        self.plane.fail_patch = 1                      # an error half way must not lose where it came from
        self.watch(check=1)
        self.watch()
        text = (self.inbox / "plane-WID-1.md").read_text()
        self.assertIn("Lấy giá mới", text)
        self.assertIn("came back from Escalation", text)

    def test_sent_back_between_two_runs(self):
        self.pane()
        self.plane.add(1)
        self.watch()
        self.plane.put(1, "Todo")                      # the watcher never saw it leave In Queue
        self.watch()
        self.assertEqual(self.typed("[plane-watch] WID-1"), 2)

    def test_cancelled_or_deleted_card_stops_the_agent(self):
        self.plane.add(1, "In Progress")
        self.plane.add(2, "UAT")
        self.plane.add(3, "In Queue")
        self.plane.add(4, "UAT")
        self.watch()
        self.plane.put(1, "Cancel")
        del self.plane.items[2]
        self.plane.put(4, "Done")
        self.assertIn("cannot hand over", self.watch().stdout)
        self.pane()
        self.watch()
        self.assertEqual(self.typed("[plane-watch] WID-1"), 1, "kept until the pane was ready")
        self.assertEqual(self.typed("[plane-watch] WID-2"), 1)
        self.assertEqual(self.typed("[plane-watch] WID-4"), 0, "released is not cancelled")
        self.assertEqual(self.typed("[plane-watch] WID-3"), 0, "clean up before the next card")
        self.watch()
        self.assertEqual(self.typed("[plane-watch] WID-3"), 1)

    def test_deleted_card_that_answers_403_does_not_block_the_next(self):
        self.pane()
        self.plane.gone = 403
        self.plane.add(1, "Escalation")
        self.watch()
        self.plane.put(1, "Backlog")
        self.plane.closed = {"i1"}
        self.assertIn("HTTP 403", self.watch(check=1).stderr, "still listed: the token lost access, the card is not deleted")
        self.assertEqual(self.typed("[plane-watch] WID-1"), 0)
        del self.plane.items[1]
        self.plane.add(2)
        self.watch()
        self.assertEqual(self.typed("[plane-watch] WID-1"), 1, "told to stop")
        self.watch()
        self.assertEqual(self.typed("[plane-watch] WID-2"), 1)


if __name__ == "__main__":
    unittest.main()
