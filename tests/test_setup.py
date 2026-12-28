"""ai-workflow-setup: scaffold a project from each sample profile, detect a repo, bootstrap."""
import json
import re
import stat
import subprocess
import unittest

from helpers import REPO, SKILLS, Sandbox

PROFILES = SKILLS / "ai-workflow-setup" / "assets" / "profiles"


class TestScaffold(Sandbox):
    def scaffold(self, slug, *extra, **kw):
        (self.home / ".hermes" / "scripts").mkdir(parents=True, exist_ok=True)
        return self.py("ai-workflow-setup", "scaffold_project.py", "--profile", PROFILES / f"{slug}.json",
                       "--workroot", self.tmp / "work", "--hermes-dir", self.home / ".hermes" / "scripts", *extra, **kw)

    def test_every_sample_profile(self):
        for slug in ("example",):
            with self.subTest(profile=slug):
                self.scaffold(slug, check=0)
                pr = json.loads((PROFILES / f"{slug}.json").read_text())
                wt = self.tmp / "work" / (pr["repo"].split("/")[-1] + "-wt")
                for rel in ("CLAUDE.md", "common.md", f".claude/skills/{slug}-flow/SKILL.md", "inbox", "approvals"):
                    self.assertTrue((wt / rel).exists(), f"{slug}: missing {rel}")
                for rel in ("CLAUDE.md", "common.md", f".claude/skills/{slug}-flow/SKILL.md"):
                    self.assertNotIn("{{", (wt / rel).read_text(), f"{slug}: unrendered template var in {rel}")
                flow = (wt / f".claude/skills/{slug}-flow/SKILL.md").read_text()
                self.assertRegex(flow, rf"(?m)^name: {re.escape(slug)}-flow$")

                creds = self.home / ".config/ai-workflow/projects" / f"{slug}.creds"
                self.assertEqual(stat.S_IMODE(creds.stat().st_mode), 0o600)
                for line in creds.read_text().splitlines():
                    if line and not line.startswith("#"):
                        k, _, v = line.partition("=")
                        self.assertRegex(k, r"^[A-Z][A-Z0-9_]*$")
                        if k != "SLACK_NOTIFY_CHANNEL":  # a channel id is not a secret
                            self.assertEqual(v, "", f"{slug}: {k} should be left empty")

                lines = (self.home / ".config/ai-workflow/sessions.conf").read_text().splitlines()
                self.assertIn(f"{slug}|{wt}|claude {{resume}}", lines)

                for w in (self.home / ".hermes/scripts").glob(f"{slug}-*.sh"):
                    self.assertTrue(w.stat().st_mode & 0o100)
                    self.assertIn("export AIWF_CREDS=", w.read_text())
                    self.run_cmd("bash", "-n", w, check=0)

    def test_rerun_keeps_edits_and_creds(self):
        self.scaffold("example", check=0)
        wt = self.tmp / "work" / "widget-wt"
        (wt / "CLAUDE.md").write_text("edited by hand\n")
        creds = self.home / ".config/ai-workflow/projects/example.creds"
        creds.write_text("AIWF_LITELLM_KEY=filled\n")
        r = self.scaffold("example", check=0)
        self.assertEqual((wt / "CLAUDE.md").read_text(), "edited by hand\n")
        self.assertEqual(creds.read_text(), "AIWF_LITELLM_KEY=filled\n")
        self.assertIn("never overwritten", r.stdout)
        conf = (self.home / ".config/ai-workflow/sessions.conf").read_text().splitlines()
        self.assertEqual(sum(1 for l in conf if l.startswith("example|")), 1)
        self.scaffold("example", "--force", check=0)
        self.assertNotEqual((wt / "CLAUDE.md").read_text(), "edited by hand\n")
        self.assertEqual(creds.read_text(), "AIWF_LITELLM_KEY=filled\n")

    def test_dry_run_writes_nothing(self):
        self.scaffold("example", "--dry-run", check=0)
        self.assertFalse((self.tmp / "work").exists())
        self.assertFalse((self.home / ".config").exists())


class TestDetectRepo(Sandbox):
    def make_repo(self):
        repo = self.tmp / "widget"
        (repo / ".github/workflows").mkdir(parents=True)
        (repo / ".github/workflows/ci.yml").write_text(
            "on: [pull_request]\njobs:\n  api:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/setup-python@v5\n        with:\n          python-version: '3.12'\n"
            "      - run: pytest -q\n        working-directory: backend\n"
            "  web:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/setup-node@v4\n        with:\n          node-version: 22\n"
            "      - run: npx vitest run\n        working-directory: web\n")
        (repo / "render.yaml").write_text("services:\n  - type: web\n    name: widget-api\n    branch: main\n")
        (repo / "docker-compose.yml").write_text("services:\n  db:\n    image: pgvector/pgvector:pg16\n")
        git = ["git", "-C", str(repo)]
        for cmd in (["init", "-q", "-b", "main"], ["remote", "add", "origin", "https://github.com/acme/widget.git"],
                    ["-c", "user.email=t@example.com", "-c", "user.name=t", "add", "."],
                    ["-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "init"]):
            subprocess.run(git + cmd, check=True, capture_output=True, env=self.env)
        return repo

    def test_reads_ci_deploy_and_db(self):
        r = self.py("ai-workflow-setup", "detect_repo.py", "--repo", self.make_repo(), check=0)
        found = json.loads(r.stdout)
        self.assertEqual(found["repo"], "acme/widget")
        self.assertEqual(sorted(found["ci_jobs"]), ["api", "web"])
        joined = " ".join(found["test_commands"])
        self.assertIn("pytest", joined)
        self.assertIn("vitest", joined)
        self.assertIn("22", " ".join(map(str, found["node"])))
        self.assertTrue(any(d["platform"] == "render" for d in found["deploy"]))
        self.assertIn("pgvector", found["db_image"])

    def test_not_a_repo(self):
        r = self.py("ai-workflow-setup", "detect_repo.py", "--repo", self.tmp)
        self.assertNotEqual(r.returncode, 0)


class TestBootstrap(Sandbox):
    def test_installs_skills_into_fake_home(self):
        r = self.run_cmd("bash", REPO / "scripts/bootstrap.sh")
        installed = sorted(p.name for p in (self.home / ".claude/skills").iterdir() if p.is_dir())
        self.assertEqual(installed, sorted(p.name for p in SKILLS.iterdir() if p.is_dir()), r.stdout + r.stderr)
        self.assertTrue((self.home / ".claude/skills/.skill-sync.json").exists())


if __name__ == "__main__":
    unittest.main()
