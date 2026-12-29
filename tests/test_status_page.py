"""scripts/status_page.py: what a live link shows in each column, and what it hides."""
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import REPO

sys.path.insert(0, str(REPO / "scripts"))
import status_page  # noqa: E402


class TestLiveLinks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file, self.now = Path(tmp.name) / "state/links.json", 1000.0
        self.links = self.open()

    def open(self):
        return status_page.Links(self.file, lambda slug: {"session": "Claude is working", "screen": "<b>building</b>"}, lambda: self.now)

    def board(self, person=True, **cards):
        self.links.seen("widget", "<Widget>", ["Todo", "In Queue", "In Progress", "PR", "Escalation", "Done", "Cancel"],
                        {k.replace("_", "-"): v for k, v in cards.items()}, person)

    def test_every_column(self):
        token = self.links.add("widget", "WID-1")
        self.assertIn("Reading the board", self.links.body(token))
        for column in ("Todo", "In Queue", "In Progress", "PR"):
            self.board(WID_1=column)
            page = self.links.body(token)
            self.assertIn("&lt;b&gt;building&lt;/b&gt;", page)
            self.assertIn(f"aria-current=step>{column}<", page)
            self.assertEqual("Techlead to allow the merge on Telegram" in page, column == "PR")
        self.board(person=False, WID_1="PR")
        self.assertNotIn("Techlead", self.links.body(token))
        for column, text in (("Done", "is done and merged"), ("Cancel", "was cancelled"), ("Escalation", "needs Techlead escalation")):
            self.board(WID_1=column)
            page = self.links.body(token)
            self.assertIn(text, page)
            self.assertNotIn("building", page)
        self.now += 86400 * 30
        self.assertIn("is done", (self.board(WID_1="Done"), self.links.body(token))[1], "it does not expire")
        self.board(WID_1="Backlog")
        self.assertNotIn("building", self.links.body(token))
        self.board(WID_1="Todo", WID_2="In Progress")
        self.assertIn("The screen shows WID-2", self.links.body(token))
        self.board()
        self.assertIsNone(self.links.body(token), "deleted")

    def test_closed_and_kept(self):
        token = self.links.add("widget", "WID-1")
        self.assertEqual(self.links.add("widget", "WID-1"), token, "one link per card")
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.links = self.open()
        self.board(WID_1="Todo")
        self.assertTrue(self.links.body(token), "after a restart")
        self.links.end("widget", "WID-1")
        self.assertIsNone(self.links.body(token))
        self.assertNotEqual(self.links.add("widget", "WID-1"), token)
        self.assertIsNone(self.links.body(token), "the old address stays dead")

    def test_secrets_are_hidden(self):
        fake = "Zq9" + "x7Lm" * 8
        for text in (f"use {fake} now", "DB_PASS" + f"WORD={fake}", '"api_' + f'key": "{fake}"', "sk-" + fake, "gh" + "p_" + fake,
                     f"postgres://app:{fake}@db/x", f"Authorization: Bearer {fake}", "-----BEGIN " + f"PRIVATE KEY-----\n{fake}\nabc"):
            self.assertNotIn(fake, status_page.hide(text, {fake} if text.startswith("use") else ()), text[:14])
        self.assertEqual(status_page.hide("3 tests passed, token count 12"), "3 tests passed, token count 12")


if __name__ == "__main__":
    unittest.main()
