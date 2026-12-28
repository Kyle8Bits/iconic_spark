"""common-skills sync states, knowledge-base audit and search."""
import json
import os
import time

from helpers import Sandbox


class TestSyncSkills(Sandbox):
    def setUp(self):
        super().setUp()
        self.src, self.dst = self.tmp / "src", self.tmp / "dst"
        (self.src / "alpha").mkdir(parents=True)
        (self.src / "alpha/SKILL.md").write_text("---\nname: alpha\ndescription: test skill\n---\nv1\n")

    def status(self, rc=0):
        """--status exits 1 while a target has local edits, so scripts can stop on it."""
        return self.py("common-skills", "sync_skills.py", "--from", self.src, "--to", self.dst, "--status",
                       check=rc).stdout

    def sync(self, *extra):
        return self.py("common-skills", "sync_skills.py", "--from", self.src, "--to", self.dst, *extra, check=0)

    def test_states(self):
        self.assertIn("new", self.status())
        self.sync()
        self.assertIn("up to date", self.status())

        (self.src / "alpha/SKILL.md").write_text("---\nname: alpha\ndescription: test skill\n---\nv2\n")
        self.assertIn("outdated", self.status())
        self.sync()
        self.assertIn("v2", (self.dst / "alpha/SKILL.md").read_text())

        (self.dst / "alpha/SKILL.md").write_text("local edit\n")
        self.assertIn("modified", self.status(rc=1))
        self.py("common-skills", "sync_skills.py", "--from", self.src, "--to", self.dst, check=1)
        self.assertEqual((self.dst / "alpha/SKILL.md").read_text(), "local edit\n", "a local edit must not be overwritten")
        self.sync("--force")
        self.assertIn("v2", (self.dst / "alpha/SKILL.md").read_text())

    def test_dry_run(self):
        self.sync("--dry-run")
        self.assertFalse((self.dst / "alpha").exists())


class TestKbAudit(Sandbox):
    def workdir(self):
        wd = self.tmp / "wt"
        (wd / ".claude/skills/demo-flow").mkdir(parents=True)
        (wd / "CLAUDE.md").write_text("# work dir\n")
        (wd / "common.md").write_text("# common\n")
        (wd / ".claude/skills/demo-flow/SKILL.md").write_text(
            "---\nname: demo-flow\ndescription: demo\n---\nTODO fill <wiki collection id>\n")
        return wd

    def test_flags_unfinished_flow_and_missing_repo_claude(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        r = self.py("knowledge-base", "kb_audit.py", "--workdir", self.workdir(), "--repo", repo)
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r"FAIL\s+repo CLAUDE.md")
        self.assertRegex(r.stdout, r"WARN\s+flow skill unfinished.*1 TODO.*wiki collection id")

    def test_secret_is_located_but_never_printed(self):
        wd = self.workdir()
        value = "xox" + "b-" + "1234567890-abcdefghijkl"
        (wd / "common.md").write_text(f"# common\nSLACK_BOT_TOKEN={value}\n")
        r = self.py("knowledge-base", "kb_audit.py", "--workdir", wd)
        self.assertEqual(r.returncode, 1)
        self.assertIn("common.md:2 looks like a Slack token", r.stdout)
        self.assertNotIn(value, r.stdout + r.stderr)


class TestKbSearch(Sandbox):
    def test_accent_insensitive_and_incremental(self):
        proj = self.home / ".claude/projects/-tmp-demo"
        proj.mkdir(parents=True)
        t = proj / "s1.jsonl"
        rows = [{"type": "user", "message": {"role": "user", "content": "Quy tắc số nhiều cho tên bảng"}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "Dùng snake_case."},
                                                               {"type": "tool_use", "name": "Bash"}]}},
                {"type": "user", "message": {"content": "<system-reminder>ignore me</system-reminder>"}}]
        t.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n")

        r = self.py("knowledge-base", "kb_search.py", "search", "so nhieu", check=0)
        self.assertIn("s1", r.stdout)
        self.assertNotIn("ignore me", self.py("knowledge-base", "kb_search.py", "search", "ignore", check=0).stdout)
        db = self.home / ".config/ai-workflow/kb-index.sqlite"
        self.assertEqual(oct(db.stat().st_mode & 0o777), "0o600")

        with t.open("a") as f:
            f.write(json.dumps({"type": "user", "message": {"content": "triển khai render bị lỗi"}},
                               ensure_ascii=False) + "\n")
        os.utime(t, (time.time() + 5, time.time() + 5))
        self.assertIn("s1", self.py("knowledge-base", "kb_search.py", "search", "trien khai", check=0).stdout)
