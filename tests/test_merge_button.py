"""merge_button.py: when it asks, whose tap counts, and what must stop a merge. GitHub and Telegram are stand-ins."""
import contextlib
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import SKILLS

sys.path.insert(0, str(SKILLS / "notify-approve" / "scripts"))
import merge_button as mb  # noqa: E402

URL = "https://github.com/acme/widget/pull/9"


class TestMergeButton(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.creds = self.dir / "creds"
        self.set_creds(42)
        self.pr = {"number": 9, "state": "OPEN", "isDraft": False, "baseRefName": "dev", "headRefName": "feature/wid-4-x", "headRefOid": "aaa111",
                   "title": "Keep the code", "url": URL, "mergeable": "MERGEABLE",
                   "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}, {"context": "Preview", "state": "FAILURE"}]}
        self.sent, self.merges, self.told, self.updates, self.ready, self.gh_error = [], [], [], [], True, None
        for name, fake in (("gh", self.gh), ("telegram_api", self.telegram), ("has_hermes", lambda: False),
                           ("telegram", lambda text, creds: self.sent.append(("plain", {"text": text})))):
            p = mock.patch.object(mb, name, fake)
            p.start()
            self.addCleanup(p.stop)
        env = mock.patch.dict("os.environ")
        env.start()
        self.addCleanup(env.stop)
        for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TELEGRAM_APPROVER_ID"):
            mb.os.environ.pop(k, None)
        self.project = {"dir": self.dir, "repo": "acme/widget", "base": "dev", "checks": ["ci"], "method": "merge", "creds": str(self.creds)}
        self.listen = mb.Merges(lambda: {"wid": self.project}, lambda slug, text: self.ready and not self.told.append(text), lambda *a: None)

    def set_creds(self, chat, more=""):
        self.creds.write_text(f"TELEGRAM_BOT_TOKEN=1:bot\nTELEGRAM_CHAT_ID={chat}\n{more}")

    def gh(self, *args):
        if args[1] == "view":
            return json.dumps(self.pr)
        if self.gh_error:
            raise mb.GitHubError(self.gh_error)
        self.merges.append(args)
        self.pr["state"] = "MERGED"

    def telegram(self, call, creds, wait=25, **params):
        if call == "getUpdates":
            got, self.updates = self.updates, []
            return got
        self.sent.append((call, params))
        return {"message_id": 7, "chat": {"id": params.get("chat_id") and int(params["chat_id"])}}

    def ask(self, base="dev"):
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                mb.main(["wid-4", URL, "--repo", "acme/widget", "--base", base, "--checks", "ci", "--workdir", str(self.dir), "--creds", str(self.creds)])
        except SystemExit as e:
            return str(e)
        return out.getvalue()

    def rec(self):
        return json.loads((self.dir / "merges/WID-4.json").read_text())

    def tap(self, choice="y", who=42, message=7, token=None, chat=42):
        self.updates.append({"update_id": 1, "callback_query": {"id": "q", "from": {"id": who}, "data": f"{token or self.rec()['token']}:{choice}",
                                                                "message": {"message_id": message, "chat": {"id": chat}}}})
        self.listen.step(0)

    def test_a_tap_merges_the_commit_that_was_asked_about(self):
        self.assertIn("asked for WID-4", self.ask())
        self.assertIn("already asked", self.ask())
        self.tap()
        self.assertEqual(self.merges, [("pr", "merge", URL, "--merge", "--match-head-commit", "aaa111")])
        self.assertEqual(self.told, [f"[merge] WID-4 MERGED: {URL}. Go on with the flow."])
        self.assertEqual((self.rec()["status"], self.rec()["told"]), ("merged", True))
        self.assertFalse(self.listen.step(0), "nothing left to wait for")

    def test_only_the_person_and_only_that_message(self):
        self.ask()
        for wrong in ({"who": 43}, {"message": 8}, {"chat": 1}, {"token": "guess"}, {"choice": "z"}):
            self.tap(**wrong)
        self.assertEqual((self.merges, self.told, self.rec()["status"]), ([], [], "pending"))

    def test_not_asked_when_the_pr_is_not_ready(self):
        ok = dict(self.pr)
        for change, why in (({"baseRefName": "main"}, "not dev"), ({"isDraft": True}, "draft"), ({"mergeable": "CONFLICTING"}, "conflicts"),
                            ({"state": "MERGED"}, "merged"), ({"headRefName": "wid-40"}, "names WID-4"),
                            ({"statusCheckRollup": []}, "has not reported"),
                            ({"statusCheckRollup": [{"name": "ci", "conclusion": "", "status": "IN_PROGRESS"}]}, "not green"),
                            ({"statusCheckRollup": [{"name": "ci", "conclusion": "SKIPPED"}]}, "skipped"),
                            ({"url": "https://github.com/evil/widget/pull/9"}, "not a pull request of")):
            self.pr = {**ok, **change}
            self.assertIn(why, self.ask(), change)
        self.assertEqual(self.sent, [])

    def test_without_named_checks_all_count(self):
        rollup = self.pr["statusCheckRollup"]
        self.assertIn("Preview", mb.checks_problem(rollup, []))
        self.assertEqual(mb.checks_problem(rollup[:1], []), "")

    def test_what_changed_after_the_question_stops_the_merge(self):
        for change, why in (({"headRefOid": "bbb222"}, "new commits"), ({"baseRefName": "main"}, "not dev"),
                            ({"statusCheckRollup": [{"name": "ci", "conclusion": "FAILURE"}]}, "not green")):
            with self.subTest(why):
                before = dict(self.pr)
                self.told.clear()
                self.assertIn("asked for", self.ask())
                self.listen.looked[self.dir / "merges/WID-4.json"] = time.time()  # the tap comes before the next look at GitHub
                self.pr.update(change)
                self.tap()
                self.assertEqual(self.merges, [])
                self.assertIn("BLOCKED", self.told[0])
                self.assertIn(why, self.told[0])
                self.pr = before

    def test_not_yet_then_merged_on_github(self):
        self.ask()
        self.tap("n")
        self.assertIn("NOT YET", self.told[0])
        self.pr["state"] = "MERGED"
        self.listen.looked.clear()
        self.listen.step(0)
        self.assertIn("MERGED on GitHub", self.told[1])
        self.assertEqual(self.merges, [])

    def test_answer_waits_for_the_session(self):
        self.ask()
        self.ready = False
        self.tap()
        self.assertEqual((len(self.merges), self.rec()["told"]), (1, False))
        self.ready = True
        self.listen.step(0)
        self.listen.step(0)
        self.assertEqual((len(self.merges), len(self.told)), (1, 1))

    def test_github_trouble_keeps_the_button(self):
        self.ask()
        self.gh_error = "HTTP 502"
        self.tap()
        self.assertEqual((self.rec()["status"], self.told), ("pending", []))
        self.assertIn("HTTP 502", self.sent[-1][1]["text"])
        self.gh_error = None
        self.tap()
        self.assertEqual(self.rec()["status"], "merged")

    def test_no_button_for_production_or_an_open_group(self):
        self.pr["baseRefName"] = "main"
        self.assertIn("production branch", self.ask("main"))
        self.assertEqual(self.sent[-1][0], "plain")
        self.assertNotIn("token", self.rec())
        self.pr["baseRefName"] = "dev"
        (self.dir / "merges/WID-4.json").unlink()
        self.set_creds(-100)
        self.assertIn("TELEGRAM_APPROVER_ID", self.ask())
        (self.dir / "merges/WID-4.json").unlink()
        self.set_creds(-100, "TELEGRAM_APPROVER_ID=42\n")
        self.ask()
        self.tap(who=43, chat=-100)
        self.assertEqual(self.merges, [])
        self.tap(who=42, chat=-100)
        self.assertEqual(len(self.merges), 1)


if __name__ == "__main__":
    unittest.main()
