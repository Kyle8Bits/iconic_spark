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

**To keep one address,** choose a password once. Then bookmark `http://127.0.0.1:8787` and sign in there:

```bash
scripts/dashboard.sh password
```

It is saved as `AIWF_DASHBOARD_PASSWORD` in `.env` of this folder, which only you can read and git ignores. Use one you
use nowhere else.

## 2. Open it on your laptop

In a terminal **on your laptop**, with the same user and host you use for `ssh`:

```bash
ssh -N -L 8787:127.0.0.1:8787 <user>@<host>
```

It prints nothing and stays open; that is the tunnel. If your `ssh` command has `-p <port>` or `-i <key>`, add them here
too. Now open the address from step 1 in your laptop's browser.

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

## 4. Optional: messages and a Merge button on Telegram

Once per Mac account, for all repos:

1. In Telegram, send `/newbot` to @BotFather and copy the token. Open your new bot, press **Start** and send it any message.
2. On the remote Mac, in a terminal, one line at a time (the token is not shown; do not paste it into a chat):

```bash
cd ~/.config/ai-workflow && touch credentials && chmod 600 credentials
read -s "T?Token: "
echo "TELEGRAM_BOT_TOKEN=$T" >> credentials
echo "url = https://api.telegram.org/bot$T/getUpdates?allowed_updates=%5B%22message%22%5D" | curl -s -K - | grep -o '"chat":{"id":[-0-9]*'
echo "TELEGRAM_CHAT_ID=<that number>" >> credentials; unset T
```

You get a message when Claude has a question, when a PR is green and when a card is Done. The PR message has a **Merge**
button if you chose to merge yourself. It works while the page runs, for that commit only, and never for a branch called main,
master, prod, production, release or live: those you merge on GitHub. Whoever holds your unlocked phone can press it.

Use your own bot. Two pages cannot listen to the same one.

## Every day

| To | Run on the remote Mac |
|---|---|
| see the address again | `scripts/dashboard.sh` |
| choose or change the password (signs every browser out) | `scripts/dashboard.sh password` |
| close the page (sessions and agents go on) | `scripts/dashboard.sh stop` |
| update | `git pull`, then `scripts/dashboard.sh stop` and `scripts/dashboard.sh` |

A browser stays signed in for 30 days, or until the next start. Without a password the link changes at every start. The page does not start by itself after a reboot, and **Pick up cards** is off after
every start.

To open a tmux session in your own terminal, copy the `tmux a -t <name>` line on its card in Screen or Sessions and run it
on the remote Mac (after `ssh`). Leave it with Ctrl+B, then D; the session keeps running.

## Keep it safe

- Whoever has the password or the link and can reach the port can type commands as you. Do not send them to anyone and
  hide the link in screenshots.
- After 5 wrong passwords in a row nobody can try for a minute.
- On a shared Mac, sign in only while your page runs: when it is closed, another account can take the port and show a
  copy of the sign-in page.
- The page listens on 127.0.0.1 only. Do not publish the port with a proxy or a public tunnel; use SSH.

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

**Two people on one Mac** need different ports. The second one runs `AIWF_DASHBOARD_PORT=8788 scripts/dashboard.sh` and
uses 8788 in all places of the `ssh` command.

## For the owner, before sharing this repo

`.claude/skills/ai-workflow-setup/assets/profiles/` holds the profiles of registered projects: repo names, branches and
the Plane workspace. Everyone with access to this repo can read them, also in its history. Remove those that are not
theirs to see before the first push that others can read. Tokens are never in this repo; they stay in
`~/.config/ai-workflow` on each machine.
