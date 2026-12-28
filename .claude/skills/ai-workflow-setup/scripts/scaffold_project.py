#!/usr/bin/env python3
"""Scaffold the agent workflow for one project from a profile.

  scaffold_project.py --new acme                      write profiles/acme.json to fill in (copy of the sample)
  scaffold_project.py --profile example --dry-run        show every file/command it would create
  scaffold_project.py --profile example                  create them (never overwrites without --force)
  scaffold_project.py --profile path/to/acme.json --workroot ~/work

A profile is JSON (see assets/profiles/example.json). It creates the standard layout:

  <workroot>/<repo>/                      clean clone (you clone it; command printed)
  <workroot>/<repo>-wt/                   project work dir = tmux session folder
      CLAUDE.md  common.md  inbox/  approvals/
      .claude/skills/<slug>-flow/SKILL.md project flow skill (only loaded in this session)
  ~/.config/ai-workflow/projects/<slug>.creds   key NAMES for this project, values empty, chmod 600
  ~/.config/ai-workflow/sessions.conf           + one line for session-recovery
  ~/.hermes/scripts/<slug>-*.sh                 watcher / approval wrappers (if Hermes is installed)

and prints the remaining commands (clone, test DB, watcher init, cron registration).
"""
import argparse
import json
import os
import re
import shutil
import stat
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SKILLS_ROOT = SKILL.parent
ASSETS = SKILL / "assets"
CONFIG = Path("~/.config/ai-workflow").expanduser()


def load_profile(ref):
    p = Path(ref).expanduser()
    if not p.exists():
        p = ASSETS / "profiles" / f"{ref}.json"
    if not p.exists():
        sys.exit(f"no profile {ref} (file or one of: {', '.join(x.stem for x in (ASSETS / 'profiles').glob('*.json'))})")
    return json.loads(p.read_text(encoding="utf-8"))


def bullets(items, indent=""):
    return "\n".join(f"{indent}- {x}" for x in items) or f"{indent}- (none yet)"


def context(pr, workroot):
    repo_name = pr["repo"].split("/")[-1]
    repo_dir = f"{workroot}/{repo_name}"
    wt = f"{workroot}/{repo_name}-wt"
    src = pr.get("sources") or {}
    parts = []
    if src.get("wiki"):
        w = src["wiki"]
        parts.append(f"wiki collection `{w['collection']}` (authors: {', '.join(w.get('authors') or ['all'])}, every {w.get('every', '10m')})")
    if src.get("slack"):
        s = src["slack"]
        parts.append(f"Slack #{s.get('channel_name', s['channel'])} ({s.get('kinds', 'mention,broadcast,thread')}, every {s.get('every', '5m')})")
    if src.get("drive"):
        parts.append(f"Drive: {src['drive']}")
    creds = f"~/.config/ai-workflow/projects/{pr['slug']}.creds:~/.config/ai-workflow/credentials"
    db = pr.get("test_db") or {}
    dep = pr.get("deploy") or {}
    return {
        "slug": pr["slug"], "display": pr.get("display", pr["slug"]), "repo": pr["repo"],
        "repo_name": repo_name, "repo_dir": repo_dir, "workdir": wt, "creds": creds,
        "integration": pr["branches"]["integration"], "production": pr["branches"]["production"],
        "sources": "; ".join(parts) or "<none>",
        "db_container": db.get("container", f"{pr['slug']}-pg"), "db_image": db.get("image", "postgres:16"),
        "db_port": str(db.get("port", 5440)),
        "ci_checks": ", ".join(pr.get("ci_checks") or []) or "<names>",
        "deploy_platform": dep.get("platform", "<platform>"), "deploy_uat": dep.get("uat", "<integration env>"),
        "deploy_prod": dep.get("prod", "<production>"), "deploy_check": dep.get("check", "<how a deploy is confirmed>"),
        "tests": "\n".join(f"   - `{t}`" for t in pr.get("tests") or ["<test command>"]),
        "keys": bullets([f"`{k['name']}` — {k['store']} — {k['for']}" for k in pr.get("keys") or []]),
        "rules": bullets(pr.get("rules") or []),
    }


