"""session-recovery and agent-workers, with an isolated tmux server and a fake claude."""
import json
import os
import signal
import stat
import subprocess
import sys
import unittest

from helpers import HAS_TMUX, Sandbox, script


@unittest.skipUnless(HAS_TMUX, "tmux not installed")
class TestSessionsUp(Sandbox):
    def setUp(self):
        super().setUp()
        self.wd = self.tmp / "work"
        self.wd.mkdir()
        self.conf = self.tmp / "sessions.conf"
        self.state = self.home / ".config/ai-workflow/state"
        # stands in for Claude Code: prints how it was launched, then stays in the foreground
        self.conf.write_text(f"# comment\nproj|{self.wd}|echo LAUNCH {{resume}}; sleep 300\n")

    def up(self, *extra):
        return self.sh("session-recovery", "sessions_up.sh", "--conf", self.conf, "--no-notify", *extra)

    def child_pid(self):
        """pid of the program the pane's shell is running (what Claude Code would be)."""
        shell = self.tmux("display-message", "-p", "-t", "proj:0.0", "#{pane_pid}").stdout.strip()
        kids = subprocess.run(["pgrep", "-P", shell], capture_output=True, text=True).stdout.split()
        return int(kids[0]) if kids else None

    def test_full_cycle(self):
        # nothing to do yet in dry run
        r = self.up("--dry-run")
        self.assertIn("would create", r.stdout)
        self.assertEqual(self.tmux("has-session", "-t", "=proj").returncode, 1)

        # 1. missing session -> created, launched with --continue (no conversation id known yet)
        r = self.up()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("proj(new session)", r.stdout)
        self.wait_for(lambda: self.pane_command("proj") == "sleep", what="launch")
        self.assertIn("LAUNCH --continue", self.screen("proj"))

        # 2. healthy: silent, and it notes the conversation id of the running process
        pid = self.child_pid()
        self.assertIsNotNone(pid)
        sessions = self.home / ".claude/sessions"
        sessions.mkdir(parents=True)
        (sessions / f"{pid}.json").write_text(json.dumps({"pid": pid, "sessionId": "abc-123", "cwd": str(self.wd)}))
        r = self.up()
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual((self.state / "session-proj").read_text().strip(), "abc-123")

        # 3. the program exits -> pane is a shell -> relaunched with --resume <id>
        os.kill(pid, signal.SIGTERM)
        self.wait_for(lambda: self.pane_command("proj") != "sleep", what="exit to shell")
        r = self.up()
        self.assertIn("proj(claude restarted)", r.stdout)
        self.wait_for(lambda: "LAUNCH --resume abc-123" in self.screen("proj"), what="resume launch")

        # 4. dies again within 15 minutes -> alert, not a silent loop
        self.wait_for(lambda: self.pane_command("proj") == "sleep", what="relaunch")
        os.kill(self.child_pid(), signal.SIGTERM)
        self.wait_for(lambda: self.pane_command("proj") != "sleep", what="exit to shell")
        r = self.up()
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAILED: proj(claude exits right after start)", r.stdout)

    def test_missing_workdir_is_an_alert(self):
        self.conf.write_text(f"gone|{self.tmp}/nope|true\n")
        r = self.up()
        self.assertEqual(r.returncode, 1)
        self.assertIn("gone(workdir missing)", r.stdout)

    def test_no_conf_is_quiet(self):
        r = self.sh("session-recovery", "sessions_up.sh", "--conf", self.tmp / "absent", "--no-notify")
        self.assertEqual((r.returncode, r.stdout), (0, ""))


class TestLaunchAgent(Sandbox):
    def test_plist_is_valid_and_wrapped(self):
        r = self.sh("session-recovery", "install_launchagent.sh", check=0)
        plist = r.stdout.split("\n\n# not installed")[0]
        self.assertIn("<string>/usr/bin/osascript</string>", plist)
        self.assertIn(str(script("session-recovery", "sessions_up.sh")), plist)
        if sys.platform == "darwin":
            f = self.tmp / "a.plist"
            f.write_text(plist)
            self.run_cmd("plutil", "-lint", f, check=0)


