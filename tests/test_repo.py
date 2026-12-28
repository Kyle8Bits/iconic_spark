"""Repo-wide checks: every script parses and has --help, every skill has valid frontmatter, no secrets."""
import importlib.util
import re
import subprocess
import unittest

from helpers import PY, REPO, SKILLS, Sandbox

SCRIPTS = sorted(p for p in SKILLS.glob("*/scripts/*") if p.suffix in (".py", ".sh")) + \
    sorted((REPO / "scripts").glob("*.sh"))
# importable helpers that are not command line tools
NO_HELP = {"aiwf_common.py"}


class TestScripts(Sandbox):
    def test_shell_syntax(self):
        for p in (s for s in SCRIPTS if s.suffix == ".sh"):
            with self.subTest(script=p.name):
                self.run_cmd("bash", "-n", p, check=0)

    def test_python_compiles(self):
        for p in (s for s in SCRIPTS if s.suffix == ".py"):
            with self.subTest(script=p.name):
                self.run_cmd(PY, "-m", "py_compile", p, check=0)

    def test_help(self):
        for p in SCRIPTS:
            if p.name in NO_HELP or p.parent.name != "scripts" or p.parent.parent.parent != SKILLS:
                continue
            with self.subTest(script=p.name):
                cmd = [PY, p, "--help"] if p.suffix == ".py" else ["bash", p, "--help"]
                r = self.run_cmd(*cmd, check=0)
                self.assertTrue(r.stdout.strip(), f"{p.name} --help printed nothing")

    def test_scripts_executable(self):
        for p in SCRIPTS:
            if p.name in NO_HELP:
                continue
            with self.subTest(script=p.name):
                self.assertTrue(p.stat().st_mode & 0o111, f"{p} is not executable")


class TestSkills(unittest.TestCase):
    def test_frontmatter(self):
        skills = sorted(d for d in SKILLS.iterdir() if d.is_dir())
        self.assertGreaterEqual(len(skills), 7)
        for d in skills:
            with self.subTest(skill=d.name):
                text = (d / "SKILL.md").read_text(encoding="utf-8")
                self.assertTrue(text.startswith("---\n"))
                head = text.split("---")[1]
                self.assertRegex(head, rf"(?m)^name: {re.escape(d.name)}$")
                desc = re.search(r"(?m)^description: (.+)$", head)
                self.assertTrue(desc and len(desc.group(1)) > 60, "description should say what and when")

    def test_referenced_files_exist(self):
        """Paths like scripts/x.py or references/y.md named in a SKILL.md exist in that skill."""
        for md in SKILLS.glob("*/SKILL.md"):
            for rel in set(re.findall(r"`((?:scripts|references|assets)/[\w./-]+\.\w+)`", md.read_text())):
                with self.subTest(skill=md.parent.name, path=rel):
                    self.assertTrue((md.parent / rel).exists() or any(md.parent.parent.glob(f"*/{rel}")),
                                    f"{md.parent.name}/SKILL.md names {rel}, which does not exist")

    def test_profiles_are_valid_json(self):
        import json
        for p in SKILLS.glob("ai-workflow-setup/assets/profiles/*.json"):
            with self.subTest(profile=p.name):
                pr = json.loads(p.read_text())
                for key in ("slug", "repo", "branches", "tests", "deploy", "keys"):
                    self.assertIn(key, pr)
                self.assertEqual(pr["slug"], p.stem)


class TestNoSecrets(unittest.TestCase):
    def test_tracked_files_have_no_secret_values(self):
        spec = importlib.util.spec_from_file_location("kb_audit", SKILLS / "knowledge-base/scripts/kb_audit.py")
        kb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(kb)
        files = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True).stdout.split()
        hits = []
        for rel in files:
            p = REPO / rel
            if p.suffix in (".png", ".svg", ".excalidraw") or not p.is_file():
                continue
            for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                for kind, rx in kb.SECRET:
                    if rx.search(line):
                        hits.append(f"{rel}:{i}: {kind}")
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
