#!/usr/bin/env python3
"""Type one prompt into a Claude Code session that runs in tmux, and check it was taken.

  tmux_prompt.py <pane> "<prompt>"          e.g. tmux_prompt.py example:0.0 "BA updated page X, run the flow"
  tmux_prompt.py <pane> --file prompt.txt
  tmux_prompt.py <pane> --check             only report whether the pane is ready

Exit codes: 0 sent (or ready), 2 no such pane/session, 3 pane is a plain shell (Claude Code not running).

Why the care: capture-pane shows Claude Code's greyed "suggested next prompt" like real text, and a
pane left in copy mode swallows keys. So: leave copy mode, type literally, press Enter, look again,
press Enter once more if the text is still sitting in the input box.
"""
import argparse
import shutil
import subprocess
import sys
import time

SHELLS = {"zsh", "bash", "sh", "fish", "-zsh", "-bash", "login"}


def tmux_bin():
    return shutil.which("tmux") or "/opt/homebrew/bin/tmux"


def run(*args):
    return subprocess.run([tmux_bin(), *args], capture_output=True, text=True)


def pane_state(pane):
    """(code, reason): 0 ready, 2 missing, 3 shell."""
    # display-message falls back to the current pane for an unknown target, so check the session first
    if run("has-session", "-t", "=" + pane.split(":")[0]).returncode != 0:
        return 2, f"tmux session of {pane} does not exist"
    r = run("display-message", "-p", "-t", pane, "#{pane_current_command}|#{pane_in_mode}")
    cmd, in_mode = (r.stdout.strip().split("|") + ["0"])[:2]
    if r.returncode != 0 or not cmd:
        return 2, f"tmux pane {pane} does not exist"
    if cmd in SHELLS:
        return 3, f"tmux pane {pane} is a shell ({cmd}); Claude Code is not running there"
    if in_mode == "1":
        run("send-keys", "-t", pane, "-X", "cancel")
    return 0, "ready"


def send(pane, text):
    text = " ".join(text.split())          # one line: a newline would submit half the prompt
    run("send-keys", "-t", pane, "-l", text)
    time.sleep(1)
    run("send-keys", "-t", pane, "Enter")
    time.sleep(4)
    tail = run("capture-pane", "-p", "-t", pane, "-S", "-8").stdout
    if ("❯ " + text[:30]) in tail:          # still in the input box -> Enter once more
        run("send-keys", "-t", pane, "Enter")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pane")
    ap.add_argument("prompt", nargs="?")
    ap.add_argument("--file")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    code, reason = pane_state(a.pane)
    if code or a.check:
        print(reason, file=sys.stderr if code else sys.stdout)
        return code
    text = open(a.file, encoding="utf-8").read() if a.file else a.prompt
    if not text:
        ap.error("give a prompt or --file")
    send(a.pane, text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
