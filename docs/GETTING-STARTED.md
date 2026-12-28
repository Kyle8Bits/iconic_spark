# Getting started

From nothing installed to a first card that Claude turns into a pull request. Plan about half an hour. Do parts 1 to 5 in order;
part 6 (Telegram) is optional.

## How it works

You write a ticket on a Plane board. A machine of yours picks it up, Claude writes and tests the code there, and you
get a pull request to merge.

```
you                         Plane                 the agent machine                  GitHub
ticket (plugin) ────────▶ Backlog
you say "go"    ────────▶ Todo      ──watcher──▶ In Queue
                                                 orchestrator Claude, in tmux
                                                 └─ headless agents write code
                          In Progress ◀──────────┘  review, tests
                          PR          ◀───────────  pull request ─────────────────▶ CI
you merge       ──────────────────────────────────────────────────────────────────▶ merged
                          Done        ◀───────────  checks the deploy, closes the card
```

| Word | Meaning |
|---|---|
| Agent machine | the computer where the agents run. Your own is fine, and so is any other one you can reach with SSH |
| Control page | the web page of this kit, served by the agent machine: see and steer everything, add repos |
| Watcher | looks at the board every 2 minutes and hands over one card at a time. Uses no model tokens |
| Orchestrator | the Claude Code session of one repo, in tmux. It plans, reviews, opens the PR and talks to you |
| Agent | a Claude process in the background that the orchestrator starts to write the code of one card |

## 1. Accounts

