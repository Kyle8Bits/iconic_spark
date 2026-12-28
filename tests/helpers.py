"""Shared test helpers: paths, a fake HOME, an isolated tmux server and a fake HTTP API.

Nothing here touches the real HOME, the real tmux server or a real Slack / Outline / Telegram.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILLS = REPO / ".claude" / "skills"
PY = os.environ.get("PYTHON", "python3")
HAS_TMUX = shutil.which("tmux") is not None


def script(skill, name):
    return SKILLS / skill / "scripts" / name


class Sandbox(unittest.TestCase):
    """Each test gets a temp dir with a fake HOME and its own tmux socket dir."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aiwf-test-")).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("AIWF_", "SLACK_", "OUTLINE_", "TELEGRAM_", "TMUX"))}
        self.env.update(HOME=str(self.home), TMUX_TMPDIR=str(self.tmp), SHELL="/bin/sh",
                        AIWF_NO_HERMES="1", PYTHONDONTWRITEBYTECODE="1")
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        if HAS_TMUX:
            subprocess.run(["tmux", "kill-server"], env=self.env, capture_output=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cmd(self, *args, env=None, check=None, timeout=60, input=None):
        r = subprocess.run([str(a) for a in args], env={**self.env, **(env or {})}, capture_output=True,
                           text=True, timeout=timeout, input=input)
        if check is not None:
            self.assertEqual(r.returncode, check, f"{args}\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}")
        return r

    def py(self, skill, name, *args, **kw):
        return self.run_cmd(PY, script(skill, name), *args, **kw)

    def sh(self, skill, name, *args, **kw):
        return self.run_cmd("bash", script(skill, name), *args, **kw)

    # --- tmux (isolated server: TMUX_TMPDIR points into the temp dir) ---
    def tmux(self, *args):
        return self.run_cmd("tmux", *args)

    def new_session(self, name, command=None, cwd=None):
        self.tmux("new-session", "-d", "-s", name, "-c", str(cwd or self.tmp), "-x", "200", "-y", "50")
        if command:
            self.type_into(name, command)

    def type_into(self, name, text):
        time.sleep(0.5)
        self.tmux("send-keys", "-t", f"{name}:0.0", "-l", text)
        self.tmux("send-keys", "-t", f"{name}:0.0", "Enter")

    def screen(self, name):
        return self.tmux("capture-pane", "-p", "-J", "-t", f"{name}:0.0", "-S", "-50").stdout

    def wait_for(self, predicate, timeout=10.0, what="condition"):
        end = time.time() + timeout
        while time.time() < end:
            if predicate():
                return
            time.sleep(0.25)
        self.fail(f"timed out waiting for {what}")

    def pane_command(self, name):
        return self.tmux("display-message", "-p", "-t", f"{name}:0.0", "#{pane_current_command}").stdout.strip()


class FakeAPI:
    """Tiny HTTP server: routes['method.name'] = callable(params: dict) -> dict. Records every call."""

    def __init__(self):
        self.routes, self.calls = {}, []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self):
                url = urllib.parse.urlparse(self.path)
                params = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n).decode() if n else ""
                if raw:
                    try:
                        params.update(json.loads(raw))
                    except ValueError:
                        params.update({k: v[0] for k, v in urllib.parse.parse_qs(raw).items()})
                method = url.path.rstrip("/").split("/")[-1]
                api.calls.append((method, params, self.headers.get("Authorization", "")))
                fn = api.routes.get(method)
                body = fn(params) if fn else {"ok": False, "error": f"no route {method}"}
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _serve

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def methods(self):
        return [m for m, _, _ in self.calls]
