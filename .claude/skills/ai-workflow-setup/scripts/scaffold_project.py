#!/usr/bin/env python3
"""Scaffold the agent workflow for one project from a profile.

  scaffold_project.py --new acme [--mode pilot]       write profiles/acme.json to fill in (copy of a sample)
  scaffold_project.py --profile example --dry-run        show every file/command it would create
  scaffold_project.py --profile example                  create them (never overwrites without --force)
  scaffold_project.py --profile path/to/acme.json --workroot ~/work

Modes: sky-team = work comes from the wiki / Slack; pilot = work comes from a Plane board, cards move
through its columns. A profile may hold the sources of both; "mode" picks the one that is active, and
switch.py changes it later. A profile is JSON (assets/profiles/example.json, example-pilot.json; no "mode" means
sky-team). It creates the standard layout:

  <workroot>/<repo>/                      clean clone (you clone it; command printed)
  <workroot>/<repo>-wt/                   project work dir = tmux session folder
      CLAUDE.md  common.md  inbox/  approvals/
      .claude/skills/<slug>-flow/SKILL.md project flow skill (only loaded in this session)
      board                               with a Plane board: read and move the project's cards
  ~/.config/ai-workflow/projects/<slug>.creds   key NAMES for this project, values empty, chmod 600
  ~/.config/ai-workflow/sessions.conf           + one line for session-recovery
  ~/.hermes/scripts/<slug>-*.sh                 watcher / approval wrappers; a watcher of the mode that
                                                is not active does nothing
                                                (~/.config/ai-workflow/jobs/ without Hermes)

and prints the remaining commands (clone, test DB, watcher init, cron registration).
"""
import argparse
import json
import os
import re
import shlex
import stat
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SKILLS_ROOT = SKILL.parent
ASSETS = SKILL / "assets"
CONFIG = Path("~/.config/ai-workflow").expanduser()


SAMPLES = {"sky-team": "example", "pilot": "example-pilot"}
TRIGGERS = {"sky-team": "[wiki-watch], [slack-watch] or [approval]", "pilot": "[plane-watch] or [approval]"}