class TestRunWorker(Sandbox):
    def setUp(self):
        super().setUp()
        self.wt = self.tmp / "proj-wt" / "r1-a"
        self.wt.mkdir(parents=True)
        self.prompt = self.tmp / "prompt.md"
        self.prompt.write_text("do the thing")
        # fake claude: records its args and the auth-related environment (names + whether set)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "claude"
        fake.write_text("#!/bin/sh\n[ \"$1 $2\" = 'auth status' ] && exit ${FAKE_LOGIN_RC:-0}\n{ echo \"ARGS $*\"; echo \"CWD $(pwd)\";"
                        " echo \"BASE=$ANTHROPIC_BASE_URL\"; [ -n \"$ANTHROPIC_AUTH_TOKEN\" ] && echo TOKEN_SET;"
                        " [ -n \"$ANTHROPIC_API_KEY$CLAUDE_CODE_OAUTH_TOKEN\" ] && echo OTHER_KEY_SET;"
                        " echo \"OPUS=$ANTHROPIC_DEFAULT_OPUS_MODEL\"; } > \"$FAKE_OUT\"\n")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        self.out = self.tmp / "fake.out"
        self.env.update(PATH=f"{bin_dir}:{self.env['PATH']}", FAKE_OUT=str(self.out))

    def worker(self, *extra, **kw):
        return self.sh("agent-workers", "run_worker.sh", "--id", "r1-a", "--worktree", self.wt,
                       "--prompt", self.prompt, *extra, **kw)

    def test_missing_key_exits_78(self):
        r = self.worker("--creds", self.tmp / "none")
        self.assertEqual(r.returncode, 78)
        self.assertIn("AIWF_LITELLM_KEY", r.stderr)

    def test_runs_in_worktree_with_litellm_env(self):
        creds = self.tmp / "p.creds"
        creds.write_text("AIWF_LITELLM_URL=http://gw.example\nAIWF_LITELLM_KEY=sk-test\nAIWF_OPUS_MODEL=opus-x\n")
        r = self.worker("--creds", creds, check=0)
        pid = int(r.stdout.strip())
        self.assertEqual((self.tmp / "proj-wt/r1-a.pid").read_text().strip(), str(pid))
        self.wait_for(self.out.exists, what="fake claude ran")
        self.wait_for(lambda: "OPUS=" in self.out.read_text(), what="fake claude output")
        got = self.out.read_text()
        self.assertIn("-p do the thing --model opus --effort high --permission-mode bypassPermissions", got)
        self.assertIn(f"CWD {self.wt}", got)
        self.assertIn("BASE=http://gw.example", got)
        self.assertIn("TOKEN_SET", got)
        self.assertIn("OPUS=opus-x", got)
        self.assertNotIn("sk-test", r.stdout + r.stderr)

    # a gateway or key inherited from the shell must not reach a subscription agent
    INHERITED = {"ANTHROPIC_BASE_URL": "http://gw.example", "ANTHROPIC_AUTH_TOKEN": "sk-a", "ANTHROPIC_API_KEY": "sk-b",
                 "CLAUDE_CODE_OAUTH_TOKEN": "sk-c", "ANTHROPIC_DEFAULT_OPUS_MODEL": "opus-x"}

    def assert_subscription_run(self, *args):
        self.worker(*args, env=self.INHERITED, check=0)
        self.wait_for(lambda: self.out.exists() and "OPUS=" in self.out.read_text(), what="fake claude output")
        got = self.out.read_text()
        self.assertIn("-p do the thing --model opus", got)
        self.assertIn("BASE=\n", got)
        self.assertIn("OPUS=\n", got)
        self.assertNotIn("TOKEN_SET", got)
        self.assertNotIn("OTHER_KEY_SET", got)

    def test_subscription_uses_machine_login(self):
        self.assert_subscription_run("--auth", "subscription", "--creds", self.tmp / "none")

    def test_subscription_as_default_from_creds(self):
        creds = self.tmp / "p.creds"
        creds.write_text("AIWF_AUTH=subscription\n")
        self.assert_subscription_run("--creds", creds)

    def test_subscription_without_login_exits_78(self):
        r = self.worker("--auth", "subscription", env={"FAKE_LOGIN_RC": "1"})
        self.assertEqual(r.returncode, 78)
        self.assertIn("claude auth login", r.stderr)
        self.assertFalse(self.out.exists())

    def test_check_prereqs_subscription_needs_no_gateway_keys(self):
        creds = self.tmp / "p.creds"
        creds.write_text("AIWF_AUTH=subscription\n")
        r = self.sh("ai-workflow-setup", "check_prereqs.sh", "--creds", creds)
        self.assertIn("claude login", r.stdout)
        self.assertNotIn("AIWF_LITELLM", r.stdout)
        self.assertIn("SLACK_BOT_TOKEN", r.stdout)
        creds.write_text("")
        self.assertIn("AIWF_LITELLM_KEY", self.sh("ai-workflow-setup", "check_prereqs.sh", "--creds", creds).stdout)

    def test_check_prereqs_pilot_wants_plane_not_outline(self):
        creds = self.tmp / "p.creds"
        creds.write_text("AIWF_MODE=pilot\nPLANE_API_TOKEN=x\n")
        out = self.sh("ai-workflow-setup", "check_prereqs.sh", "--creds", creds).stdout
        self.assertRegex(out, r"SET +PLANE_API_TOKEN")
        self.assertNotIn("OUTLINE", out)

    def test_dry_run(self):
        r = self.worker("--auth", "env", "--dry-run", check=0)
        self.assertIn("would run in", r.stdout)
        self.assertFalse(self.out.exists())

    def test_wait_workers_reads_reports(self):
        out = self.tmp / "proj-wt"
        for id_, status in (("r1-a", "done"), ("r1-b", "blocked")):
            (out / f"{id_}.pid").write_text("999999\n")          # no such process: already finished
            (out / f"{id_}.log").write_text("ok\n")
            (out / f"{id_}-report.md").write_text(f"STATUS: {status}\nsummary of {id_}\n")
        wait = ("agent-workers", "wait_workers.sh", "--out", out, "--timeout", "5", "--interval", "1")
        r = self.sh(*wait, "--ids", "r1-a")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("summary of r1-a", r.stdout)
        self.assertEqual(self.sh(*wait, "--ids", "r1-a,r1-b").returncode, 1, "a blocked report fails the wait")
        (out / "r1-a.log").write_text("API Error: rate limit reached\n")
        self.assertEqual(self.sh(*wait, "--ids", "r1-a").returncode, 1, "an error at the end of the log fails")

if __name__ == "__main__":
    unittest.main()
