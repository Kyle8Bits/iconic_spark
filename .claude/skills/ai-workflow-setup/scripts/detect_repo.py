#!/usr/bin/env python3
"""Read a cloned repo and draft a project profile from what is in it, so nobody types it by hand.

  detect_repo.py --repo ~/work/widget                       print what was found
  detect_repo.py --repo ~/work/widget --slug example --write   write assets/profiles/example.json (draft)
  detect_repo.py --repo ~/work/widget --slug example --write --mode pilot   same, work comes from a Plane board

Looks at: git remote + remote branches, .github/workflows/*.yml (job names, run commands, Node and
Python versions), render.yaml, vercel.json, docker-compose*.y*ml (database image), package.json
scripts, pytest/vitest config, CLAUDE.md and docs/contracts presence. Everything it cannot know
(wiki collection, Plane project, Slack channel, approver, key values) is left as <...> for the AI to ask about.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROFILES = HERE.parent / "assets" / "profiles"
TESTISH = re.compile(r"\b(pytest|vitest|jest|npm (run )?(test|build|lint|typecheck)|tsc\b|ruff|mypy|go test|cargo test|make (test|lint|check))")


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def workflows(repo):
    jobs, runs, node, py, triggers = [], [], set(), set(), set()
    for f in sorted((repo / ".github" / "workflows").glob("*.y*ml")):
        text = f.read_text(encoding="utf-8", errors="replace")
        in_jobs = False
        cwd = ""
        for line in text.splitlines():
            if re.match(r"^jobs:\s*$", line):
                in_jobs = True
                continue
            m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
            if in_jobs and m:
                jobs.append(m.group(1))
            m = re.search(r"working-directory:\s*(\S+)", line)
            if m:
                cwd = m.group(1)
            m = re.search(r"\brun:\s*(.+)$", line)
            if m and m.group(1).strip() not in ("|", ">"):
                cmd = m.group(1).strip()
                if TESTISH.search(cmd):
                    runs.append(f"cd {cwd} && {cmd}" if cwd and cwd != "." else cmd)
            m = re.search(r"node-version:\s*['\"]?([\w.]+)", line)
            if m:
                node.add(m.group(1))
            m = re.search(r"python-version:\s*['\"]?([\w.]+)", line)
            if m:
                py.add(m.group(1))
        if re.search(r"pull_request", text):
            triggers.add("pull_request")
    # multi-line run blocks: catch test commands on their own lines
    for f in sorted((repo / ".github" / "workflows").glob("*.y*ml")):
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s and not s.startswith(("-", "#", "run:", "name:", "uses:")) and TESTISH.search(s) and s not in runs:
                if ":" not in s.split()[0]:
                    runs.append(s)
    return {"ci_jobs": jobs, "test_commands": list(dict.fromkeys(runs)), "node": sorted(node), "python": sorted(py),
            "ci_on_pr": "pull_request" in triggers}


def deploys(repo):
    out = []
    r = repo / "render.yaml"
    if r.exists():
        t = r.read_text(errors="replace")
        names = re.findall(r"^\s*-?\s*name:\s*(\S+)", t, re.M)
        branches = re.findall(r"^\s*branch:\s*(\S+)", t, re.M)
        out.append({"platform": "render", "services": names[:8], "branches": sorted(set(branches))})
    for v in [repo / "vercel.json", *repo.glob("apps/*/vercel.json"), *repo.glob("frontend/vercel.json")]:
        if v.exists():
            out.append({"platform": "vercel", "config": str(v.relative_to(repo))})
    if list((repo / "k8s").glob("*")) if (repo / "k8s").exists() else []:
        out.append({"platform": "kubernetes"})
    return out


def database(repo):
    for f in [*repo.glob("docker-compose*.y*ml"), *repo.glob("compose*.y*ml"), *repo.glob("docker/**/compose*.y*ml")]:
        m = re.search(r"image:\s*['\"]?((?:pgvector/pgvector|postgres|postgis/postgis|mysql|mariadb|mongo)[\w./:-]*)", f.read_text(errors="replace"))
        if m:
            return m.group(1)
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--slug")
    ap.add_argument("--write", action="store_true", help="write assets/profiles/<slug>.json (refuses to overwrite)")
    ap.add_argument("--profiles-dir", default=str(PROFILES), help="where --write puts the file")
    ap.add_argument("--mode", choices=["sky-team", "pilot"], default="sky-team",
                    help="sky-team: work from wiki/Slack; pilot: work from a Plane board")
    ap.add_argument("--port", type=int, default=5450, help="test DB port for this project")
    a = ap.parse_args(argv)
    repo = Path(a.repo).expanduser().resolve()
    if not (repo / ".git").exists():
        sys.exit(f"{repo} is not a git clone")

    remote = git(repo, "remote", "get-url", "origin")
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", remote)
    full = m.group(1) if m else "<org>/<repo>"
    branches = sorted({b.strip().replace("origin/", "") for b in git(repo, "branch", "-r").splitlines() if "->" not in b})
    integration = "uat" if "uat" in branches else ("develop" if "develop" in branches else ("dev" if "dev" in branches else "main"))
    production = "main" if "main" in branches else ("master" if "master" in branches else "<production branch>")
    if a.mode == "pilot" and integration == production:
        integration = "uat"  # pilot needs one; the scaffold reminds that it must exist
    wf = workflows(repo)
    dep = deploys(repo)
    db = database(repo)
    found = {
        "repo": full, "remote_branches": branches[:20], "integration_guess": integration, "production_guess": production,
        **wf, "deploy": dep, "db_image": db,
        "has_claude_md": (repo / "CLAUDE.md").exists(), "has_contracts": (repo / "docs" / "contracts").exists(),
        "has_render_yaml": (repo / "render.yaml").exists(),
    }
    if not a.write:
        print(json.dumps(found, indent=2, ensure_ascii=False))
        return 0
    if not a.slug:
        ap.error("--write needs --slug")
    dst = Path(a.profiles_dir) / f"{a.slug}.json"
    if dst.exists():
        sys.exit(f"{dst} exists; edit it instead")
    tests = wf["test_commands"] or ["<test command>"]
    if wf["node"]:
        tests = [t + (f"   # Node {wf['node'][0]}, same as CI" if re.search(r"npm|npx|vitest|tsc", t) else "") for t in tests]
    plat = " + ".join(d["platform"] for d in dep) or "<platform>"
    rules = []
    if found["has_contracts"]:
        rules.append("Read docs/contracts/ before work; behaviour change updates the contract in the same PR.")
    profile = {
        "slug": a.slug, "display": a.slug, "mode": a.mode, "repo": full, "workroot": "~/work",
        "branches": {"integration": integration, "production": production},
        "sources": {"plane": {"workspace": "<plane workspace slug>",
                              "project": re.sub(r"\W|_", "", a.slug).upper()[:5], "every": "2m"}} if a.mode == "pilot" else
                   {"wiki": {"collection": "<wiki collection id>", "authors": ["<BA name>"], "every": "10m"},
                    "slack": None},
        "approver_slack_id": "<approver Slack member id>",
        "notify_channel": "<project Slack channel id>",
        "test_db": {"container": f"{a.slug}-pg", "image": (db or "postgres:16").split()[0], "port": a.port},
        "tests": tests,
        "ci_checks": wf["ci_jobs"] or ["<CI check names>"],
        "deploy": {"platform": plat,
                   "uat": f"<{plat} service for {integration}>" if integration != production else "no UAT: approve every merge",
                   "prod": f"<{plat} service for {production}>",
                   "check": "platform API: deploy live with the merge sha, then smoke test"},
        "keys": [
            {"name": "AIWF_LITELLM_KEY", "store": f"projects/{a.slug}.creds", "for": "agents, virtual key per project"},
            {"name": "SLACK_NOTIFY_CHANNEL", "store": f"projects/{a.slug}.creds", "for": "reports and alerts"},
            {"name": "GitHub", "store": "gh auth (keyring)", "for": "push, PR, merge"},
        ] + ([{"name": "PLANE_API_TOKEN", "store": "shared credentials or keychain plane-api-token",
               "for": "Plane board: watcher and ./board"}] if a.mode == "pilot" else [])
          + ([{"name": "render-api-key", "store": "keychain", "for": "deploy checks"}] if "render" in plat else [])
          + ([{"name": "vercel-token", "store": "keychain", "for": "web deploys"}] if "vercel" in plat else []),
        "rules": rules,
        "_detected": {k: found[k] for k in ("remote_branches", "node", "python", "ci_on_pr", "has_claude_md")},
    }
    dst.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote draft {dst}: check branches, tests, deploy; fill every <...>; remove _detected when done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
