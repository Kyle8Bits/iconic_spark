---
name: ai-workflow-setup
description: Set up a new AI agent workflow for a project from the sample in this repo - request (wiki/Slack, or a Plane board in pilot mode) -> watcher -> orchestrator Claude Code in tmux -> headless Claude agents (code, test, review) -> PR + CI/CD -> notify/approve on Telegram + Slack -> PROD - using a project profile and a scaffold script. Use this whenever someone wants to onboard a new project or repo onto the agent workflow, asks how to host/isolate a project, which skills/tools/MCP/keys it needs and where each key goes, wants to copy an existing project setup for another client, or says things like "setup workflow cho project mới", "dựng flow agent cho repo X", "người mới cần cài gì".
---

# AI workflow setup

Builds a project's workflow from the sample in this repo. Look at the diagrams in
`docs/diagrams/` first: `01-overview` (components by zone), `02-flow` (one request end to end).

| Zone | Main | Supporting | Set up with |
|---|---|---|---|
| Source | Wiki (central docs) | Slack | — (exists) |
| Integration | — | Watcher, Notifier, Recovery | `request-watcher`, `notify-approve`, `session-recovery` |
| Core | Orchestrator session, Claude agents | — | this skill + `agent-workers` |
| Knowledge | Knowledge base, common skills | — | `knowledge-base`, `common-skills` |
| Model | LiteLLM gateway, Opus, Sonnet | — | `references/keys-and-access.md` |
| Delivery | Git, CI/CD, Deploy | — | the project repo |
| Human | approver | Telegram | `notify-approve` |

Two modes, set by `"mode"` in the profile:

| Mode | Work comes from | Progress shows on |
|---|---|---|
| `sky-team` (default) | wiki pages and comments, Slack | wiki result page, Telegram/Slack |
| `pilot` | a Plane board: cards a person put in Todo | the card's column and comments |

Pilot without UAT: give `integration` and `production` the same branch; merged is Done. `"merge": "person"`
keeps merging for a person. `"test_db": null` when the tests bring their own database.

How agents reach the model is a second, independent switch (`AIWF_AUTH`: `litellm` or `subscription`).
To see or change either one, use `scripts/switch.py` (never edit `"mode"` by hand on a scaffolded project);
steps in `docs/MODES.md`, rules in `docs/specs/modes.md` at the repo root.

What each component does and why: `references/components.md`.
The setup pattern with a worked example, isolation and key placement:
`references/project-examples.md`.

## Steps

### 1. Host ready (once per host)

If you are an AI asked to do the whole setup, follow `docs/AI-SETUP.md` at the repo root: it
splits the work between you and the person.


```bash
bash scripts/check_prereqs.sh
```
Lists missing tools, a GitHub login that does not work, credential names that are not set (never
values). Fix REQUIRED lines; install commands in `references/tools-and-mcp.md`, what each key is
for in `references/keys-and-access.md`. Run it inside tmux: on macOS the keychain is often locked
over plain SSH. Then, once per host: install the workflow skills globally with `common-skills`,
write the host context and run `context_sync.sh` (`knowledge-base`), install the recovery agent
(`session-recovery`).

### 2. Profile for the project

A profile (JSON) holds everything that differs between projects. Start from the sample in
`assets/profiles/` (`example` = sky-team: wiki + UAT, `example-pilot` = pilot: Plane + UAT):

```bash
python3 scripts/detect_repo.py --repo ~/work/<repo> --slug <slug> --write   # draft from the repo itself
# add --mode pilot when work comes from a Plane board
```
It reads the git remote and branches, CI workflows (job names, test commands, Node/Python versions),
render.yaml / vercel.json and the database image. Complete the draft from the repo's `CLAUDE.md`
and docs: sources (wiki collection / Slack channel), deploy ids, keys (name, store, purpose), rules.
Ask the person only for what the repo cannot tell you, in one message. (`--new <slug>` on the
scaffold copies a sample instead (also takes `--mode pilot`), for a repo that is not cloned yet.)

### 3. Scaffold

```bash
python3 scripts/scaffold_project.py --profile <slug> --dry-run
python3 scripts/scaffold_project.py --profile <slug>
```
Creates the work dir beside the clone (`<repo>-wt/` with `CLAUDE.md`, `common.md`, `inbox/`,
`approvals/`, the flow skill in `.claude/skills/<slug>-flow/`), the project creds file with key
names only (chmod 600), the recovery line, and Hermes wrappers; then prints the remaining commands
(clone, test DB, watcher init, cron registration, tmux). It never overwrites without `--force` and
never overwrites a creds file.

Pilot mode also gets `./board` in the work dir. Run `./board setup --name "<name>"`, show the person
what it would create in Plane, and add `--apply` once they agree.

### 4. Fill what only a person can

- values in `~/.config/ai-workflow/projects/<slug>.creds` and keychain items named in the profile
- the TODO and `<...>` left in the flow skill
- org common skills the project needs, synced into the work dir (`common-skills`)

### 5. Register and check

Run the printed `hermes cron create ...` commands, start `tmux new -s <slug> -c <workdir>` + `claude`,
then `python3 ../knowledge-base/scripts/kb_audit.py --workdir <workdir> --repo <clone>` until
there is no FAIL.

### 6. Dry run one request end to end

Post a tiny test request in the source (pilot: a card in Todo) and watch it go: watcher prompt -> orchestrator -> one agent
-> tests -> PR to the integration branch -> CI -> deploy -> notification. Stop before PROD. Put
anything that needed a manual fix into the flow skill.

## Rules that hold for every project

- PROD deploys only after a recorded human approval; agents never merge to production on their own.
- Agents commit locally in their own worktree; only the orchestrator pushes, opens PRs and merges.
- Destructive actions (dropping data, force push, deleting cloud resources) need a backup and a question first.
- Secrets live in the keychain or a chmod 600 credentials file, never in repos, prompts, logs or docs.
- Test data is fake (`@<slug>-demo.test`); never real customer contacts.
