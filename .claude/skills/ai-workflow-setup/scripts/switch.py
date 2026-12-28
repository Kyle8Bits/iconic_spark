#!/usr/bin/env python3
"""The two switches of a project. They are independent: each command changes only its own.

  switch.py --profile acme                          show both
  switch.py --profile acme --mode pilot             where work comes from: sky-team (wiki/Slack) | pilot (Plane)
  switch.py --profile acme --auth subscription      how agents reach the model: litellm (API) | subscription
  switch.py --profile acme --mode sky-team --keep-pending

Checks that the target is ready first; when it is not, says what is missing and changes nothing.
--mode     sets AIWF_MODE in the project creds file and "mode" in the profile, and swaps the flow part
           of the project flow skill. The part that goes out is kept in flow.<mode>.md beside it and
           comes back, with your edits, at the next switch. Cron jobs stay as they are: a watcher whose
           mode is not active does nothing.
           To sky-team: wiki/Slack changes made meanwhile are marked as seen, so they do not arrive as
           a flood of new work; --keep-pending hands them over instead.
--auth     sets AIWF_AUTH in the project creds file. Agents already running keep what they started with.
           The orchestrator session always uses the Claude login of the machine.
Exit codes: 0 done, 1 not ready (nothing changed), 2 wrong use.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scaffold_project as sp  # noqa: E402

GATEWAY = ["AIWF_LITELLM_URL", "AIWF_LITELLM_KEY", "AIWF_OPUS_MODEL", "AIWF_SONNET_MODEL"]


def put(path, key, value):
    """Set one KEY= line and leave every other line as it is."""
    lines = [l for l in path.read_text(encoding="utf-8").splitlines() if not l.startswith(f"{key}=")]
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join([*lines, f"{key}={value}"]) + "\n")
    tmp.replace(path)


def auth_of(creds):
    """(value, where it comes from), looked up the way run_worker.sh does."""
    if os.environ.get("AIWF_AUTH"):
        return os.environ["AIWF_AUTH"], "environment"
    for f, where in ((creds, "project"), (sp.CONFIG / "credentials", "shared credentials")):
        if sp.setting(f, "AIWF_AUTH"):
            return sp.setting(f, "AIWF_AUTH"), where
    return "litellm", "default"


def auth_problem(auth, creds):
    if auth == "subscription":
        try:
            ok = subprocess.run(["claude", "auth", "status"], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0
        except OSError:
            ok = False
        return None if ok else "Claude is not logged in on this machine: run `claude auth login`"
    missing = [k for k in GATEWAY if not (os.environ.get(k) or sp.setting(creds, k) or sp.setting(sp.CONFIG / "credentials", k))]
    return f"missing {', '.join(missing)} (references/keys-and-access.md)" if missing else None


def profile_path(ref):
    p = Path(ref).expanduser()
    return p if p.exists() else sp.ASSETS / "profiles" / f"{ref}.json"


def swap_flow(skill, old, new, old_mode, new_mode):
    """Replace the flow part and the lines that name the mode; everything else in the skill stays."""
    text = skill.read_text(encoding="utf-8")
    first = {m: (sp.ASSETS / f"flow-{m}.md.tmpl").read_text(encoding="utf-8").splitlines()[0] for m in sp.SAMPLES}
    start, end = text.find("\n" + first[old_mode] + "\n"), text.find("\n## Project rules")
    if start < 0 or end < start:
        return None, None
    saved = skill.with_name(f"flow.{new_mode}.md")
    part = saved.read_text(encoding="utf-8") if saved.exists() else new["flow"]
    out = text[:start + 1] + part.rstrip() + "\n" + text[end:]
    out = re.sub(r"(?m)^\| Mode \|.*$", lambda _: f"| Mode | {new_mode} |", out, count=1)
    out = re.sub(r"(?m)^\| Sources \|.*$", lambda _: f"| Sources | {new['sources']} |", out, count=1)
    return out.replace(old["triggers"], new["triggers"], 1), text[start + 1:end].rstrip() + "\n"


def switch_mode(a, pr, creds, now):
    new_pr, old_pr = {**pr, "mode": a.mode}, {**pr, "mode": now}
    sp.check_mode(new_pr)  # exits when the profile lacks the source or the UAT branch
    workroot = os.path.expanduser(a.workroot or pr.get("workroot", "~/work"))
    old, new = sp.context(old_pr, workroot), sp.context(new_pr, workroot)
    new["flow"] = sp.flow_text(new_pr, new)
    wt, jobs = Path(new["workdir"]), sp.jobs_dir(a.hermes_dir)
    watchers = [n for n in sp.wrappers(new_pr, new)[0]
                if n.endswith("plane-watch.sh" if a.mode == "pilot" else ("wiki-watch.sh", "slack-watch.sh"))]
    absent = [str(jobs / n) for n in watchers if not (jobs / n).exists()]
    if a.mode == "pilot" and not (wt / "board").exists():
        absent.append(str(wt / "board"))
    if absent:
        print(f"not ready, missing: {', '.join(absent)}\nrun scaffold_project.py --profile {a.profile} "
              "(it keeps existing files) and the commands it prints", file=sys.stderr)
        return 1
    skill = wt / ".claude" / "skills" / f"{pr['slug']}-flow" / "SKILL.md"
    text, outgoing = swap_flow(skill, old, new, now, a.mode) if skill.exists() else (None, None)
    if not text:
        print(f"not ready: cannot find the {now} flow between its first heading and '## Project rules' in {skill}", file=sys.stderr)
        return 1
    if a.mode == "pilot":
        r = subprocess.run([str(wt / "board"), "check"], capture_output=True, text=True)
        if r.returncode:
            print(f"not ready, the Plane board:\n{(r.stdout + r.stderr).strip()}\nrun {wt}/board setup", file=sys.stderr)
            return 1
    elif not a.keep_pending:
        for n in watchers:  # the mode is still off, so name it for this one run
            r = subprocess.run(["bash", str(jobs / n), "--init"], capture_output=True, text=True,
                               env={**os.environ, "AIWF_MODE": a.mode})
            if r.returncode:
                print(f"not ready, {n} --init failed:\n{(r.stdout + r.stderr).strip()}", file=sys.stderr)
                return 1

    skill.with_name(f"flow.{now}.md").write_text(outgoing, encoding="utf-8")
    skill.write_text(text, encoding="utf-8")
    prof = profile_path(a.profile)
    raw = prof.read_text(encoding="utf-8")
    if '"mode"' in raw:
        raw = re.sub(r'"mode":\s*"[^"]*"', f'"mode": "{a.mode}"', raw, count=1)
    else:
        raw = raw.replace("{", '{\n  "mode": "%s",' % a.mode, 1)
    prof.write_text(raw, encoding="utf-8")
    put(creds, "AIWF_MODE", a.mode)  # last: this line is what turns the watchers over
    print(f"mode: {now} -> {a.mode}")
    print(f"Tell the orchestrator (tmux {pr['slug']}): \"Đã chuyển sang mode {a.mode}, đọc lại skill {pr['slug']}-flow.\"")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--mode", choices=list(sp.SAMPLES))
    ap.add_argument("--auth", choices=["litellm", "subscription"])
    ap.add_argument("--keep-pending", action="store_true", help="with --mode sky-team")
    ap.add_argument("--workroot", help="override the profile's workroot")
    ap.add_argument("--hermes-dir", default="~/.hermes/scripts")
    a = ap.parse_args(argv)
    if a.mode and a.auth:
        ap.error("one switch at a time: they do not depend on each other")
    if a.keep_pending and a.mode != "sky-team":
        ap.error("--keep-pending goes with --mode sky-team")
    pr = sp.load_profile(a.profile)
    creds = sp.creds_path(pr)
    if not creds.is_file():
        print(f"no {creds}: scaffold the project first", file=sys.stderr)
        return 1
    now = sp.setting(creds, "AIWF_MODE") or "sky-team"
    auth, where = auth_of(creds)
    if a.mode and a.mode != now:
        return switch_mode(a, pr, creds, now)
    if a.auth:
        why = auth_problem(a.auth, creds)
        if why:
            print(f"not ready: {why}", file=sys.stderr)
            return 1
        put(creds, "AIWF_AUTH", a.auth)
        print(f"auth: {auth} -> {a.auth} (from the next agent on)")
        if where == "environment" and auth != a.auth:
            print("warning: AIWF_AUTH in this shell's environment still wins; unset it", file=sys.stderr)
        return 0
    print(f"mode: {now}\nauth: {auth} ({where})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
