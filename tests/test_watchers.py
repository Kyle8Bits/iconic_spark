"""request-watcher against a fake Outline / Slack API and an isolated tmux server."""
import json
import time
import unittest

from helpers import HAS_TMUX, FakeAPI, Sandbox

BA, DEV, ME = "Lan (BA)", "Minh (dev)", "UME"


class WatcherCase(Sandbox):
    def setUp(self):
        super().setUp()
        self.api = FakeAPI()
        self.addCleanup(self.api.close)
        self.inbox = self.tmp / "inbox"


class TestOutlineWatch(WatcherCase):
    def setUp(self):
        super().setUp()
        self.docs = [
            {"id": "d1", "title": "CR-12 Đổi luồng nhập kho", "url": "/doc/cr-12", "text": "Nội dung CR",
             "updatedAt": "2026-12-01T10:00:00Z", "updatedBy": {"name": BA}},
            {"id": "d2", "title": "Ghi chú dev", "url": "/doc/dev", "text": "x",
             "updatedAt": "2026-12-01T10:00:00Z", "updatedBy": {"name": DEV}},
        ]
        self.comments = []
        self.api.routes["documents.list"] = lambda p: {"data": self.docs}
        self.api.routes["comments.list"] = lambda p: {"data": self.comments}
        self.env.update(OUTLINE_URL=self.api.url, OUTLINE_API_KEY="test-outline-key")
        self.state = self.tmp / "state.json"

    def watch(self, *extra):
        return self.py("request-watcher", "outline_watch.py", "--collection", "c1", "--author", "BA",
                       "--state", self.state, *extra, check=0)

    def test_init_then_only_ba_changes(self):
        self.assertEqual(self.watch("--init").stdout, "")
        self.assertEqual(self.watch().stdout, "", "nothing changed since init")

        self.docs[0]["updatedAt"] = "2026-12-02T09:00:00Z"
        self.docs[1]["updatedAt"] = "2026-12-02T09:00:00Z"
        self.comments.append({"id": "c9", "documentId": "d1", "createdAt": "2026-12-02T09:05:00Z",
                              "createdBy": {"name": BA},
                              "data": {"content": [{"content": [{"text": "Thêm cột ghi chú"}]}]}})
        out = self.watch().stdout
        self.assertIn("CR-12 Đổi luồng nhập kho", out)
        self.assertIn("Thêm cột ghi chú", out)
        self.assertNotIn("Ghi chú dev", out, "changes by people outside --author are ignored")
        self.assertEqual(self.watch().stdout, "", "printed changes are marked seen")

    def test_dry_run_does_not_mark_seen(self):
        self.watch("--init")
        self.docs[0]["updatedAt"] = "2026-12-03T00:00:00Z"
        self.assertIn("CR-12", self.watch("--dry-run").stdout)
        self.assertIn("CR-12", self.watch().stdout)

    def test_auth_header_and_no_key_in_output(self):
        r = self.watch("--init")
        self.assertTrue(all(h == "Bearer test-outline-key" for _, _, h in self.api.calls))
        self.assertNotIn("test-outline-key", r.stdout + r.stderr)

    def test_missing_credentials(self):
        self.env.pop("OUTLINE_API_KEY")
        r = self.py("request-watcher", "outline_watch.py", "--collection", "c1", "--state", self.state,
                    "--creds", self.tmp / "none")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("missing OUTLINE_API_KEY", r.stderr)

    def test_creds_file_list_first_hit_wins(self):
        self.env.pop("OUTLINE_API_KEY")
        project, shared = self.tmp / "p.creds", self.tmp / "shared"
        project.write_text("OUTLINE_API_KEY=from-project\n")
        shared.write_text("OUTLINE_API_KEY=from-shared\n")
        self.py("request-watcher", "outline_watch.py", "--collection", "c1", "--state", self.state, "--init",
                "--creds", f"{project}:{shared}", check=0)
        self.assertEqual(self.api.calls[0][2], "Bearer from-project")

    @unittest.skipUnless(HAS_TMUX, "tmux not installed")
    def test_hands_over_to_ready_pane_or_keeps_pending(self):
        self.watch("--init")
        self.docs[0]["updatedAt"] = "2026-12-04T00:00:00Z"

        r = self.watch("--pane", "proj:0.0", "--inbox", self.inbox)       # no such session yet
        self.assertIn("Không giao được", r.stdout)
        self.assertIn("CR-12", r.stdout)

        self.new_session("proj", "cat")                                     # a non-shell program = "ready"
        self.wait_for(lambda: self.pane_command("proj") == "cat", what="cat running")
        r = self.watch("--pane", "proj:0.0", "--inbox", self.inbox)
        self.assertEqual(r.stdout, "")
        files = list(self.inbox.glob("wiki-*.md"))
        self.assertTrue(files and "CR-12" in files[0].read_text())
        self.wait_for(lambda: "[wiki-watch]" in self.screen("proj"), what="prompt typed into pane")
        self.assertEqual(self.watch("--pane", "proj:0.0", "--inbox", self.inbox).stdout, "")


