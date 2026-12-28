# Tools, MCP servers and shared skills

## Agent host

An always-on machine (for example a Mac mini). Linux works the same; swap launchd for systemd.

| Tool | Why | Install (macOS) |
|---|---|---|
| Claude Code CLI | orchestrator + agents | `curl -fsSL https://claude.ai/install.sh \| bash` |
| tmux | one session per project, survives SSH drops | `brew install tmux` |
| git, gh | worktrees, PRs, merges, CI status | `brew install git gh` then `gh auth login` |
| Python 3.10+, uv | scripts, backend venvs | `brew install python uv` |
| Node 22 (match CI) | frontend tests/builds | `brew install node@22` |
| Docker (Colima) | per-request test databases | `brew install colima docker && colima start` |
| Playwright + Chromium | QA screenshots, diagram rendering | `uv pip install playwright && playwright install chromium` |
| jq | JSON in shell checks | `brew install jq` |
| Hermes agent | cron watchers + Telegram gateway | see Hermes docs; runs as LaunchAgent `ai.hermes.gateway` |

## Remote access (for people)

| Tool | Why |
|---|---|
| Tailscale | private network to the host, no open ports |
| mosh | SSH that survives sleep and Wi-Fi changes |
| `mosh host -- tmux new -A -s <slug>` | attach to the project session |

## MCP servers

Not required for the core flow. Add per project when a step needs it:

| MCP | When |
|---|---|
| `cua-driver` (local) | driving a native GUI app during QA |
| Claude in Chrome (extension) | QA in a logged-in browser |
| Docs / Drive connectors | when requests arrive as Google Docs |

`claude mcp list` shows what the session has.

## Shared skills worth reusing

Catalog and sync: the `common-skills` skill (`references/catalog.md`). Keep org
skills in one repo as the source of truth; sync the ones a project needs into its work dir
instead of editing a copy.

## Skills in this repo

| Skill | Sets up |
|---|---|
| `ai-workflow-setup` | the whole workflow for a new project (start here) |
| `agent-workers` | headless Claude agents via LiteLLM, the Claude subscription login or OAuth accounts |
| `request-watcher` | wiki/Slack polling that types prompts into tmux |
| `notify-approve` | Telegram + Slack messages and reaction approvals |
| `session-recovery` | tmux sessions back after reboot, health check every 5 min |
| `common-skills` | which shared skills exist, sync them down without clobbering local edits |
| `knowledge-base` | context layers, audit, local search over memory and past sessions |
