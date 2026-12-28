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
        for slug in ("example", "example-pilot"):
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
                        if k not in ("SLACK_NOTIFY_CHANNEL", "AIWF_MODE"):  # not secrets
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

    def test_modes(self):
        hermes = self.home / ".hermes" / "scripts"
        self.scaffold("example", check=0)
        self.assertTrue((hermes / "example-wiki-watch.sh").exists())
        r = self.scaffold("example-pilot", "--force", check=0)
        wt = self.tmp / "work" / "widget-wt"
        self.assertIn("board setup", r.stdout)
        self.assertNotIn("--init", r.stdout)
        self.assertIn("plane_watch.py", (hermes / "example-pilot-plane-watch.sh").read_text())
        self.assertFalse((hermes / "example-pilot-wiki-watch.sh").exists())
        self.run_cmd(wt / "board", "--help", check=0)
        sky, pilot = ((wt / f".claude/skills/{s}-flow/SKILL.md").read_text() for s in ("example", "example-pilot"))
        self.assertIn("[wiki-watch]", sky)
        self.assertNotIn("./board", sky)
        self.assertIn("./board move WID-12", pilot)
        self.assertNotIn("wiki", pilot)
        self.assertIn("AIWF_MODE=pilot", (self.home / ".config/ai-workflow/projects/example-pilot.creds").read_text())

    def test_pilot_without_uat_or_test_db(self):
        pr = json.loads((PROFILES / "example-pilot.json").read_text())
        pr.update(slug="p", branches={"integration": "dev", "production": "dev"}, test_db=None, merge="person")
        f = self.tmp / "p.json"
        f.write_text(json.dumps(pr))
        r = self.py("ai-workflow-setup", "scaffold_project.py", "--profile", f, "--workroot", self.tmp / "work", check=0)
        wt = self.tmp / "work" / "widget-wt"
        self.assertNotIn("docker run", r.stdout)
        for script in (wt / "board", self.home / ".config/ai-workflow/jobs/p-plane-watch.sh"):
            self.assertIn("--done-on acme/widget:dev", script.read_text())
        flow = (wt / ".claude/skills/p-flow/SKILL.md").read_text()
        for text in ("feature/<id> -> `dev` |", "Never merge", "Done --pr PR_URL"):
            self.assertIn(text, flow)
        for text in ("Release to production", "Test DB", "Squash-merge", "{{", "./board move <id> UAT"):
            self.assertNotIn(text, flow)

    def test_profile_must_fit_its_mode(self):
        good = json.loads((PROFILES / "example-pilot.json").read_text())
        wiki = {"wiki": {"collection": "c"}}
        for change in ({"mode": "x"}, {"mode": "sky-team"}, {"sources": wiki}):
            with self.subTest(change=change):
                f = self.tmp / "p.json"
                f.write_text(json.dumps({**good, **change}))
                r = self.py("ai-workflow-setup", "scaffold_project.py", "--profile", f, "--workroot", self.tmp / "work")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertFalse((self.tmp / "work").exists())

    def test_dry_run_writes_nothing(self):
        self.scaffold("example", "--dry-run", check=0)
        self.assertFalse((self.tmp / "work").exists())
        self.assertFalse((self.home / ".config").exists())