class TestSlackWatch(WatcherCase):
    def setUp(self):
        super().setUp()
        now = time.time()
        self.ts = lambda k: f"{now - 1000 + k:.6f}"
        self.msgs = [
            {"ts": self.ts(1), "user": "UBA", "text": f"<@{ME}> làm giúp báo cáo tồn kho"},
            {"ts": self.ts(2), "user": "UBOT", "bot_id": "B1", "text": "deploy xong"},
            {"ts": self.ts(3), "user": ME, "text": "ok để mình làm"},
            {"ts": self.ts(4), "user": "UBA", "text": "cái này xong chưa",
             "reactions": [{"name": "eyes", "users": [ME]}]},
        ]
        self.api.routes["conversations.history"] = lambda p: {"ok": True, "messages": self.msgs}
        self.api.routes["conversations.replies"] = lambda p: {"ok": True, "messages": []}
        self.api.routes["users.info"] = lambda p: {"ok": True, "user": {"real_name": {"UBA": "Lan", ME: "Owner"}.get(p["user"], "?")}}
        self.env.update(AIWF_SLACK_API=self.api.url, SLACK_BOT_TOKEN="test-bot-token")
        self.state = self.tmp / "slack.json"

    def watch(self, *extra):
        return self.py("request-watcher", "slack_watch.py", "--channel", "C1", "--channel-name", "proj-x",
                       "--me", ME, "--state", self.state, *extra, check=0)

    def test_picks_up_only_new_unhandled_human_messages(self):
        self.watch("--init")
        self.assertEqual(self.watch().stdout, "")
        self.msgs.append({"ts": self.ts(5), "user": "UBA", "text": "<!here> họp 3h nhé"})
        self.msgs.append({"ts": self.ts(6), "user": "UBA", "text": f"<@{ME}> thêm cột giá"})
        out = self.watch().stdout
        self.assertIn("· broadcast", out)
        self.assertIn("· mention", out)
        self.assertIn("@Owner thêm cột giá", out, "user ids are turned into names")
        self.assertNotIn("deploy xong", out)
        self.assertEqual(self.watch().stdout, "")

    def test_kinds_filter(self):
        self.watch("--init")
        self.msgs.append({"ts": self.ts(7), "user": "UBA", "text": "<!channel> nghỉ lễ"})
        self.assertEqual(self.watch("--kinds", "mention").stdout, "")

    def test_slack_error_is_reported(self):
        self.api.routes["conversations.history"] = lambda p: {"ok": False, "error": "not_in_channel"}
        r = self.py("request-watcher", "slack_watch.py", "--channel", "C1", "--state", self.state)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not_in_channel", r.stderr)

    @unittest.skipUnless(HAS_TMUX, "tmux not installed")
    def test_writes_inbox_and_prompts_pane(self):
        self.watch("--init")
        self.msgs.append({"ts": self.ts(8), "user": "UBA", "text": f"<@{ME}> sửa giá vận chuyển"})
        self.new_session("proj", "cat")
        self.wait_for(lambda: self.pane_command("proj") == "cat", what="cat running")
        self.assertEqual(self.watch("--pane", "proj:0.0", "--inbox", self.inbox).stdout, "")
        files = list(self.inbox.glob("slack-*.md"))
        self.assertEqual(len(files), 1)
        self.assertIn("sửa giá vận chuyển", files[0].read_text())
        self.wait_for(lambda: "[slack-watch]" in self.screen("proj"), what="prompt typed into pane")


@unittest.skipUnless(HAS_TMUX, "tmux not installed")
class TestTmuxPrompt(WatcherCase):
    def check(self, pane):
        return self.py("request-watcher", "tmux_prompt.py", pane, "--check").returncode

    def test_pane_states(self):
        self.new_session("other")
        self.assertEqual(self.check("missing:0.0"), 2, "unknown session must not fall back to another pane")
        self.new_session("proj")
        self.wait_for(lambda: self.pane_command("proj") in ("sh", "bash", "zsh"), what="shell")
        self.assertEqual(self.check("proj:0.0"), 3)
        self.type_into("proj", "cat")
        self.wait_for(lambda: self.pane_command("proj") == "cat", what="cat running")
        self.assertEqual(self.check("proj:0.0"), 0)

    def test_send_collapses_newlines(self):
        self.new_session("proj", "cat")
        self.wait_for(lambda: self.pane_command("proj") == "cat", what="cat running")
        self.py("request-watcher", "tmux_prompt.py", "proj:0.0", "dòng một\ndòng hai", check=0)
        self.wait_for(lambda: "dòng một dòng hai" in self.screen("proj"), what="one-line prompt")


if __name__ == "__main__":
    unittest.main()