| Account | You need |
|---|---|
| GitHub | write access to the repo the agents will work on |
| Claude | a plan that includes Claude Code. Agents and orchestrator share its usage limit |
| Plane | a workspace at [app.plane.so](https://app.plane.so) where you may create projects. One workspace is enough: each repo becomes one project |
| Telegram | optional |

**Plane token.** In Plane open Profile Settings → Personal Access Tokens and create one. Copy it at once; it is shown only
once. Make one per machine, so that you can delete one without stopping the others.

## 2. Set up the machine

**Which machine?** macOS or Linux. The simplest is the computer you work on: then skip everything about SSH below. Agents work
only while it is on and awake, so for work that goes on without you, use one that stays on.

Install these first:

- `git`, `python3`, `tmux` and [`gh`](https://cli.github.com). On macOS: `brew install tmux gh` ([brew.sh](https://brew.sh)).
  On Linux use your package manager.
- [Claude Code](https://code.claude.com/docs/en/setup)

Then in a terminal on that machine:

```bash
gh auth login
claude                  # sign in, then leave with /exit
git clone https://github.com/Kyle8Bits/iconic_spark.git
cd iconic_spark
```

Save the Plane token. Run these one at a time; the second waits for you to paste it and shows nothing:

```bash
mkdir -p ~/.config/ai-workflow && touch ~/.config/ai-workflow/credentials && chmod 600 ~/.config/ai-workflow/credentials
printf 'Plane token: '; read -rs T; echo
echo "PLANE_API_TOKEN=$T" >> ~/.config/ai-workflow/credentials; unset T
```

Install the skills the agents use, and check the machine:

```bash
AIWF_MODE=pilot AIWF_AUTH=subscription bash scripts/bootstrap.sh
```

These must say `ok` or `SET`: `claude`, `tmux`, `git`, `gh`, `python3`, `claude login`, `gh auth`, `PLANE_API_TOKEN`. The rest,
such as Slack, `render-api-key` and `launchagent`, may be missing for this guide.

## 3. Open the control page

```bash
scripts/dashboard.sh password    # choose a password, at least 8 characters
scripts/dashboard.sh             # start the page
```

Open `http://127.0.0.1:8787` in your browser and sign in.

**Only if the agents run on another machine:** that address works on the agent machine itself. To open it from your computer,
run this on **your computer** first and leave it open. It prints nothing:

```bash
ssh -N -L 8787:127.0.0.1:8787 <user>@<agent machine>
```

More about the page, and two people on one machine:
[`DASHBOARD.md`](DASHBOARD.md).

## 4. Add your repo

**Screen → Add repo.** Fill in the form, press **Check and preview**, read the list, then **Create all of this**.

| Field | Enter |
|---|---|
| GitHub repo | `org/repo` or its link |
| Name | how it is called on the page and on Plane |
| Card key | short prefix of the cards: `WID` gives WID-1, WID-2 |
| Plane workspace | the `slug` in `app.plane.so/slug` |
| Branch agents work from | the branch pull requests go into, for example `dev`. It must exist |
| Production branch | leave empty if merged means done. Filled in, the board gets a **UAT** column between PR and Done |
| Pull requests are merged by | **Me** is the safe start. **The agent** merges by itself once CI is green |
| Agents use | **Claude subscription** unless your team runs a LiteLLM gateway, see [Modes](#modes-and-other-choices) |

It clones the repo to `~/work/<repo>`, makes the work folder `~/work/<repo>-wt`, and creates the Plane project with its
columns, labels and one sample card. Leave the sample in Backlog: Plane hides the columns of a project without cards.

**Then, once per repo:**

1. On its card in **Screen** press **Start new**. If Claude asks whether you trust the folder, say yes.
2. Tell it: *"Complete the TODO in the flow skill."* It reads the repo and fills in how to build, test and check it. Answer
   its questions. Until this is done the page says that setup is not finished.
3. Turn on **Pick up cards**.

## 5. Write tickets with the plugin

Install the `plane-ticket` plugin from
[plane-prismatic-tour](https://github.com/Kyle8Bits/plane-prismatic-tour) in the Claude Code **you** talk to, on the
computer you work on. It writes tickets that an agent can work from. The agents themselves do not need it.

```
/plugin marketplace add Kyle8Bits/plane-prismatic-tour
/plugin install plane-ticket@plane-prismatic-tour
```

It asks for the workspace slug and a Plane token. Then leave with `/exit`, open Claude again in your own clone of the repo and
say *"connect this repo to Plane, project WID"*. That writes `.plane.json`; commit it, and nobody has to do this again for that
repo. It holds no secret.

| Say | Result |
|---|---|
| "write a ticket: Save does nothing when the email is empty" | a ticket in **Backlog**. You read it, then drag it to **Todo** |
| "move WID-4 to Todo" | agents may start on WID-4 |
| "write a ticket for ... and start right away" | goes straight to **Todo**; nobody reads it before the agent does |

**Todo means go.** The agent sees only the ticket, not your conversation, so what is not written there is not known. You can
also write cards by hand on the board.

To update the plugin: `/plugin marketplace update plane-prismatic-tour`, then
`/plugin update plane-ticket@plane-prismatic-tour`, then start a new session.

### Your first card

Take something small. After you move it to Todo:

1. Within about 2 minutes it is **In Queue**, then **In Progress**. The next card waits until this one has left PR.
2. If something is unclear it goes to **Escalation** with a question in a comment. Answer in a comment and move the card back to Todo.
3. When the code is reviewed, tested and CI is green, it is in **PR**. Read the pull request. For changes, comment on it and
   tell the session, or just type what you want in the session.
4. Merge it. The session checks the deploy and moves the card to **Done** (with a UAT column: to **UAT** first).

## 6. Optional: Telegram

You get a message when Claude has a question, when a pull request is ready and when a card is done. The message about the pull
request has a **Merge** button. Do this once per agent machine; it then works for all your repos.

1. In Telegram, send `/newbot` to **@BotFather** and copy the token it gives you.
2. Open your new bot, press **Start** and send it any message. Otherwise it may not write to you.
3. On the agent machine, in a terminal, one line at a time. Do not paste the token into a chat with Claude:

```bash
cd ~/.config/ai-workflow
printf 'Bot token: '; read -rs T; echo
echo "TELEGRAM_BOT_TOKEN=$T" >> credentials
echo "url = https://api.telegram.org/bot$T/getUpdates?allowed_updates=%5B%22message%22%5D" | curl -s -K - | grep -o '"chat":{"id":[-0-9]*'
echo "TELEGRAM_CHAT_ID=<the number it printed>" >> credentials; unset T
```

4. Test it: `~/work/<repo>-wt/tell "hello"`.

About the **Merge** button:

- You get it if pull requests are merged by **Me**. It works while the control page runs.
- It merges only the commit the message was about, and only while CI is green. After a new commit you get a new message.
- **Chưa** means "not yet": nothing is merged, and Claude waits for your comments.
- Branches called main, master, prod, production, release or live never get a button. Merge those on GitHub.
- Anyone holding your unlocked phone can press it. Use your own bot: two control pages cannot share one.

## Modes and other choices

**Mode: where work comes from.**

| Mode | Work comes from | Set up with |
|---|---|---|
| `pilot` | a Plane board. This guide | **Add repo** on the control page |
| `sky-team` | wiki pages, their comments, and Slack | [`AI-SETUP.md`](AI-SETUP.md): Claude does it with you |

**Auth: how agents reach the model.** Separate from the mode; any combination works.

| Auth | Agents use | Good when |
|---|---|---|
| `subscription` | the Claude login of the agent machine | one person or a small team. Nothing more to set up |
| `litellm` | an API key through your LiteLLM gateway | you want a budget per project and a limit of its own |

Change it on the page under **Model**. It applies from the next agent on. The orchestrator always uses the Claude login.
To change the mode later: [`MODES.md`](MODES.md).

**With or without UAT.** Leave the production branch empty and a merged card is Done. Fill it in and a merged card waits in
**UAT** for testing; a release to production then needs a person's approval.

**Who moves a card where**

| Column | Meaning | Moved there by |
|---|---|---|
| Backlog | draft, agents ignore it | you, or the plugin |
| Todo | go | you, or the plugin when you say so |
| In Queue | waiting for its turn | watcher |
| In Progress | being built | orchestrator |
| PR | waiting for CI and the merge | orchestrator |
| UAT | merged, to be tested (only with a production branch) | orchestrator |
| Escalation | needs your answer | orchestrator |
| Done | finished | orchestrator |
| Cancel | dropped; work on it stops | you |

## Every day

- After a restart of the page or of the machine: `scripts/dashboard.sh`, **Resume** the session of your repo, turn on **Pick up cards**.
  It is off after every start, so nothing begins to use tokens by surprise.
- A lime card on **Screen** waits for your answer.
- Turning a session off does not lose the conversation: **Resume** brings it back. An agent in the background goes on, but
  nobody reviews its work until you resume.
- Update the kit: `git pull`, run the `bootstrap.sh` line of part 2 again, then `scripts/dashboard.sh stop` and
  `scripts/dashboard.sh`.

## When something is wrong

| You see | Do |
|---|---|
| A card stays in Todo | the control page must run, the session must be on and **Pick up cards** must be on. **Check now** looks at once |
| A card stays In Queue | another card is still In Progress or in PR |
| Plane shows no columns | the project has no card. In `~/work/<repo>-wt` run `./board setup --apply`; it puts the sample card back |
| "you need write access" in Add repo | `gh auth status` shows which GitHub account is used |
| Plane answers 401 or 403 | the token is wrong, or its owner is not a member of the project |
| No Telegram message | run `~/work/<repo>-wt/tell "test"` and read what it says |
| The Merge button does nothing | the control page is not running. Merging on GitHub always works; the session notices it |
| The browser cannot connect, or the page asks for a link | [`DASHBOARD.md`](DASHBOARD.md#when-something-is-wrong) |

## Keep it safe

- Tokens live in `~/.config/ai-workflow/credentials` on the agent machine, readable only by you. Never paste one into a chat,
  a ticket or a commit.
- Whoever can open the control page can type commands as you. Reach it through SSH only; do not publish the port.
- **Add repo** writes a profile with the repo name, branches and Plane workspace to
  `.claude/skills/ai-workflow-setup/assets/profiles/`. It holds no secret, but do not push it to a public repo if the
  project is private.