def render(template, ctx):
    text = (ASSETS / template).read_text(encoding="utf-8")
    out = re.sub(r"\{\{(\w+)\}\}", lambda m: ctx.get(m.group(1), m.group(0)), text)
    left = re.findall(r"\{\{\w+\}\}", out)
    if left:
        sys.exit(f"{template}: unfilled {sorted(set(left))}")
    return out


def creds_skeleton(pr):
    """Key names whose store is the project creds file, as empty KEY= lines (values filled by hand)."""
    names = []
    for k in pr.get("keys") or []:
        if f"projects/{pr['slug']}.creds" in k["store"]:
            names += re.findall(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b", k["name"])  # env-style names only
    lines = [f"# {pr['slug']} credentials: fill values here, never commit or print this file.",
             "# Shared keys live in ~/.config/ai-workflow/credentials; this file wins when both have a key."]
    channel = pr.get("notify_channel") or ""
    lines.append(f"SLACK_NOTIFY_CHANNEL={'' if channel.startswith('<') else channel}")
    lines += [f"{n}=" for n in dict.fromkeys(names) if n != "SLACK_NOTIFY_CHANNEL"]
    return "\n".join(lines) + "\n"


def wrappers(pr, ctx):
    """Hermes runs scripts from ~/.hermes/scripts without arguments: one tiny wrapper per job."""
    rw = SKILLS_ROOT / "request-watcher" / "scripts"
    na = SKILLS_ROOT / "notify-approve" / "scripts"
    head = f"#!/usr/bin/env bash\nexport AIWF_CREDS=\"{ctx['creds']}\"\n"
    out, jobs = {}, []
    src = pr.get("sources") or {}
    if src.get("wiki"):
        w = src["wiki"]
        authors = " ".join(f"--author \"{a}\"" for a in w.get("authors") or [])
        out[f"{pr['slug']}-wiki-watch.sh"] = head + (
            f"exec python3 {rw}/outline_watch.py --collection \"{w['collection']}\" {authors} "
            f"--pane {pr['slug']}:0.0 --inbox {ctx['workdir']}/inbox \"$@\"\n")
        jobs.append((w.get("every", "10m"), f"{pr['slug']}-wiki-watch"))
    if src.get("slack"):
        s = src["slack"]
        out[f"{pr['slug']}-slack-watch.sh"] = head + (
            f"exec python3 {rw}/slack_watch.py --channel {s['channel']} --channel-name {s.get('channel_name', 'channel')} "
            f"--me \"{s.get('me', '')}\" --kinds {s.get('kinds', 'mention,broadcast,thread')} "
            f"--pane {pr['slug']}:0.0 --inbox {ctx['workdir']}/inbox \"$@\"\n")
        jobs.append((s.get("every", "5m"), f"{pr['slug']}-slack-watch"))
    out[f"{pr['slug']}-approvals.sh"] = head + (
        f"exec python3 {na}/check_approvals.py --workdir {ctx['workdir']} "
        f"--approver \"{pr.get('approver_slack_id', '')}\" --pane {pr['slug']}:0.0 \"$@\"\n")
    jobs.append(("5m", f"{pr['slug']}-approvals"))
    return out, jobs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile")
    ap.add_argument("--new", metavar="SLUG", help="write a profile skeleton to fill in")
    ap.add_argument("--workroot", help="override the profile's workroot")
    ap.add_argument("--hermes-dir", default="~/.hermes/scripts")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="overwrite generated files (never the creds file)")
    a = ap.parse_args(argv)

    if a.new:
        dst = ASSETS / "profiles" / f"{a.new}.json"
        if dst.exists() and not a.force:
            sys.exit(f"{dst} exists")
        base = json.loads((ASSETS / "profiles" / "example.json").read_text())
        base.update({"slug": a.new, "display": a.new, "repo": "<org>/<repo>", "rules": [],
                     "keys": [k for k in base["keys"] if "LITELLM" in k["name"] or k["name"] == "GitHub"]})
        base["keys"][0]["store"] = f"projects/{a.new}.creds"
        base["test_db"] = {"container": f"{a.new}-pg", "image": "postgres:16", "port": 5450}
        dst.write_text(json.dumps(base, indent=2, ensure_ascii=False) + "\n")
        print(f"wrote {dst} - fill every <...> and the tests/deploy/rules, then run --profile {a.new} --dry-run")
        return 0
    if not a.profile:
        ap.error("give --profile or --new")

    pr = load_profile(a.profile)
    workroot = os.path.expanduser(a.workroot or pr.get("workroot", "~/work"))
    ctx = context(pr, workroot)
    wt = Path(ctx["workdir"])
    files = [
        (wt / "CLAUDE.md", render("workdir-CLAUDE.md.tmpl", ctx), 0o644),
        (wt / "common.md", render("common.md.tmpl", ctx), 0o644),
        (wt / ".claude" / "skills" / f"{pr['slug']}-flow" / "SKILL.md", render("project-flow-skill.md.tmpl", ctx), 0o644),
    ]
    dirs = [wt / "inbox", wt / "approvals"]
    creds_file = CONFIG / "projects" / f"{pr['slug']}.creds"
    hermes = Path(a.hermes_dir).expanduser()
    wraps, jobs = wrappers(pr, ctx)
    sessions = CONFIG / "sessions.conf"
    session_line = f"{pr['slug']}|{wt}|claude {{resume}}"

    tag = "would " if a.dry_run else ""
    for d in dirs:
        print(f"{tag}mkdir  {d}")
        if not a.dry_run:
            d.mkdir(parents=True, exist_ok=True)
    for path, text, mode in files:
        if path.exists() and not a.force:
            print(f"skip   {path} (exists; --force to overwrite)")
            continue
        print(f"{tag}write  {path}")
        if not a.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            path.chmod(mode)
    if creds_file.exists():
        print(f"keep   {creds_file} (credentials are never overwritten)")
    else:
        print(f"{tag}write  {creds_file} (names only, chmod 600)")
        if not a.dry_run:
            creds_file.parent.mkdir(parents=True, exist_ok=True)
            creds_file.write_text(creds_skeleton(pr))
            creds_file.chmod(stat.S_IRUSR | stat.S_IWUSR)
    present = sessions.exists() and any(l.split("|")[0] == pr["slug"] for l in sessions.read_text().splitlines())
    print(f"keep   {sessions} ({pr['slug']} already listed)" if present else f"{tag}append {sessions}: {session_line}")
    if not present and not a.dry_run:
        sessions.parent.mkdir(parents=True, exist_ok=True)
        with sessions.open("a") as f:
            f.write(session_line + "\n")
    if hermes.parent.exists():
        for name, text in wraps.items():
            path = hermes / name
            if path.exists() and not a.force:
                print(f"skip   {path} (exists)")
                continue
            print(f"{tag}write  {path}")
            if not a.dry_run:
                path.write_text(text)
                path.chmod(0o755)
    else:
        print(f"note   {hermes.parent} not found: Hermes not installed; schedule the watchers with launchd/cron instead")

    print("\nNext, by hand (read each before running):")
    if not Path(ctx["repo_dir"]).exists():
        print(f"  gh repo clone {pr['repo']} {ctx['repo_dir']}")
    print(f"  docker run -d --name {ctx['db_container']} -p {ctx['db_port']}:5432 -e POSTGRES_PASSWORD=<local-only> {ctx['db_image']}")
    print(f"  $EDITOR {creds_file}                      # fill the values")
    print(f"  bash {HERE}/check_prereqs.sh --creds {ctx['creds']}")
    for name in wraps:
        if "approvals" not in name:
            print(f"  bash {hermes / name} --init 2>/dev/null || true   # seed watcher state (first run prints nothing)")
    for every, job in jobs:
        print(f"  hermes cron create \"every {every}\" --name {job} --script {job}.sh --no-agent --deliver telegram")
    print(f"  tmux new -s {pr['slug']} -c {wt}   # then: claude   (session-recovery keeps it alive after this)")
    print(f"  python3 {SKILLS_ROOT}/knowledge-base/scripts/kb_audit.py --workdir {wt} --repo {ctx['repo_dir']}")
    print(f"\nThen fill the TODO in {wt}/.claude/skills/{pr['slug']}-flow/SKILL.md and dry-run one small request.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
