---
name: session-recovery
description: Bring the orchestrator tmux sessions back after a reboot or crash - recreate each project's tmux session, reopen the same Claude Code conversation, notify Telegram/Slack - and run the same check every 5 minutes from a LaunchAgent (or systemd timer). Use this when setting up an always-on agent host, when sessions were lost after a restart, when the watcher reports "pane missing / Claude Code not running", or someone says "reboot là recover lại", "tmux mất hết sau khi restart", "tự dựng lại session".
---

# Session recovery

The orchestrator lives in tmux, and tmux does not survive a reboot. Claude Code keeps every
conversation on disk, so recovery is: recreate the session in the right folder and run
`claude --resume <id>` with the id it noted while the session was healthy.

It deliberately does not resume work on its own. After a crash the last step may have been a push,
a merge or a deploy; replaying blindly could do it twice. Recovery brings the session back and says
so; a person (or the next watcher prompt) says "tiếp tục" after a look.

## Pieces

| File | Role |
|---|---|
| `~/.config/ai-workflow/sessions.conf` | one line per project: `name|workdir|command[|config_dir]` |
| `scripts/sessions_up.sh` | creates missing sessions, restarts Claude Code where the pane fell back to a shell, notifies |
| `scripts/install_launchagent.sh` | macOS: runs `sessions_up.sh` at login and every 5 minutes |
| `assets/sessions.conf.example` | sample config |

`sessions.conf` (`name|workdir|command[|config_dir]`):
```
example|~/work/widget-wt|claude {resume}
other|~/work/other-repo-wt|cla_ext --here {resume}|~/.claude-ext
```
While a session is healthy, every run remembers which conversation it holds: Claude Code writes
`<config_dir>/sessions/<pid>.json` with the `sessionId` of the running process. On recovery
`{resume}` becomes `--resume <that id>`, so the right conversation comes back even when other
Claude sessions share the folder; with no id yet it falls back to `--continue`. `config_dir` is the
`CLAUDE_CONFIG_DIR` the launcher uses (default `~/.claude`). The command is typed into an
interactive shell, so a launcher function that picks the account works; it must not open its own
tmux session (hence `--here` above) and must pass `--resume` / `--continue` through to `claude`.
The scaffold appends the line for a new project.

## Set up

```bash
scripts/sessions_up.sh --dry-run          # what it would do now
scripts/sessions_up.sh                    # do it once by hand
scripts/install_launchagent.sh            # shows the plist it will install
scripts/install_launchagent.sh --apply    # install + load (gui domain)
```

The job must run in the GUI login session (a LaunchAgent, not a LaunchDaemon): that is where the
login keychain is unlocked, so `gh`, git and keychain tokens work in the sessions it creates.

macOS privacy blocks launchd jobs from reading `~/Documents`, `~/Desktop` and `~/Downloads`
("Operation not permitted"). So: keep the kit outside them (`~/.config/ai-workflow/kit`, a copy or
clone of this repo; `--apply` refuses to install from inside them), and the job runs through
`/usr/bin/osascript` so that sessions it creates after a reboot can still open repos in
`~/Documents`. `--apply` checks this and prints the one System Settings switch a person must turn
on if it is missing.

For the host to come back unattended after a power cut, also (once, by an admin):
- System Settings -> Users & Groups -> automatic login for the agent user
- `sudo pmset -a autorestart 1` (restart after power failure)
- Tailscale set to start at login

On Linux use a `systemd --user` service + timer running the same script, and `loginctl enable-linger`.

## What it reports

- Nothing when every session is up and running Claude Code.
- `recovered: example (new session), example (claude restarted)` via `notify-approve/scripts/notify.py`
  when it had to act (channels from `AIWF_NOTIFY_TO`, default `telegram,slack`; set at install time:
  `AIWF_NOTIFY_TO=telegram install_launchagent.sh --apply`).
- An alert when a workdir is missing or the session dies again right after starting, so a broken
  launcher does not loop silently every 5 minutes.
