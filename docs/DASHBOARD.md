# Control page

A web page that shows what runs on a machine (tmux sessions, terminals, Claude and other agents), lets you type into
a session, turn it on or off, and add a repo to the kit. New to the kit? Start with [`GETTING-STARTED.md`](GETTING-STARTED.md). Everyone runs their own copy on their own machine: it only sees
the account that started it, and uses that account's Claude login.

What each section does: [README, Control page](../README.md#control-page).

## What you need

| For | Needed |
|---|---|
| Machine, Screen, Sessions | `python3`, `tmux` (macOS: `brew install tmux`) and `git` on that machine |
| Opening the page from another computer | SSH access to the machine |
| **Add repo**, resume Claude, Plane cards | also `claude` (signed in), `gh` (signed in) and your own Plane token |

No Python or npm packages to install.

## 1. Start it on the machine where the agents run

```bash
git clone https://github.com/Kyle8Bits/iconic_spark.git
cd iconic_spark
scripts/dashboard.sh
```

It prints a link like `http://127.0.0.1:8787/?key=...`. The page keeps running after you close the terminal.

**To keep one address,** choose a password once. Then bookmark `http://127.0.0.1:8787` and sign in there:

```bash
scripts/dashboard.sh password
```

It is saved as `AIWF_DASHBOARD_PASSWORD` in `.env` of this folder, which only you can read and git ignores. Use one you
use nowhere else.

## 2. Open it

On the same machine, open the address in a browser; you are done. The rest of this part is for opening it from another
computer, called your laptop here.

In a terminal **on your laptop**, with the same user and host you use for `ssh`:

```bash
ssh -N -L 8787:127.0.0.1:8787 <user>@<host>
```

It prints nothing and stays open; that is the tunnel. If your `ssh` command has `-p <port>` or `-i <key>`, add them here
too. Now open the address from step 1 in your laptop's browser.

If you only have a remote desktop, skip the tunnel and open the link in a browser on the agent machine.

To avoid typing it each time, add this to `~/.ssh/config` on your laptop, then run `ssh -N mini`:

```
Host mini
  HostName <host>
  User <user>
  LocalForward 8787 127.0.0.1:8787
```

## 3. Add repos, Plane and Telegram

[`GETTING-STARTED.md`](GETTING-STARTED.md) goes on from here: the Plane token, **Add repo**, the ticket plugin, and Telegram
with its Merge button.

## Let other people watch a card

In a project's session, **Copy live link** under a card copies the address of a read-only page. It needs no sign-in, updates
every few seconds, and nothing can be typed or pressed there.

| Card is in | The page shows |
|---|---|
| Todo, In Queue, In Progress, UAT | the column and the live screen of the project's Claude session |
| PR | the same, and "Ask your Techlead to allow the merge on Telegram" |
| Escalation | "This ticket needs Techlead escalation" |
| Done | "This ticket is done and merged" |
| Cancel | "This ticket was cancelled" |

- **The screen is public to whoever has the link**, and they can pass it on. It can show code, file names, customer names and
  what you type. Values from the credentials files and texts that look like a key are replaced by `(hidden)`, but that
  cannot catch everything: do not show secrets in a session that people watch.
- The session has one screen for all its cards. While a card waits, the page shows the card that is worked on and says so.
- A link does not expire. **End link** closes it for good; a new copy has a new address.
- The control page must be running.

**Publish it.** These pages have their own port on 127.0.0.1: the port of the control page + 100, so 8887
(`AIWF_STATUS_PORT` changes it). Until you publish that port, a link opens only on the agent machine. Point an https tunnel
(Tailscale Funnel, Cloudflare Tunnel) at `http://127.0.0.1:8887` and put the public address in `.env` of this folder:

```
AIWF_STATUS_URL=https://<public address>
```

From then on every new card gets its link in a comment on Plane, within a minute of being created. Older cards get one when
they are in Todo or further. Everyone who can read the card has the link. Publish only this port, never 8787.

## Every day

| To | Run on the agent machine |
|---|---|
| see the address again | `scripts/dashboard.sh` |
| choose or change the password (signs every browser out) | `scripts/dashboard.sh password` |
| close the page (sessions and agents go on) | `scripts/dashboard.sh stop` |
| update | `git pull`, then `scripts/dashboard.sh stop` and `scripts/dashboard.sh` |

A browser stays signed in for 30 days, or until the next start. Without a password the link changes at every start. The page does not start by itself after a reboot, and **Pick up cards** is off after
every start.

To open a tmux session in your own terminal, copy the `tmux a -t <name>` line on its card in Screen or Sessions and run it
on the agent machine (after `ssh`). Leave it with Ctrl+B, then D; the session keeps running.

## Keep it safe

- Whoever has the password or the link and can reach the port can type commands as you. Do not send them to anyone and
  hide the link in screenshots.
- After 5 wrong passwords in a row nobody can try for a minute.
- On a shared machine, sign in only while your page runs: when it is closed, another account can take the port and show a
  copy of the sign-in page.
- The page listens on 127.0.0.1 only. Do not publish its port with a proxy or a public tunnel; use SSH. Only the port of the
  [live links](#let-other-people-watch-a-card) is made to be public.

## When something is wrong

| You see | Do |
|---|---|
| you forgot the password | choose a new one: `scripts/dashboard.sh password` |
| "This page needs its link" | no password is set, or it has fewer than 8 characters, and the page was restarted: run `scripts/dashboard.sh` and open the new link |
| the browser cannot connect | check that the tunnel is still open, and that both port numbers in it match the link |
| `ssh`: "Address already in use" | an old tunnel is still open on your laptop; close it |
| "the page did not start" | run the command in the message to see why. Most often the port is taken, see below |
| "Not connected" in the corner of the page | the page program or the tunnel stopped |
| Sessions is empty or a button does nothing after an update | the old program still runs: stop and start it |

**Two people on one machine** need different ports. The second one runs `AIWF_DASHBOARD_PORT=8788 scripts/dashboard.sh` and
uses 8788 in all places of the `ssh` command.

## For the owner, before sharing this repo

`.claude/skills/ai-workflow-setup/assets/profiles/` holds the profiles of registered projects: repo names, branches and
the Plane workspace. Everyone with access to this repo can read them, also in its history. Remove those that are not
theirs to see before the first push that others can read. Tokens are never in this repo; they stay in
`~/.config/ai-workflow` on each machine.
