# Components

What each component does, why the workflow needs it, and one way to run it.
Swap the implementation freely; keep the role.

## Contents
- Source: Wiki, Slack
- Integration: Watcher, Notifier, Recovery
- Core: Orchestrator, Claude agents
- Model: LiteLLM gateway, Opus, Sonnet
- Delivery: Git, CI/CD, Deploy
- Human: approver, Telegram
- Worked example

## Source

**Wiki - central docs (main).** One place where requests, decisions, QA results and open questions
live, so the BA, the client and the agents read the same thing. For example Outline:
each request is a page under a fixed parent, the agents' result page
("Fix dd/mm ...") is a direct child of the request page. Keep the tree shallow (two levels under the
parent): deep chains become unreadable fast.

**Slack - discussion and quick requests (supporting).** Short asks and pings. The watcher turns
messages into prompts; anything that changes scope should still end up on the wiki.

**Plane board (main, pilot mode).** Replaces wiki and Slack as the source: a card in Todo is approved
work, its column is the status and its comments hold questions, answers and results. One workspace,
one project per repo. `uat` = Done + UAT cards, `main` = Done cards. See `request-watcher`.

## Integration (supporting, not optional)

**Watcher.** Polls the sources every 5-10 minutes and, when something new appears, types one short
prompt into the orchestrator's tmux pane. Polling beats webhooks here: no public endpoint, nothing
to secure, and an empty poll costs no model tokens. For example Hermes cron jobs `<slug>-wiki-watch` (10 min,
Outline) and `<slug>-slack-watch` (5 min, Slack); see the `request-watcher` skill.

**Notifier.** Every report, alert and approval request goes to Telegram and the Slack channel.
Alerts cover CI failing, deploy failing, an agent session that died, and quota trouble. For example the Hermes
gateway (`hermes send -t telegram`) plus a Slack bot; see `notify-approve`.

**Recovery.** After a reboot, recreates the tmux sessions and reopens the same Claude Code
conversation (`--resume` with the id noted while it was healthy), then notifies. It does not resume a half-done
task by itself: someone says "tiếp tục" after checking, because blindly replaying could repeat a
merge or a deploy. See `session-recovery`.

## Core (main)

**Orchestrator.** One Claude Code session per project, in tmux, on an always-on host. It reads the
request, decides what is ambiguous (and records the decision), splits the work, writes agent
prompts, reruns the full test suite itself, opens the PR, merges after CI, checks the deploy,
updates the wiki and reports. It follows the project flow skill (`<slug>-flow`). It does not
write the bulk of the code: keeping it light keeps its context for decisions.

**Claude agents (1-2 per request).** Headless `claude -p` runs in their own git worktree, with their
own test database and port, and a prompt that states scope, decisions and "commit locally only".
Two agents only when the file ownership splits cleanly; otherwise one. The pipeline inside the
agent step is code -> self-test (unit, e2e) -> review agent reading the diff -> orchestrator reruns
everything. See `agent-workers`.

## Model (main)

**LiteLLM gateway.** All agents call models through one gateway with a pool of keys, so quota
switching, spend tracking and key rotation happen in one place instead of on every machine.
Claude Code talks to it through `ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN`; the model aliases
`opus` and `sonnet` map to `ANTHROPIC_DEFAULT_OPUS_MODEL` / `ANTHROPIC_DEFAULT_SONNET_MODEL`.
Without a gateway, agents use the machine's own Claude login (`AIWF_AUTH=subscription`, shares the
orchestrator's usage limit) or a separate account each (OAuth token in the macOS keychain);
`agent-workers` supports all three.

**Opus / Sonnet.** Opus for orchestration, code and anything needing judgment; Sonnet for cheaper
passes (summaries, simple QA, the watcher's own parsing if it uses a model).

## Delivery (main)

**Git.** `feature/<id>` -> integration branch (`uat`) -> release PR -> production branch (`main`).
Branch from the integration branch; hotfixes branch from production and merge back.

**CI/CD.** Required checks on every PR (for example backend, frontend, docker build). The deploy
platform deploys only after checks pass (Render `autoDeployTrigger: checksPass`). The orchestrator
merges only when every expected check has reported and passed: a PR with zero checks reported yet
is not green.

**Deploy.** Confirm by the platform's API, not by guessing: the service is `live` with the merge
commit. Then a smoke test (a page returns 200, a new API route returns 401 without auth).

## Human

**Approver.** Gets a short approval request on Telegram and Slack, answers with a reaction
(✅ approve, ❌ reject) or a reply. Only then the orchestrator releases to PROD.

## Worked example

Repo `widget`, tmux session `example` (profile `assets/profiles/example.json`):
wiki watch (only the BA's pages and comments) -> `example-flow` skill -> 1-2 Opus agents ->
pytest + vitest (same Node as CI) + `tsc -b` + build -> PR to `uat`, 3 checks -> UAT deploy ->
QA agent with Playwright screenshots (red boxes on the checked element) -> wiki result page ->
Telegram. PROD = release PR `uat -> main` on request.

Variant without a UAT (Slack-driven demo): the integration branch is the production branch, and
every merge and deploy waits for a ✅ reaction on the approval DM.
