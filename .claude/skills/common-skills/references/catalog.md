# Skill catalog

Names and purpose only; read each skill's own SKILL.md for details. Fill the org and project tables as
skills are added.

## Workflow skills — this repo

| Skill | Purpose |
|---|---|
| `ai-workflow-setup` | bootstrap a project: prerequisites, scaffold from a profile, wire watcher/notify/recovery |
| `agent-workers` | headless Claude agents: prompt template, launch via LiteLLM, subscription login or OAuth, wait, review |
| `request-watcher` | Outline / Slack / Plane polling -> inbox file + prompt into the tmux pane |
| `notify-approve` | Telegram + Slack messages, reaction approvals |
| `session-recovery` | tmux + Claude Code back after reboot, LaunchAgent every 5 min |
| `common-skills` | this catalog and the sync script |
| `knowledge-base` | context layers, audit, local search over memory/transcripts |

## Org common skills — one org repo

None registered yet. Typical ones: wiki API (pages, comments), Slack (history, post, reactions),
LiteLLM gateway ops (virtual keys, budgets), task tracker, code review routine, Playwright QA with
screenshot evidence, deploy runbooks.

| Skill | Purpose | Typical user |
|---|---|---|

## Project skills — in each work dir

None registered yet. `scaffold_project.py` creates `<slug>-flow` for each project.

| Skill | Project |
|---|---|

## Host skills outside Claude Code

Hermes keeps its own skills in `~/.hermes/skills/` (for example `tmux-claude-code-prompting`, the
pattern `request-watcher/scripts/tmux_prompt.py` implements). Sync them with the same script
(`--to ~/.hermes/skills/<group>`) when a Hermes cron job runs with an agent.