def setting(path, key):
    """Value of a non-secret KEY= line in a creds file, or ""."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    return next((l.partition("=")[2].strip().strip("'\"") for l in reversed(lines) if l.startswith(f"{key}=")), "")


def creds_path(pr):
    return CONFIG / "projects" / f"{pr['slug']}.creds"


def check_mode(pr):
    """The mode of a profile; stops when the profile lacks what that mode needs."""
    mode = pr.get("mode", "sky-team")
    if mode not in SAMPLES:
        sys.exit(f"unknown mode {mode}: use one of {', '.join(SAMPLES)}")
    src = pr.get("sources") or {}
    if mode == "sky-team":
        if not (src.get("wiki") or src.get("slack")):
            sys.exit("sky-team mode needs sources.wiki or sources.slack in the profile")
        if not src.get("plane"):
            return mode
    p = src.get("plane") or {}
    if not re.fullmatch(r"[\w-]+|<[^<>]+>", p.get("workspace", "")) or not re.fullmatch(r"\w+", p.get("project", "")):
        sys.exit("a Plane board needs sources.plane.workspace (slug) and sources.plane.project (the WID in WID-12)")
    return mode


def has_uat(pr):
    """Same integration and production branch = no UAT: merged is done."""
    return pr["branches"]["integration"] != pr["branches"]["production"]


def named_checks(pr):
    return [c for c in pr.get("ci_checks") or [] if not c.startswith("<")]


def plane_args(pr):
    p = pr["sources"]["plane"]
    done_on = "" if has_uat(pr) else " --done-on " + shlex.quote(f"{pr['repo']}:{pr['branches']['integration']}")
    return f"--workspace {shlex.quote(p['workspace'])} --project {p['project']}{done_on}"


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
    mode = pr.get("mode", "sky-team")
    repo_name = pr["repo"].split("/")[-1]
    repo_dir = f"{workroot}/{repo_name}"
    wt = f"{workroot}/{repo_name}-wt"
    src = pr.get("sources") or {}
    parts = []
    if mode == "sky-team" and src.get("wiki"):
        w = src["wiki"]
        parts.append(f"wiki collection `{w['collection']}` (authors: {', '.join(w.get('authors') or ['all'])}, every {w.get('every', '10m')})")
    if mode == "sky-team" and src.get("slack"):
        s = src["slack"]
        parts.append(f"Slack #{s.get('channel_name', s['channel'])} ({s.get('kinds', 'mention,broadcast,thread')}, every {s.get('every', '5m')})")
    if mode == "pilot":
        p = src["plane"]
        parts.append(f"Plane board `{p['workspace']}/{p['project']}` (every {p.get('every', '2m')})")
    if src.get("drive"):
        parts.append(f"Drive: {src['drive']}")
    creds = f"~/.config/ai-workflow/projects/{pr['slug']}.creds:~/.config/ai-workflow/credentials"
    db = pr.get("test_db") or {}
    dep = pr.get("deploy") or {}
    return {
        # flags for {{#flag}}...{{/flag}} blocks in the templates
        "uat": has_uat(pr), "no_uat": not has_uat(pr), "db": pr.get("test_db", {}) is not None,
        "person_merges": pr.get("merge") == "person", "agent_merges": pr.get("merge") != "person",
        "branch_path": " -> ".join(dict.fromkeys(f"`{b}`" for b in (pr["branches"]["integration"], pr["branches"]["production"]))),
        "mode": mode, "triggers": TRIGGERS[mode],
        "plane_project": (src.get("plane") or {}).get("project", ""),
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
    text = re.sub(r"\{\{#(\w+)\}\}(.*?)\{\{/\1\}\}", lambda m: m.group(2) if ctx[m.group(1)] else "", text, flags=re.S)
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
    lines.append(f"AIWF_MODE={pr.get('mode', 'sky-team')}")
    lines.append(f"SLACK_NOTIFY_CHANNEL={'' if channel.startswith('<') else channel}")
    lines += [f"{n}=" for n in dict.fromkeys(names) if n != "SLACK_NOTIFY_CHANNEL"]
    return "\n".join(lines) + "\n"


def wrappers(pr, ctx):
    """Hermes runs scripts from ~/.hermes/scripts without arguments: one tiny wrapper per job."""
    rw = SKILLS_ROOT / "request-watcher" / "scripts"
    na = SKILLS_ROOT / "notify-approve" / "scripts"
    head = f"#!/usr/bin/env bash\nexport AIWF_CREDS=\"{ctx['creds']}\"\n"
    creds = f"$HOME/.config/ai-workflow/projects/{pr['slug']}.creds"

    def only(mode):
        """The watcher runs only while its mode is active, so switching never touches cron."""
        return (f"mode=${{AIWF_MODE:-$(grep -E '^AIWF_MODE=' \"{creds}\" 2>/dev/null | tail -1 | cut -d= -f2)}}\n"
                f"[ \"${{mode:-sky-team}}\" = {mode} ] || exit 0\n")
    out, jobs = {}, []
    src = pr.get("sources") or {}
    if src.get("wiki"):
        w = src["wiki"]
        authors = " ".join(f"--author \"{a}\"" for a in w.get("authors") or [])
        out[f"{pr['slug']}-wiki-watch.sh"] = head + only("sky-team") + (
            f"exec python3 {rw}/outline_watch.py --collection \"{w['collection']}\" {authors} "
            f"--pane {pr['slug']}:0.0 --inbox {ctx['workdir']}/inbox \"$@\"\n")
        jobs.append((w.get("every", "10m"), f"{pr['slug']}-wiki-watch"))
    if src.get("slack"):
        s = src["slack"]
        out[f"{pr['slug']}-slack-watch.sh"] = head + only("sky-team") + (
            f"exec python3 {rw}/slack_watch.py --channel {s['channel']} --channel-name {s.get('channel_name', 'channel')} "
            f"--me \"{s.get('me', '')}\" --kinds {s.get('kinds', 'mention,broadcast,thread')} "
            f"--pane {pr['slug']}:0.0 --inbox {ctx['workdir']}/inbox \"$@\"\n")
        jobs.append((s.get("every", "5m"), f"{pr['slug']}-slack-watch"))
    if src.get("plane"):
        out[f"{pr['slug']}-plane-watch.sh"] = head + only("pilot") + (
            f"exec python3 {rw}/plane_watch.py {plane_args(pr)} "
            f"--pane {pr['slug']}:0.0 --inbox {ctx['workdir']}/inbox \"$@\"\n")
        jobs.append((src["plane"].get("every", "2m"), f"{pr['slug']}-plane-watch"))
    out[f"{pr['slug']}-approvals.sh"] = head + (
        f"exec python3 {na}/check_approvals.py --workdir {ctx['workdir']} "
        f"--approver \"{pr.get('approver_slack_id', '')}\" --pane {pr['slug']}:0.0 \"$@\"\n")
    jobs.append(("5m", f"{pr['slug']}-approvals"))
    return out, jobs


def jobs_dir(hermes_dir="~/.hermes/scripts"):
    d = Path(hermes_dir).expanduser()
    return d if d.parent.exists() else CONFIG / "jobs"


def flow_text(pr, ctx):
    return render(f"flow-{pr.get('mode', 'sky-team')}.md.tmpl", ctx).rstrip() + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile")
    ap.add_argument("--new", metavar="SLUG", help="write a profile skeleton to fill in")
    ap.add_argument("--mode", choices=list(SAMPLES), help="with --new (default sky-team)")
    ap.add_argument("--workroot", help="override the profile's workroot")
    ap.add_argument("--hermes-dir", default="~/.hermes/scripts")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="overwrite generated files (never the creds file)")
    a = ap.parse_args(argv)

    if a.new:
        dst = ASSETS / "profiles" / f"{a.new}.json"
        if dst.exists() and not a.force:
            sys.exit(f"{dst} exists")
        base = json.loads((ASSETS / "profiles" / f"{SAMPLES[a.mode or 'sky-team']}.json").read_text())
        base.update({"slug": a.new, "display": a.new, "repo": "<org>/<repo>", "rules": [],
                     "keys": [k for k in base["keys"] if "LITELLM" in k["name"] or k["name"] in ("GitHub", "PLANE_API_TOKEN")]})
        for k in base["keys"]:
            if "LITELLM" in k["name"]:
                k["store"] = f"projects/{a.new}.creds"
        base["test_db"] = {"container": f"{a.new}-pg", "image": "postgres:16", "port": 5450}
        dst.write_text(json.dumps(base, indent=2, ensure_ascii=False) + "\n")
        print(f"wrote {dst} - fill every <...> and the tests/deploy/rules, then run --profile {a.new} --dry-run")
        return 0
    if not a.profile:
        ap.error("give --profile or --new")
    if a.mode:
        ap.error("--mode goes with --new; an existing profile has its own \"mode\"")

    pr = load_profile(a.profile)
    mode = check_mode(pr)
    live = setting(creds_path(pr), "AIWF_MODE")
    if live and live != mode:
        sys.exit(f"{pr['slug']} runs in mode {live} but the profile says {mode}: use switch.py --profile {a.profile} --mode {mode}")
    workroot = os.path.expanduser(a.workroot or pr.get("workroot", "~/work"))
    ctx = context(pr, workroot)
    ctx["flow"] = flow_text(pr, ctx)
    plane = bool((pr.get("sources") or {}).get("plane"))
    wt = Path(ctx["workdir"])
    files = [
        (wt / "CLAUDE.md", render("workdir-CLAUDE.md.tmpl", ctx), 0o644),
        (wt / "common.md", render("common.md.tmpl", ctx), 0o644),
        (wt / ".claude" / "skills" / f"{pr['slug']}-flow" / "SKILL.md", render("project-flow-skill.md.tmpl", ctx), 0o644),
    ]
    if plane:
        files.append((wt / "board", "#!/usr/bin/env bash\n# Read and move this project's Plane cards (./board --help)\n"
                      f"exec python3 {SKILLS_ROOT}/request-watcher/scripts/plane_board.py {plane_args(pr)} "
                      f"--creds \"{ctx['creds']}\" --workdir {wt} \"$@\"\n", 0o755))
    na = f"{SKILLS_ROOT}/notify-approve/scripts"
    files.append((wt / "tell", "#!/usr/bin/env bash\n# Send the person a short message: ./tell [--level alert] \"WID-12: ...\"\n"
                  f"exec python3 {na}/notify.py --to auto --project {shlex.quote(ctx['display'])} --creds \"{ctx['creds']}\" \"$@\"\n", 0o755))
    if mode == "pilot" and ctx["person_merges"]:
        checks = "".join(f" --checks {shlex.quote(c)}" for c in named_checks(pr))
        files.append((wt / "ask-merge", "#!/usr/bin/env bash\n# Ask the person to merge a green PR: ./ask-merge WID-12 <PR url>\n"
                      f"exec python3 {na}/merge_button.py --repo {shlex.quote(pr['repo'])} --base {shlex.quote(ctx['integration'])}{checks} "
                      f"--project {shlex.quote(ctx['display'])} --creds \"{ctx['creds']}\" --workdir {wt} \"$@\"\n", 0o755))
    dirs = [wt / "inbox", wt / "approvals"]
    creds_file = creds_path(pr)
    hermes = jobs_dir(a.hermes_dir)
    has_hermes = hermes == Path(a.hermes_dir).expanduser()
    wraps, jobs = wrappers(pr, ctx)
    sessions = CONFIG / "sessions.conf"
    session_line = f"{pr['slug']}|{wt}|claude {{resume}}"

    tag = "would " if a.dry_run else ""
    for d in dirs:
        print(f"{tag}mkdir  {d}")
        if not a.dry_run:
            d.mkdir(parents=True, exist_ok=True)
    for path, text, perm in files:
        if path.exists() and not a.force:
            print(f"skip   {path} (exists; --force to overwrite)")
            continue
        print(f"{tag}write  {path}")
        if not a.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            path.chmod(perm)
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
    for name, text in wraps.items():
        path = hermes / name
        if path.exists() and not a.force:
            print(f"skip   {path} (exists)")
            continue
        print(f"{tag}write  {path}")
        if not a.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            path.chmod(0o755)

    print("\nNext, by hand (read each before running):")
    if not Path(ctx["repo_dir"]).exists():
        print(f"  gh repo clone {pr['repo']} {ctx['repo_dir']}")
    if ctx["db"]:
        print(f"  docker run -d --name {ctx['db_container']} -p {ctx['db_port']}:5432 -e POSTGRES_PASSWORD=<local-only> {ctx['db_image']}")
    print(f"  $EDITOR {creds_file}                      # fill the values")
    print(f"  bash {HERE}/check_prereqs.sh --creds {ctx['creds']}")
    if plane:
        print(f"  {wt}/board setup --name {shlex.quote(ctx['display'])}   # shows what it would create in Plane; then --apply")
        print(f"  git -C {ctx['repo_dir']} ls-remote --exit-code origin {ctx['integration']}   # this branch must exist")
        print(f"  AIWF_MODE=pilot bash {hermes}/{pr['slug']}-plane-watch.sh --dry-run")
    for name in wraps:
        if mode == "sky-team" and name.endswith(("wiki-watch.sh", "slack-watch.sh")):
            print(f"  bash {hermes / name} --init 2>/dev/null || true   # seed watcher state (first run prints nothing)")
    if not has_hermes:
        print("  # Hermes is not installed: run these from launchd/cron and send their output to notify.py")
    for every, job in jobs:
        print(f"  every {every}: bash {hermes}/{job}.sh" if not has_hermes else
              f"  hermes cron create \"every {every}\" --name {job} --script {job}.sh --no-agent --deliver telegram")
    print(f"  tmux new -s {pr['slug']} -c {wt}   # then: claude   (session-recovery keeps it alive after this)")
    print(f"  python3 {SKILLS_ROOT}/knowledge-base/scripts/kb_audit.py --workdir {wt} --repo {ctx['repo_dir']}")
    print(f"\nThen fill the TODO in {wt}/.claude/skills/{pr['slug']}-flow/SKILL.md and dry-run one small request.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
