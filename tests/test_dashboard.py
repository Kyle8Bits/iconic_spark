"""scripts/dashboard.py: sessions, agents, picking up cards, adding a repo; own tmux server, fake Plane and gh."""
import http.client
import json
import pty
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from helpers import HAS_TMUX, PY, REPO, FakeAPI
from test_plane import TOKEN, PlaneCase

GH = """#!/bin/sh
case "$1 $2" in
  "repo view") echo WRITE ;;
  "repo clone") mkdir -p "$4" && cd "$4" && git init -q && git remote add origin "https://github.com/$3.git" ;;
  "pr view") cat "$HOME/pr.json" ;;
  "pr merge") echo "$@" >> "$HOME/merged"; sed -i.bak s/OPEN/MERGED/ "$HOME/pr.json" ;;
  "api "*) case "$2" in */branches/missing) exit 1 ;; esac ;;
esac
"""
FORM = {"repo": "https://github.com/acme/gadget", "name": "Gadget", "workspace": "acme", "key": "wid", "branch": "dev",
        "production": "", "merge": "person", "auth": "litellm"}


@unittest.skipUnless(HAS_TMUX, "tmux not installed")
class TestDashboard(PlaneCase):
    def setUp(self):
        super().setUp()
        self.start()
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for name, text in (("gh", GH), ("codex", "#!/bin/sh\necho codex-open\nsleep 300\n"), ("claude", "#!/bin/sh\n[ \"$1\" = auth ] && exit 0\necho claude-args:$@\nexec sleep 300\n")):
            (bin_dir / name).write_text(text)
            (bin_dir / name).chmod(0o755)
        # the login shell in tmux rebuilds PATH on macOS: without this it would find the real claude
        (self.home / ".profile").write_text(f'PATH="{bin_dir}:$PATH"\n')
        self.profiles = self.tmp / "profiles"
        self.profiles.mkdir()
        self.conf = self.home / ".config/ai-workflow"
        (self.conf / "projects").mkdir(parents=True)
        (self.conf / "credentials").write_text(f"PLANE_API_TOKEN={TOKEN}\n" + "".join(
            f"AIWF_{k}=x\n" for k in ("LITELLM_URL", "LITELLM_KEY", "OPUS_MODEL", "SONNET_MODEL")))
        self.env.update(PATH=f"{bin_dir}:{self.env['PATH']}", AIWF_PROFILES=str(self.profiles),
                        AIWF_DASHBOARD_ENV=str(self.tmp / ".env"), AIWF_STATUS_PORT=str(self.free_port()), AIWF_CARDS_EVERY="2", AIWF_TELEGRAM_API=self.telegram().url)
        self.port = self.free_port()
        out = open(self.tmp / "dashboard.log", "w")
        self.addCleanup(out.close)
        proc = subprocess.Popen([PY, str(REPO / "scripts/dashboard.py"), "--port", str(self.port)], env=self.env,
                                stdout=out, stderr=out)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.terminate)
        self.link = self.conf / "state" / f"dashboard-{self.port}.link"
        try:
            self.wait_for(lambda: self.link.is_file() and self.link.read_text().endswith("\n"), what="the link")
        except AssertionError as e:
            self.fail(f"{e}\n{(self.tmp / 'dashboard.log').read_text()}")
        self.cookie = self.open_link()
        self.wait_for(lambda: self.get("state")[0] == 200, what="the page to open")

    @staticmethod
    def free_port():
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def telegram(self):
        self.taps, self.api = [], FakeAPI()
        self.addCleanup(self.api.close)
        self.api.routes.update(
            sendMessage=lambda p: {"ok": True, "result": {"message_id": 7, "chat": {"id": 42}}},
            getUpdates=lambda p: {"ok": True, "result": [t for t in self.taps if t["update_id"] >= int(p["offset"])]} if self.taps or time.sleep(0.3) else {"ok": True, "result": []},
            editMessageText=lambda p: {"ok": True, "result": {}}, answerCallbackQuery=lambda p: {"ok": True, "result": True})
        return self.api

    def open_link(self):
        """The cookie a browser gets from the link."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("GET", "/?key=" + self.link.read_text().strip().partition("?key=")[2])
        return (conn.getresponse().headers.get("Set-Cookie") or "").partition(";")[0]

    def request(self, req):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
        except urllib.error.URLError:
            return 0, {}

    def get(self, path, **headers):
        return self.request(urllib.request.Request(f"http://127.0.0.1:{self.port}/api/{path}", headers={"Cookie": self.cookie, **headers}))

    def post(self, action, body, headers=None):
        return self.request(urllib.request.Request(f"http://127.0.0.1:{self.port}/api/{action}", method="POST",
                            data=json.dumps(body).encode(), headers={"Cookie": self.cookie, **({"X-AIWF": "1"} if headers is None else headers)}))

    def shell_ready(self, name):
        """A new shell first runs its start-up files; until then another program is in the pane."""
        self.wait_for(lambda: {s["name"]: s["state"] for s in self.get("state")[1]["sessions"]}.get(name) == "shell", what=f"the shell of {name}")

    def project(self):
        return self.get("state")[1]["projects"][0]

    def add_repo(self):
        self.assertEqual(self.post("onboard", FORM)[0], 200)
        self.wait_for(lambda: self.get("state")[1]["job"]["state"] != "working", 60, "the repo to be added")
        return self.get("state")[1]["job"]

    def test_sessions_and_agents(self):
        wd = self.tmp / "wd"
        wd.mkdir()
        (self.conf / "sessions.conf").write_text(f"wid|{wd}|claude {{resume}}\n")
        self.new_session("private")
        self.shell_ready("private")
        state = self.get("state")[1]
        self.assertEqual({s["name"]: (s["state"], s["project"]) for s in state["sessions"]}, {"private": ("shell", False), "wid": ("off", True)})
        self.assertEqual(self.post("auto", {"slug": "wid", "on": True})[0], 409, "nobody there to take a card")

        self.assertEqual(self.post("resume", {"slug": "wid"})[0], 200)
        self.wait_for(lambda: self.project()["session"] == "running", what="claude to run")
        self.wait_for(lambda: "claude-args:--continue" in self.get("screen/wid")[1]["text"], what="the resumed claude")
        self.assertEqual(self.post("start", {"slug": "wid"})[0], 409, "one session at a time")

        agent = subprocess.Popen(["/bin/sh", "-c", "sleep 300; : claude"], env=self.env, start_new_session=True)
        self.addCleanup(agent.wait)
        self.addCleanup(lambda: subprocess.run(["pkill", "-g", str(agent.pid)]))  # and its sleep
        (wd / "WID-1-a.pid").write_text(str(agent.pid))
        (wd / "old.pid").write_text(str(os.getpid()))  # a reused pid that is not an agent
        alive = {a["id"]: a["alive"] for a in self.project()["agents"]}
        self.assertEqual(alive, {"WID-1-a": True, "old": False})
        self.assertEqual(self.post("stop-agent", {"slug": "wid", "id": "old"})[0], 409)

        self.assertEqual(self.post("stop", {"slug": "wid"})[0], 200)
        self.assertEqual(self.project()["session"], "off")
        self.assertIsNone(agent.poll(), "stopping the session leaves the agent alone")
        self.assertEqual(self.post("stop-agent", {"slug": "wid", "id": "WID-1-a"})[0], 200)
        agent.wait(timeout=10)
        self.assertEqual(self.post("stop", {"slug": "private"})[0], 409, "not a project")
        self.assertEqual(self.tmux("has-session", "-t", "=private").returncode, 0)

    def test_other_websites_are_refused(self):
        self.assertEqual(self.get("state", Host="evil.example")[0], 403)
        self.assertEqual(self.post("stop", {"slug": "wid"}, headers={})[0], 403)
        self.assertEqual(self.post("stop", {"slug": "wid"}, headers={"X-AIWF": "1", "Origin": "http://evil.example"})[0], 403)

    def test_the_link_is_needed(self):
        self.assertEqual(self.link.stat().st_mode & 0o777, 0o600)
        for cookie in ("", f"aiwf{self.port}=wrong"):
            self.assertEqual(self.get("state", Cookie=cookie)[0], 401)
            self.assertEqual(self.post("forget", {}, headers={"X-AIWF": "1", "Cookie": cookie})[0], 401)
        shown = self.run_cmd(PY, REPO / "scripts/dashboard.py", "--port", self.port, "--link", check=0).stdout
        page = urllib.request.build_opener(urllib.request.HTTPCookieProcessor()).open(shown.strip(), timeout=10)
        self.assertIn(b"Working Source", page.read())
        self.assertNotIn("key=", page.url)
        for name, start in (("logo.svg", b"<svg"), ("logo.png", b"\x89PNG")):  # the tab icon shows on the locked page too
            self.assertTrue(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/{name}", timeout=10).read().startswith(start))

    def test_sign_in_with_a_password(self):
        env, script = self.tmp / ".env", REPO / "scripts/dashboard.sh"
        env.write_text("OTHER=1\nAIWF_DASHBOARD_PASSWORD=short\n")
        page = lambda: urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=10)
        login = lambda word, **h: self.post("login", {"password": word}, headers={"X-AIWF": "1", "Cookie": "", **h})[0]
        with self.assertRaises(urllib.error.HTTPError) as e:
            page()
        self.assertIn(b"needs its link", e.exception.read())
        self.assertEqual(login("short"), 401, "too short to count as a password")
        self.assertEqual(login(""), 401)

        for bad in ("1234567", "'quoted-word'"):
            self.assertNotEqual(self.run_cmd("bash", script, "password", input=bad + "\n").returncode, 0)
        done = self.run_cmd("bash", script, "password", input="mật khẩu #1\n", check=0)
        self.assertNotIn("mật khẩu", done.stdout + done.stderr)
        self.assertEqual(env.read_text(), "OTHER=1\nAIWF_DASHBOARD_PASSWORD=mật khẩu #1\n")
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.get("state")[0], 401, "a new password signs everyone out")
        with self.assertRaises(urllib.error.HTTPError) as e:
            page()
        self.assertIn(b'type="password"', e.exception.read())
        shown = self.run_cmd(PY, REPO / "scripts/dashboard.py", "--port", self.port, "--link", check=0).stdout
        self.assertEqual(shown, f"http://127.0.0.1:{self.port}\n", "the address stays the same and holds no key")

        self.assertEqual(login("mật khẩu #1", Origin="http://evil.example"), 403)
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/login", method="POST", headers={"X-AIWF": "1"},
                                     data=json.dumps({"password": "mật khẩu #1"}).encode())
        with urllib.request.urlopen(req, timeout=10) as r:
            given = r.headers["Set-Cookie"]
        self.assertIn("HttpOnly; SameSite=Strict", given)
        self.assertEqual(self.get("state", Cookie=given.partition(";")[0])[0], 200)
        env.chmod(0o644)
        self.assertEqual([login("wrong-word") for _ in range(5)], [401] * 5)
        self.assertEqual(env.stat().st_mode & 0o777, 0o600, "made private again")
        self.assertEqual(login("mật khẩu #1"), 429, "no more guesses for a while")
        self.assertEqual(self.get("state", Cookie=given.partition(";")[0])[0], 200, "who is in stays in")

    def test_start_script(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        run = lambda *args, **kw: self.run_cmd("bash", REPO / "scripts/dashboard.sh", *args, env={"AIWF_DASHBOARD_PORT": port}, **kw).stdout
        first = run(check=0)
        self.assertTrue(first.startswith(f"http://127.0.0.1:{port}/?key="), first)
        self.assertEqual(run(check=0), first, "already running: same link, no second page")
        self.assertEqual((run("stop", check=0), run("stop", check=0)), ("closed\n", "not running\n"))
        run("nonsense", check=64)

    def test_any_session(self):
        folder = self.tmp / "side"
        folder.mkdir()
        self.new_session("side", cwd=folder)
        self.new_session("side-2")  # a name that starts the same must not be hit instead
        find = lambda: {s["name"]: s for s in self.get("state")[1]["sessions"]}["side"]
        self.shell_ready("side")
        self.assertEqual(self.post("type", {"name": "side", "text": "echo typed-$((40+2))", "key": "Enter"})[0], 200)
        self.wait_for(lambda: "typed-42" in self.get("screen/side")[1]["text"], what="the typed command")
        self.assertEqual(self.post("type", {"name": "side", "text": "echo http://127.0.0.1:1/?key=Secret-1_x", "key": "Enter"})[0], 200)
        self.wait_for(lambda: "key=(hidden)" in find()["preview"], what="the preview")
        self.assertNotIn("Secret-1", json.dumps(self.get("state")[1]) + self.get("screen/side")[1]["text"])
        self.assertEqual(find()["agent"], "")
        self.assertEqual(self.post("type", {"name": "side", "text": str(self.tmp / "bin/codex"), "key": "Enter"})[0], 200)
        self.wait_for(lambda: find()["agent"] == "codex", what="the agent to be seen")
        self.assertEqual(self.post("type", {"name": "side", "key": "C-c"})[0], 200)
        self.wait_for(lambda: find()["agent"] == "", what="the agent to be gone")
        self.assertEqual(self.post("type", {"name": "side", "key": "kill-server"})[0], 409)
        self.assertEqual(self.post("type", {"name": "side", "text": "a\nb"})[0], 409)

        self.assertEqual(self.post("fit", {"name": "side", "cols": 101, "rows": 33})[0], 200)
        size = self.tmux("display-message", "-p", "-t", "=side:", "#{window_width}x#{window_height}").stdout.strip()
        self.assertEqual(size, "101x33")
        self.assertEqual(self.tmux("show-options", "-w", "-t", "=side:", "window-size").stdout.strip(), "", "a terminal can still resize it")

        self.assertEqual(self.post("close", {"name": "side"})[0], 200)
        self.assertEqual((find()["state"], find()["dir"]), ("off", str(folder)))
        self.assertEqual(self.post("type", {"name": "side", "key": "Enter"})[0], 409)
        self.assertEqual(self.tmux("has-session", "-t", "=side-2").returncode, 0)
        self.assertEqual(self.post("open", {"name": "side"})[0], 200)
        self.wait_for(lambda: find()["state"] == "shell", what="the shell to start")
        self.assertEqual(find()["dir"], str(folder))
        self.assertEqual(self.post("open", {"name": "never-seen"})[0], 409)

    def test_no_name_lookup(self):
        sys.path.insert(0, str(REPO / "scripts"))
        import dashboard
        with mock.patch("socket.getfqdn", side_effect=AssertionError("a slow DNS would hold up the start")):
            dashboard.Server(("127.0.0.1", 0), None).server_close()

    def test_stop_and_delete(self):
        find = lambda name: next((t for t in self.get("terminals")[1] if t["name"] == name), None)
        child, fd = pty.fork()  # a terminal outside tmux
        if not child:
            os.execve("/bin/sh", ["-sh"], {"PS1": "$ ", "PATH": "/usr/bin:/bin"})

        def drain():  # macOS keeps a program that ends until its output is read
            try:
                while os.read(fd, 1024):
                    pass
            except OSError:
                pass
        threading.Thread(target=drain, daemon=True).start()
        tty = subprocess.run(["ps", "-o", "tty=", "-p", str(child)], capture_output=True, text=True).stdout.strip()
        self.new_session("work")
        self.new_session("work-2")
        self.wait_for(lambda: find(tty), what="the terminal")
        os.write(fd, b"sleep 301\n")
        self.tmux("send-keys", "-t", "=work:", "sleep 302", "Enter")
        for name, kind in ((tty, "terminal"), ("work", "tmux")):
            self.wait_for(lambda: find(name)["runs"] == ["sleep"], what=f"the program in {name}")
            t = find(name)
            self.assertEqual((t["kind"], t["mem"] > 0, t["age"] < 60), (kind, True, True))
            self.assertEqual(self.post("end", {"id": t["id"]})[0], 200)
            self.wait_for(lambda: not find(name), what=f"{name} to close")
            self.assertEqual(self.post("end", {"id": t["id"]})[0], 409)
        os.waitpid(child, 0)
        self.assertIsNotNone(find("work-2"))
        states = lambda: {s["name"]: s["state"] for s in self.get("state")[1]["sessions"]}
        self.assertEqual((states()["work"], states()["work-2"]), ("off", "shell"))
        self.assertNotIn(tty, states())
        self.assertEqual(self.post("forget", {"name": "work"})[0], 200)
        self.assertNotIn("work", states())

    def test_agent_of(self):
        sys.path.insert(0, str(REPO / "scripts"))
        from dashboard import agent_of
        for args, name in (("/opt/homebrew/bin/claude --resume", "claude"), ("node /usr/local/bin/codex", "codex"), ("codex", "codex"),
                           ("/x/bin/python3.12 /x/bin/aider --model a", "aider"), ("node /x/gemini.js", "gemini"),
                           ("vim claude", ""), ("-zsh", ""), ("python3 scripts/dashboard.py", ""), ("tail -f codex", "")):
            self.assertEqual(agent_of(args), name, args)

    def test_activity(self):
        sys.path.insert(0, str(REPO / "scripts"))
        from dashboard import activity
        prompt = "────\n❯ \n────\n  ⏵⏵ auto mode on (shift+tab to cycle)"
        self.assertEqual(activity("Steps:\n  1. one\n  2. two\n" + prompt), "idle")
        self.assertEqual(activity(prompt + " · esc to interrupt"), "working")
        self.assertEqual(activity("✻ Waiting for 1 background agent to finish\n" + prompt), "working")
        self.assertEqual(activity("Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel"), "asking")
        self.assertEqual(activity("Do you want to proceed?\n   1. Yes\n ❯ 2. No\n\n Esc to cancel"), "asking")

    def test_machine(self):
        code, m = self.get("machine")
        self.assertEqual(code, 200)
        self.assertTrue(0 <= m["cpu"] <= 100 and 0 < m["mem_used"] < m["mem_total"] and m["uptime"] > 0, m)
        self.assertTrue(m["tasks"] and all(t["name"] and t["mem"] >= 0 for t in m["tasks"]))

    def test_model_keys(self):
        self.assertEqual(self.add_repo()["state"], "done")
        creds = self.conf / "projects" / "gadget.creds"
        give = {"slug": "gadget", "auth": "litellm", "url": "https://gate.example", "key": "sk-secret-1", "opus": "o", "sonnet": "s"}
        self.assertEqual(self.post("model", {**give, "key": "a b"})[0], 409)
        self.assertEqual(self.post("model", {**give, "url": "gate"})[0], 409)
        self.assertEqual(self.post("model", give)[0], 200)
        self.assertEqual(self.post("model", {**give, "key": ""})[0], 200, "empty keeps the saved key")
        self.assertIn("AIWF_LITELLM_KEY=sk-secret-1\n", creds.read_text())
        self.assertEqual(creds.stat().st_mode & 0o777, 0o600)
        state = self.get("state")[1]
        self.assertEqual((state["projects"][0]["model"]["auth"], state["projects"][0]["model"]["key"]["set"]), ("litellm", True))
        self.assertNotIn("sk-secret-1", json.dumps(state))
        self.assertEqual(self.post("model", {"slug": "gadget", "auth": "subscription"})[0], 200)
        self.assertEqual(self.project()["model"]["auth"], "subscription")
        self.assertIn("AIWF_LITELLM_KEY=sk-secret-1\n", creds.read_text(), "kept for switching back")

    def test_merge_from_the_phone(self):
        (self.conf / "credentials").write_text((self.conf / "credentials").read_text() + "TELEGRAM_BOT_TOKEN=1:bot\nTELEGRAM_CHAT_ID=42\n")
        self.assertEqual(self.add_repo()["state"], "done")
        wd = self.home / "work/gadget-wt"
        self.assertIn("./ask-merge", (wd / ".claude/skills/gadget-flow/SKILL.md").read_text(), "a new repo has it from the start")
        url = "https://github.com/acme/gadget/pull/9"
        (self.home / "pr.json").write_text(json.dumps({
            "number": 9, "state": "OPEN", "isDraft": False, "baseRefName": "dev", "headRefName": "feature/wid-4", "headRefOid": "abc123def",
            "title": "WID-4 Keep the code", "url": url, "mergeable": "MERGEABLE", "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}]}))
        self.assertEqual(self.post("start", {"slug": "gadget"})[0], 200)
        self.wait_for(lambda: self.project()["session"] == "running", what="claude to run")
        self.run_cmd(wd / "ask-merge", "WID-4", url, check=0)
        sent = [p for m, p, _ in self.api.calls if m == "sendMessage"][0]
        self.assertIn("WID-4 Keep the code", sent["text"])
        token = json.loads((wd / "merges/WID-4.json").read_text())["token"]
        self.taps.append({"update_id": 5, "callback_query": {"id": "q", "from": {"id": 42}, "data": token + ":y",
                                                             "message": {"message_id": 7, "chat": {"id": 42}}}})
        self.wait_for(lambda: "[merge] WID-4 MERGED" in self.get("screen/gadget")[1]["text"], 25, "the answer in the session")
        self.assertEqual((self.home / "merged").read_text(), f"pr merge {url} --squash --match-head-commit abc123def\n")

    def test_add_a_repo_then_hand_over_a_card(self):
        self.assertIn("branch", self.post("preview", {**FORM, "branch": "missing"})[1]["error"])
        self.assertEqual(self.post("preview", {**FORM, "repo": "--help"})[0], 409)
        code, plan = self.post("preview", FORM)
        self.assertEqual(code, 200, plan)
        self.assertFalse((self.home / "work").exists(), "a preview writes nothing")
        self.assertEqual(self.plane.writes, [])

        board = self.plane.handle
        self.plane.handle = lambda *a: 500  # Plane breaks half way
        self.assertEqual(self.add_repo()["state"], "failed")
        self.plane.handle = board
        job = self.add_repo()
        self.assertEqual(job["state"], "done", job)
        pr = json.loads((self.profiles / "gadget.json").read_text())
        self.assertEqual((pr["branches"], pr["merge"]), ({"integration": "dev", "production": "dev"}, "person"))
        p = self.project()
        self.assertEqual((p["slug"], p["mode"], p["session"], p["unfinished"]), ("gadget", "pilot", "off", True))
        self.assertEqual(self.post("onboard", FORM)[0], 409, "already here")

        self.plane.add(1)
        self.assertEqual(self.post("start", {"slug": "gadget"})[0], 200)
        self.wait_for(lambda: self.project()["session"] == "running", what="claude to run")
        self.assertEqual(self.plane.where(1), "Todo", "nothing is picked up until asked")
        self.assertEqual(self.post("auto", {"slug": "gadget", "on": True})[0], 200)
        self.wait_for(lambda: self.plane.where(1) == "In Queue", 30, "the card to be queued")
        self.wait_for(lambda: "WID-1" in self.get("screen/gadget")[1]["text"], 30, "the prompt")
        self.wait_for(lambda: [c["column"] for c in (self.project()["board"] or {}).get("cards", [])] == ["In Queue"], 30, "the board")
        self.assertNotIn(TOKEN, json.dumps(self.get("state")[1]))

        # a live link: read-only, on its own port, without a sign-in
        self.assertEqual(self.post("share", {"slug": "gadget", "card": "WID-99"})[0], 409)
        code, link = self.post("share", {"slug": "gadget", "card": "WID-1"})
        self.assertEqual((code, link["public"]), (200, False), link)
        read = lambda: urllib.request.urlopen(link["url"] + "/live", timeout=10).read().decode()
        self.wait_for(lambda: "In Queue" in read(), 40, "the board on the page")
        self.assertIn("plane-watch", read(), "the live screen")
        self.assertNotIn(str(self.home), read())
        self.assertIn("script-src 'sha256-", urllib.request.urlopen(link["url"], timeout=10).headers["Content-Security-Policy"])
        port = self.env["AIWF_STATUS_PORT"]
        for path in ("/", "/api/state", "/s/" + "x" * 32):
            self.assertEqual(self.request_code(f"http://127.0.0.1:{port}{path}"), 404)
        self.assertEqual(self.request_code(f"http://127.0.0.1:{port}/api/stop", b"{}"), 501, "nothing can be sent to it")
        self.assertEqual(self.plane.comments.get("i1", []), [], "no link on the card before there is a public address")

        # with a public address the card gets its link, once
        (self.tmp / ".env").write_text("AIWF_STATUS_URL=https://status.example/\n")
        self.plane.add(2, "Escalation")
        self.plane.comments["i2"] = [{"created_at": "2026-12-01", "comment_html": "<p>[agent] Which colour?</p>"}]
        url = "https://status.example/s/" + link["url"].rpartition("/")[2]
        self.wait_for(lambda: self.plane.comments.get("i1") and len(self.plane.comments["i2"]) > 1, 40, "the links on the cards")
        self.assertIn(f'<a href="{url}">', self.plane.comments["i1"][0]["comment_html"])
        time.sleep(5)  # two more rounds
        self.assertEqual((len(self.plane.comments["i1"]), len(self.plane.comments["i2"])), (1, 2))
        self.assertEqual(self.post("unshare", {"slug": "gadget", "card": "WID-1"})[0], 200)
        self.assertEqual(self.request_code(link["url"]), 404)

    def request_code(self, url, data=None):
        try:
            return urllib.request.urlopen(url, data, timeout=10).status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code


if __name__ == "__main__":
    unittest.main()
