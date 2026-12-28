# iconic_spark · AI agent pipeline

[![ci](https://github.com/Kyle8Bits/iconic_spark/actions/workflows/ci.yml/badge.svg)](https://github.com/Kyle8Bits/iconic_spark/actions/workflows/ci.yml)

A workflow for working with AI agents: take in requests, let agents code / test / review, run CI/CD, approve and deploy.
The repo holds diagrams, sample profiles and a set of **skills with scripts**. With it, **the AI sets up the workflow for
a new project by itself**; people only enter keys, grant access and approve.

## Start here

**[`docs/GETTING-STARTED.md`](docs/GETTING-STARTED.md)**: set up a machine (your own computer is fine), connect GitHub and Plane (Telegram optional), add your
repo on the control page, and write the first ticket with the
[`plane-ticket` plugin](https://github.com/Kyle8Bits/plane-prismatic-tour).

| Guide | For |
|---|---|
| [`docs/GETTING-STARTED.md`](docs/GETTING-STARTED.md) | people who want to use it, with a Plane board |
| [`docs/DASHBOARD.md`](docs/DASHBOARD.md) | the control page in detail |
| [`docs/MODES.md`](docs/MODES.md) | changing where work comes from and how agents reach the model |
| [`docs/AI-SETUP.md`](docs/AI-SETUP.md) | Claude, when it sets up a project with wiki or Slack |

## Let the AI set it up

Open Claude Code on the machine that runs the agents (inside tmux) and paste:

```
Set up the AI workflow for project <name> (repo <org/repo>), mode <sky-team / pilot>, source of work <wiki / Slack / Plane>.
Follow docs/AI-SETUP.md in the repo Kyle8Bits/iconic_spark.
```

The AI clones the kit, runs `scripts/bootstrap.sh` (installs the skills, checks the machine), reads the target repo to
write a profile (`detect_repo.py`), scaffolds, registers the watcher, opens the session, checks everything and tries one
request up to UAT. Details: [`docs/AI-SETUP.md`](docs/AI-SETUP.md).

| The AI does | A person does |
|---|---|
| clone, install skills, check the machine | enter key values (hidden keychain prompt or an editor); the AI never sees them |
| read the target repo → write the profile (CI, tests, Node, deploy, DB, branches) | create tokens on the sites (Slack app, Outline, Render, Vercel, Google SA, LiteLLM key from the admin) |
| scaffold folders, flow skill, creds file (key names only), cron, tmux | grant access: GitHub org, wiki collection, invite the bot to the channel |
| verify (`kb_audit`, `check_prereqs`, test message) | one-time machine admin: automatic login, restart after a power failure |
| try one request up to UAT, report | answer business questions, **approve every PROD release** |

## Two modes

| Mode | Work comes from | Follow it on |
|---|---|---|
| `sky-team` (default, the original) | wiki pages and comments, Slack | the wiki result page, Telegram / Slack |
| `pilot` | Plane cards a person moved to **Todo** | the card's column and comments |

Mode `pilot`: `Backlog → Todo → In Queue → In Progress → PR → UAT → Done`, plus `Escalation` (waiting for an answer
from a person) and `Cancel`. The watcher queues cards from Todo and hands them over one at a time; the orchestrator
moves them through the remaining columns. Branch `uat` = Done + UAT, branch `main` = Done. Every code repo is one project
in one shared workspace. A project may also run without UAT. Choose the mode with `"mode"` in the profile.

How agents reach the model (`litellm` = API, `subscription` = Claude plan) is a **separate** switch that does not depend on
the mode. Change either with `switch.py`: how-to in [`docs/MODES.md`](docs/MODES.md), rules in
[`docs/specs/modes.md`](docs/specs/modes.md). The diagrams below show mode `sky-team`.

## Control page

```bash
scripts/dashboard.sh           # start it in the background and print the address
scripts/dashboard.sh password  # once: choose a password, then the address stays the same
scripts/dashboard.sh stop
```

| Section | Shows and does |
|---|---|
| Machine | CPU, memory, disk and the heaviest tasks (read-only) |
| Screen | what waits for your answer on top; below it every other tmux session of this account, 4 to a page (search, and filters: only those running a coding agent such as Claude or Codex, or only repos on the kit). Each is a card with a live preview; open it for the full screen and to type into it, turn it off or on |
| Screen, a repo | also its Plane cards, its agents, the switch to pick up cards, resume or start Claude. **Add repo** sets up a new one (mode `pilot`) |
| Sessions | every tmux session and other open terminal of this account, with its memory and run time, 6 to a page, sorted by memory or by how long it is open, with search and filters (on, off, SSH); totals on top. **Stop** turns a tmux session off (another terminal closes for good); one that is off can be turned on again or, with **Delete**, leave the list |
| Model | per repo: Claude subscription or LiteLLM, with address, key and model names. A saved key is never shown again |
| Working Source | the active mode of each repo; change it with `switch.py` |

It runs the watcher every 2 minutes for the repos you tick, so they need no cron job; the ticks are cleared when the
page program restarts. It uses no model tokens, and closing it stops no session or agent.

It listens on 127.0.0.1 only and the link holds a key, because whoever opens the page can type into your sessions: do not
share the link. From another computer: `ssh -N -L 8787:127.0.0.1:8787 <user>@<host>`, then open the link there.

Step by step: [`docs/DASHBOARD.md`](docs/DASHBOARD.md).

## Diagrams

**1. Overview by zone** (orange = main component, white = supporting but not optional)

![Overview](docs/diagrams/agent-workflow-01-overview.png)

**2. One request from start to finish** (lane = role, time runs from top to bottom)

![Detailed flow](docs/diagrams/agent-workflow-02-flow.png)

## Projects

Registered: `ghsisa-ifm` (mode `pilot`, no UAT, merged into `dev` is Done). The sample profiles `example.json` (sky-team)
and `example-pilot.json` are in `.claude/skills/ai-workflow-setup/assets/profiles/`; each new project adds a
`<slug>.json` beside them (see [`docs/AI-SETUP.md`](docs/AI-SETUP.md)).

## Keys per component

How to get each key, step by step: [`keys-and-access.md`](.claude/skills/ai-workflow-setup/references/keys-and-access.md).

| Component | Key | Stored in |
|---|---|---|
| Orchestrator (push, PR, merge) | GitHub login: `repo`, `workflow`, `read:org` | `gh auth login` |
| Wiki watcher + result pages | `OUTLINE_URL`, `OUTLINE_API_KEY` | shared credentials |
| Slack watcher + replies | `SLACK_BOT_TOKEN` (bot invited to the channel) | shared credentials |
| Approval by reaction on a DM | `SLACK_USER_TOKEN` (`reactions:read`) | project creds |
| Notifier | `SLACK_NOTIFY_CHANNEL` · Telegram bot (Hermes) | project creds · Hermes config |
| Claude agents | `AIWF_LITELLM_URL`, `AIWF_OPUS_MODEL`, `AIWF_SONNET_MODEL` · `AIWF_LITELLM_KEY` (one per project) | shared · project creds |
| Claude agents without LiteLLM | `AIWF_AUTH=subscription` (the machine's Claude login, same usage limit as the orchestrator) | shared or project creds |
| Deploy on Render / Vercel | `render-api-key` · `vercel-token` | keychain |
| QA on UAT | `<slug>-uat-<role>` (seed/test accounts only) | keychain |
| Documents on Drive | `<SLUG>_DRIVE_SA_FILE` (path of the service account file) | project creds |
| Plane watcher + `./board` (mode pilot) | `PLANE_API_TOKEN` | shared credentials or keychain `plane-api-token` |
| Secrets of the app (DB, JWT, Supabase…) | never on the agent machine | Render / Vercel environment variables |

## Skills (`.claude/skills/`)

| Skill | Use it to | Main scripts |
|---|---|---|
| `ai-workflow-setup` | set up the workflow for a new project (**start here**) | `check_prereqs.sh`, `detect_repo.py`, `scaffold_project.py`, `switch.py`, sample profiles `example`, `example-pilot` |
| `agent-workers` | hand work to 1–2 headless Claude agents | `run_worker.sh` (LiteLLM, subscription or OAuth), `wait_workers.sh` |
| `request-watcher` | pick up work from the wiki / Slack / Plane and type a prompt into tmux | `outline_watch.py`, `slack_watch.py`, `plane_watch.py`, `plane_board.py`, `tmux_prompt.py` |
| `notify-approve` | report, alert, ask for approval by reaction ✅/❌ | `notify.py`, `ask_approval.py`, `check_approvals.py` |
| `session-recovery` | bring tmux + Claude Code back after a reboot | `sessions_up.sh`, `install_launchagent.sh` |
| `common-skills` | know which skills are shared; sync them to a host/project without overwriting local edits | `sync_skills.py`, `references/catalog.md` |
| `knowledge-base` | context layers, audit for gaps / leaked secrets, find old sessions | `kb_audit.py`, `kb_search.py`, `context_sync.sh` |

References in `ai-workflow-setup/references/`: `project-examples.md`, `keys-and-access.md`,
`tools-and-mcp.md`, `components.md`.

The repo holds no secret, only key names and where they are stored.

## Tests

```bash
python3 -m unittest discover -s tests
```

98 tests, standard library only, about 100 seconds. Each test runs in a temp dir with a fake HOME, its own tmux server
and fake Slack/Outline/Plane/Telegram APIs, so it never touches a running session or a real key.
CI runs the same suite plus shellcheck on Linux and macOS for every PR. Details: [`tests/README.md`](tests/README.md).

## Editing the diagrams

Each diagram in `docs/diagrams/` has an `.excalidraw` file (edit it on excalidraw.com), an `.svg` and a `.png`.
