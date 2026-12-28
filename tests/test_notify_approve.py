"""notify-approve against a fake Slack / Telegram API."""
import json
import subprocess

from helpers import PY, FakeAPI, Sandbox, script


class NotifyCase(Sandbox):
    def setUp(self):
        super().setUp()
        self.api = FakeAPI()
        self.addCleanup(self.api.close)
        self.posted = []
        self.reactions = []

        def post(p):
            self.posted.append(p)
            return {"ok": True, "channel": "D42", "ts": "1700000000.000100"}

        self.api.routes["chat.postMessage"] = post
        self.api.routes["reactions.get"] = lambda p: {"ok": True, "message": {"reactions": self.reactions}}
        self.api.routes["sendMessage"] = lambda p: {"ok": True}
        self.env.update(AIWF_SLACK_API=self.api.url, AIWF_TELEGRAM_API=self.api.url,
                        SLACK_BOT_TOKEN="test-bot-token", SLACK_NOTIFY_CHANNEL="C-NOTIFY",
                        TELEGRAM_BOT_TOKEN="123:test", TELEGRAM_CHAT_ID="-100777")
        self.wd = self.tmp / "wt"
        self.wd.mkdir()


class TestNotify(NotifyCase):
    def test_both_channels_with_alert_prefix(self):
        self.py("notify-approve", "notify.py", "--level", "alert", "--project", "EXAMPLE", "CI đỏ", check=0)
        self.assertEqual(self.posted[0]["channel"], "C-NOTIFY")
        self.assertEqual(self.posted[0]["text"], "[ALERT] [EXAMPLE] CI đỏ")
        tg = [p for m, p, _ in self.api.calls if m == "sendMessage"]
        self.assertEqual(tg[0]["chat_id"], "-100777")

    def test_one_failing_channel_still_sends_the_other(self):
        self.api.routes["chat.postMessage"] = lambda p: {"ok": False, "error": "channel_not_found"}
        r = self.py("notify-approve", "notify.py", "xin chào")
        self.assertEqual(r.returncode, 1)
        self.assertIn("channel_not_found", r.stderr)
        self.assertIn("sendMessage", self.api.methods())
        self.assertNotIn("test-bot-token", r.stdout + r.stderr)

    def test_auto_uses_what_is_set_up(self):
        for k in ("SLACK_NOTIFY_CHANNEL", "SLACK_BOT_TOKEN"):
            del self.env[k]
        self.py("notify-approve", "notify.py", "--to", "auto", "xong", check=0)
        self.assertEqual(self.api.methods(), ["sendMessage"])
        del self.env["TELEGRAM_BOT_TOKEN"]
        self.assertIn("neither", self.py("notify-approve", "notify.py", "--to", "auto", "xong", check=1).stderr)

    def test_an_error_does_not_show_the_token(self):
        self.env["AIWF_TELEGRAM_API"] = "http://127.0.0.1:1"
        r = self.py("notify-approve", "notify.py", "--to", "telegram", "xin chào", check=1)
        self.assertNotIn("123:test", r.stdout + r.stderr)

    def test_stdin_message(self):
        p = subprocess.run([PY, str(script("notify-approve", "notify.py")), "--to", "slack"], input="từ stdin",
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.posted[-1]["text"], "từ stdin")


class TestApprovals(NotifyCase):
    def ask(self, *extra):
        return self.py("notify-approve", "ask_approval.py", "--id", "prod-CR42", "--approver", "UAPP",
                       "--workdir", self.wd, "--project", "EXAMPLE", "--no-telegram", *extra)

    def record(self):
        return json.loads((self.wd / "approvals/prod-CR42.json").read_text())

    def check(self):
        return self.py("notify-approve", "check_approvals.py", "--workdir", self.wd, check=0)

    def test_ask_records_pending_and_refuses_duplicate(self):
        r = self.ask("Release CR42 lên PROD")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.posted[0]["channel"], "UAPP")
        self.assertIn("prod-CR42", self.posted[0]["text"])
        rec = self.record()
        self.assertEqual((rec["status"], rec["channel"], rec["ts"]), ("pending", "D42", "1700000000.000100"))
        again = self.ask("lần nữa")
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("already pending", again.stderr)

    def test_only_the_approvers_reaction_counts(self):
        self.ask("Release CR42")
        self.reactions = [{"name": "white_check_mark", "users": ["USOMEONE"]}]
        self.assertEqual(self.check().stdout, "")
        self.assertEqual(self.record()["status"], "pending")

        self.reactions = [{"name": "white_check_mark::skin-tone-2", "users": ["UAPP"]}]
        self.assertIn("[approval] prod-CR42 APPROVED", self.check().stdout)
        self.assertEqual(self.record()["status"], "approved")
        self.assertEqual(self.check().stdout, "", "a decision is reported once")

    def test_reject_wins_over_approve(self):
        self.ask("Release CR42")
        self.reactions = [{"name": "white_check_mark", "users": ["UAPP"]}, {"name": "x", "users": ["UAPP"]}]
        self.assertIn("REJECTED", self.check().stdout)
        self.assertEqual(self.record()["status"], "rejected")

    def test_falls_back_to_user_token(self):
        self.ask("Release CR42")

        def get(p):
            return {"ok": True, "message": {"reactions": [{"name": "+1", "users": ["UAPP"]}]}}
        calls = []

        def route(p):
            calls.append(1)
            return {"ok": False, "error": "not_in_channel"} if len(calls) == 1 else get(p)
        self.api.routes["reactions.get"] = route
        self.env["SLACK_USER_TOKEN"] = "test-user-token"
        self.assertIn("APPROVED", self.check().stdout)
        auths = [h for m, _, h in self.api.calls if m == "reactions.get"]
        self.assertEqual(auths, ["Bearer test-bot-token", "Bearer test-user-token"])
