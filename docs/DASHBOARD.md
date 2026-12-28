# Control page: set it up on your own Mac

A web page that shows what runs on a remote Mac (tmux sessions, terminals, Claude and other agents), lets you type into
a session, turn it on or off, and add a repo to the kit. Everyone runs their own copy on their own machine: it only sees
the account that started it, and uses that account's Claude login.

What each section does: [README, Control page](../README.md#control-page).

## What you need

| For | Needed |
|---|---|
| Machine, Screen, Sessions | `python3`, `tmux` (`brew install tmux`) and `git` on the remote Mac |
| Opening the page from your laptop | SSH access to the remote Mac |
| **Add repo**, resume Claude, Plane cards | also `claude` (signed in), `gh` (signed in) and your own Plane token |

No Python or npm packages to install.

## 1. Start it on the remote Mac

```bash
git clone https://github.com/Kyle8Bits/iconic_spark.git   # private: ask the owner for access first
cd iconic_spark
scripts/dashboard.sh
```

It prints a link like `http://127.0.0.1:8787/?key=...`. The page keeps running after you close the terminal.

## 2. Open it on your laptop

In a terminal **on your laptop**, with the same user and host you use for `ssh`:

```bash
ssh -N -L 8787:127.0.0.1:8787 <user>@<host>
```

It prints nothing and stays open; that is the tunnel. If your `ssh` command has `-p <port>` or `-i <key>`, add them here
too. Now open the link from step 1 in your laptop's browser.

If you only have a remote desktop, skip the tunnel and open the link in a browser on the remote Mac.

To avoid typing it each time, add this to `~/.ssh/config` on your laptop, then run `ssh -N mini`:

```
Host mini
  HostName <host>
  User <user>
  LocalForward 8787 127.0.0.1:8787
```

## 3. Optional: work from Plane cards

1. Sign in once on the remote Mac: `claude`, then `gh auth login`.
2. Create a token in Plane: Profile settings -> API tokens. Put it in `~/.config/ai-workflow/credentials` as
   `PLANE_API_TOKEN=<token>`, then `chmod 600 ~/.config/ai-workflow/credentials`. Do not paste it into a chat.
3. On the page: Screen -> **Add repo**. You see the full list of steps before anything is created.

How cards move, and the other mode: [`MODES.md`](MODES.md).

## Every day

| To | Run on the remote Mac |
|---|---|
| see the link again | `scripts/dashboard.sh` |
| close the page (sessions and agents go on) | `scripts/dashboard.sh stop` |
| update | `git pull`, then `scripts/dashboard.sh stop` and `scripts/dashboard.sh` |

The link changes at every start. The page does not start by itself after a reboot, and **Pick up cards** is off after
every start.

## Keep it safe

- Whoever has the link and can reach the port can type commands as you. Do not send the link to anyone and hide it in
  screenshots.
- The page listens on 127.0.0.1 only. Do not publish the port with a proxy or a public tunnel; use SSH.

## When something is wrong

| You see | Do |
|---|---|
| "This page needs its link" | the page was restarted: run `scripts/dashboard.sh` and open the new link |
| the browser cannot connect | check that the tunnel is still open, and that both port numbers in it match the link |
| `ssh`: "Address already in use" | an old tunnel is still open on your laptop; close it |
| "the page did not start" | run the command in the message to see why. Most often the port is taken, see below |
| "Not connected" in the corner of the page | the page program or the tunnel stopped |
| Sessions is empty or a button does nothing after an update | the old program still runs: stop and start it |

**Two people on one Mac** need different ports. The second one runs `AIWF_DASHBOARD_PORT=8788 scripts/dashboard.sh` and
uses 8788 in all places of the `ssh` command.

## For the owner, before sharing this repo

`.claude/skills/ai-workflow-setup/assets/profiles/` holds the profiles of registered projects: repo names, branches and
the Plane workspace. Everyone with access to this repo can read them, also in its history. Remove those that are not
theirs to see before the first push that others can read. Tokens are never in this repo; they stay in
`~/.config/ai-workflow` on each machine.