class TestSwitch(Sandbox):
    """Both switches on one project that has a wiki and a Plane board."""

    def setUp(self):
        super().setUp()
        pr = json.loads((PROFILES / "example.json").read_text())
        pr["sources"]["plane"] = {"workspace": "acme", "project": "WID"}
        self.profile = self.tmp / "example.json"
        self.profile.write_text(json.dumps(pr))
        self.py("ai-workflow-setup", "scaffold_project.py", *self.common(), check=0)
        self.jobs = self.home / ".config/ai-workflow/jobs"       # no Hermes in this HOME
        self.creds = self.home / ".config/ai-workflow/projects/example.creds"
        wt = self.tmp / "work" / "widget-wt"
        self.flow, self.board = wt / ".claude/skills/example-flow/SKILL.md", wt / "board"
        # stand-ins that note when they really run
        self.ran = self.tmp / "ran"
        self.board.write_text("#!/bin/sh\nexit ${BOARD_RC:-0}\n")
        for f in self.jobs.glob("*-watch.sh"):
            f.write_text("".join(l + "\n" if not l.startswith("exec ") else f'echo "{f.stem} $*" >> {self.ran}\n'
                                 for l in f.read_text().splitlines()))

    def common(self):
        return "--profile", self.profile, "--workroot", self.tmp / "work"

    def switch(self, *args, check=0, **env):
        return self.py("ai-workflow-setup", "switch.py", *self.common(), *args, check=check, env=env)

    def poll(self):
        """Run every watcher job once, as cron does; names of those that did something."""
        self.ran.write_text("")
        for f in sorted(self.jobs.glob("*-watch.sh")):
            self.run_cmd("bash", f, check=0)
        return self.ran.read_text().split()

    def test_mode_there_and_back_keeps_edits(self):
        self.assertEqual(self.poll(), ["example-wiki-watch"])
        self.flow.write_text(self.flow.read_text().replace("## Safety", "## Safety\nMY RULE").replace("1. **Intake.**", "1. **Intake.** MY STEP"))
        before = self.flow.read_text()
        self.switch("--mode", "pilot")
        self.assertEqual(self.poll(), ["example-plane-watch"])
        pilot = self.flow.read_text()
        for text in ("| Mode | pilot |", "Plane board `acme/WID`", "[plane-watch] or [approval]", "MY RULE", "./board move"):
            self.assertIn(text, pilot)
        self.assertNotIn("MY STEP", pilot)
        self.assertEqual(json.loads(self.profile.read_text())["mode"], "pilot")
        self.py("ai-workflow-setup", "scaffold_project.py", *self.common(), check=0)

        self.ran.write_text("")
        self.switch("--mode", "sky-team")
        self.assertEqual(self.ran.read_text(), "example-wiki-watch --init\n", "old wiki changes are marked seen")
        self.assertEqual(self.flow.read_text(), before, "back to exactly what it was")
        self.assertEqual(self.poll(), ["example-wiki-watch"])
        self.switch("--mode", "pilot")
        self.ran.write_text("")
        self.switch("--mode", "sky-team", "--keep-pending")
        self.assertEqual(self.ran.read_text(), "")

    def test_not_ready_changes_nothing(self):
        files = (self.flow, self.creds, self.profile)
        before = [f.read_text() for f in files]
        self.switch("--mode", "pilot", check=1, BOARD_RC="1")
        self.assertIn("AIWF_LITELLM_KEY", self.switch("--auth", "litellm", check=1).stderr)
        (self.jobs / "example-plane-watch.sh").unlink()
        self.assertIn("scaffold_project.py", self.switch("--mode", "pilot", check=1).stderr)
        self.assertEqual([f.read_text() for f in files], before)

    def test_switches_are_independent(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "claude").write_text("#!/bin/sh\nexit 0\n")
        (bin_dir / "claude").chmod(0o755)
        self.env["PATH"] = f"{bin_dir}:{self.env['PATH']}"
        self.creds.write_text(self.creds.read_text() + "".join(
            f"{k}=v\n" for k in ("AIWF_LITELLM_URL", "AIWF_LITELLM_KEY", "AIWF_OPUS_MODEL", "AIWF_SONNET_MODEL")))
        seen = set()
        for mode, auth in (("sky-team", "subscription"), ("pilot", "subscription"), ("pilot", "litellm"), ("sky-team", "litellm")):
            shown = self.switch().stdout
            if f"mode: {mode}\n" not in shown:
                self.switch("--mode", mode)
                self.assertIn(shown.split("auth: ")[1], self.switch().stdout, "changing mode leaves auth alone")
            if f"auth: {auth} (project)" not in self.switch().stdout:
                self.switch("--auth", auth)
            shown = self.switch().stdout
            self.assertIn(f"mode: {mode}\nauth: {auth} (project)", shown)
            self.assertEqual(self.poll(), ["example-plane-watch" if mode == "pilot" else "example-wiki-watch"])
            seen.add(shown)
        self.assertEqual(len(seen), 4, "all four combinations")
        self.assertIn("AIWF_LITELLM_KEY=v", self.creds.read_text())
        self.assertEqual(stat.S_IMODE(self.creds.stat().st_mode), 0o600)
        self.switch("--mode", "pilot", "--auth", "litellm", check=2)

    def test_scaffold_refuses_a_hand_edited_mode(self):
        pr = json.loads(self.profile.read_text())
        self.profile.write_text(json.dumps({**pr, "mode": "pilot"}))
        r = self.py("ai-workflow-setup", "scaffold_project.py", *self.common(), "--force", check=1)
        self.assertIn("switch.py", r.stderr)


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
