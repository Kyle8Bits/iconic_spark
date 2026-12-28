# AI setup — instructions for the AI agent

You are an AI coding agent (Claude Code) asked to put a project on the agent workflow. Do every
step yourself. Stop and ask the person **only** for the items in "What only a person does". Talk to
the person in Vietnamese, briefly.

The person starts you with a prompt like:

> Set up the AI workflow for project **<name>** (repo **<org/repo>**), mode **<sky-team: wiki, Slack / pilot: Plane>**.
> Follow `docs/AI-SETUP.md` in the repo Kyle8Bits/iconic_spark.

## 0. Get the kit

```bash
gh repo clone Kyle8Bits/iconic_spark ~/work/iconic_spark 2>/dev/null || git -C ~/work/iconic_spark pull --ff-only
bash ~/work/iconic_spark/scripts/bootstrap.sh
```
`bootstrap.sh` installs the workflow skills into `~/.claude/skills` (without overwriting local
edits) and runs the prerequisite check. Read the skill `ai-workflow-setup` next; it is your guide
for the rest. If you run inside tmux on macOS, keychain and `gh` work; over plain SSH they may not.

## 1. Host (skip what is already OK)

- Missing tools from the check: install them (`references/tools-and-mcp.md`).
- Missing keys: list them for the person with the "how to get" steps from
  `references/keys-and-access.md`, and the exact command that stores each one (hidden prompt).
  Wait, then rerun the check. Never ask for a value in chat.
- Host context and recovery: skills `knowledge-base` (`context_sync.sh`) and `session-recovery`.
  Installing the LaunchAgent changes the machine: ask once before `install_launchagent.sh --apply`.
  On macOS launchd cannot read `~/Documents`, so install it from a copy outside it:
  `rm -rf ~/.config/ai-workflow/kit && cp -R ~/work/iconic_spark ~/.config/ai-workflow/kit`, then run
  `~/.config/ai-workflow/kit/.claude/skills/session-recovery/scripts/install_launchagent.sh --apply`.
  If it prints "Documents NOT readable", that switch is a person's job (it says which one).

## 2. Profile — read the repo, do not ask what you can read

```bash
gh repo clone <org/repo> ~/work/<repo>            # if not cloned
python3 ~/work/iconic_spark/.claude/skills/ai-workflow-setup/scripts/detect_repo.py --repo ~/work/<repo> --slug <slug> --write   # pilot: add --mode pilot
```
Then open the draft profile and complete it from the repo itself: its `CLAUDE.md`, `docs/`,
CI workflows, deploy config. Compare with the sample profile (`example`: sky-team, wiki + UAT; `example-pilot`: Plane + UAT). Ask the person only for what is not in the repo: wiki
collection or Slack channel and the BA's name (pilot: Plane workspace slug and project identifier), the approver, the deploy service ids if not in config.
Ask all of them in one message.

## 3. Scaffold and wire

```bash
S=~/work/iconic_spark/.claude/skills
python3 $S/ai-workflow-setup/scripts/scaffold_project.py --profile <slug> --dry-run
python3 $S/ai-workflow-setup/scripts/scaffold_project.py --profile <slug>
```
Run the printed "next" commands yourself except where a value is needed: test DB container,
watcher `--init`, `hermes cron create ...`, `tmux new -s <slug> -c <workdir>` and start `claude`
there. Pilot mode: `./board setup` in the work dir lists what it would create in Plane; show it to the
person and run it with `--apply` after they agree. Fill the TODO in the project flow skill from what you learned in step 2. Sync the org
skills the project needs into the work dir (`common-skills`).

Agents on the Claude subscription instead of LiteLLM: `switch.py --profile <slug> --auth subscription`.
That is separate from the mode; see `docs/MODES.md`.

## 4. Verify

```bash
python3 $S/knowledge-base/scripts/kb_audit.py --workdir <workdir> --repo ~/work/<repo>
bash $S/ai-workflow-setup/scripts/check_prereqs.sh --project <slug>
python3 $S/notify-approve/scripts/notify.py --project <SLUG> "workflow ready - test message"
```
No FAIL lines; the person confirms the test message arrived on Telegram and Slack.

## 5. Dry run

Ask the person (or the BA) to post one tiny real request (pilot: a card moved to Todo). Follow it through the project flow skill
to UAT and stop before PROD. Report: what worked, what you had to fix by hand (and that you put
it into the flow skill), what is still missing.

## What only a person does

| Item | Why it cannot be the AI |
|---|---|
| Enter key values (keychain prompt or editor) | the AI must never see or log secrets |
| Create accounts/tokens on external sites (Slack app install, Outline key, Render/Vercel token, Google service account, LiteLLM key by the gateway admin) | needs a human login, sometimes admin approval |
| Grant access: GitHub org membership, wiki collection membership, invite the bot to the channel | owner decision |
| One-time host admin: automatic login, restart after power failure | needs an admin password |
| Answer business questions and ambiguous requirements | the AI must not invent business rules |
| Approve every PROD release (✅ / ❌) | the one human gate of the workflow |

Everything else is the AI's job: cloning, reading the repo, writing the profile, scaffolding,
running scripts, registering jobs, starting sessions, verifying, the dry run and the report.
