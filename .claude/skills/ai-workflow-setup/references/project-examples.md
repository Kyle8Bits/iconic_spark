# Setting up a project: the pattern, with a worked example

## Contents
- The pattern (same for every project)
- Isolation: what is per project, what is shared
- Where each key goes
- Example: wiki-driven, UAT then PROD
- Variants
- Choosing for a new project

## The pattern

```
1 check_prereqs.sh            host ready? tools, gh, keys by name
2 scaffold_project.py --new   profile JSON for the project (copy of a sample)
3 fill the profile            repo, branches, source, tests, CI checks, deploy, keys, rules
4 scaffold_project.py         work dir + flow skill + common.md + creds file + recovery + cron wrappers
5 fill keys + flow skill TODO creds file values, keychain items, pinned facts
6 register jobs               hermes cron create ... (watcher, approvals); tmux new -s <slug>
7 kb_audit.py                 context complete, no secrets in docs
8 dry run one small request   stop before PROD
```

With a profile ready, steps 4-7 take minutes. The time goes into step 3 and 5, which is where a
project is actually different.

## Isolation: what is per project, what is shared

| Per project (never shared) | Shared on the host |
|---|---|
| work dir `<workroot>/<repo>-wt/` and the clean clone `<workroot>/<repo>/` | Claude Code, tmux, gh login, Hermes gateway |
| tmux session `<slug>` (= orchestrator) | workflow skills in `~/.claude/skills` |
| worktrees `<id>-a/` inside the work dir, one per agent | host context `~/.config/ai-workflow/CONTEXT.md` |
| test DB container `<slug>-pg` on its own port | LiteLLM gateway (one URL) |
| LiteLLM virtual key (spend and limits per project) | shared credentials file (wiki, Slack bot) |
| creds file `projects/<slug>.creds` | session-recovery LaunchAgent (one, reads all lines) |
| cron jobs `<slug>-*-watch`, `<slug>-approvals` | |
| flow skill `<slug>-flow` in the work dir (loads only in that session) | |
| Slack notify channel, approver | |

Why the work dir sits beside the clone instead of inside it: inbox files, prompts, reports and
worktrees must never end up in a commit, and the clone stays a clean reference.

Port plan: one test DB port per project (5440, 5441, 5442, ...); give app dev servers
their own range per project as well (for example 8100-8199, 8200-8299) so two agents never
fight over a port.

## Where each key goes

| Kind of key | Goes in | Why there |
|---|---|---|
| Used by many projects (wiki API, Slack bot, LiteLLM URL, model names) | `~/.config/ai-workflow/credentials`, chmod 600 | one rotation fixes every project |
| Used by one project (LiteLLM virtual key, notify channel, project-only tokens) | `~/.config/ai-workflow/projects/<slug>.creds`, chmod 600 | spend, revocation and blast radius per project |
| Platform API tokens a person would also use (Render, Vercel) | macOS keychain | readable by tools in the GUI/tmux session, not in files |
| Test-environment passwords for QA logins | keychain `<slug>-uat-<role>` | never in prompts or screenshots |
| GitHub | `gh auth login` | the keyring; works inside tmux |
| Telegram bot | Hermes config | Hermes owns it; scripts call `hermes send` |
| App runtime secrets (DB URL, JWT secret, provider keys of the app) | the deploy platform's env vars | the agent host never needs them; local dev copies stay untracked, chmod 600 |

Scripts read `AIWF_CREDS="projects/<slug>.creds:credentials"`: the project file wins over the shared one.

## Example: wiki-driven, UAT then PROD

Profile: `assets/profiles/example.json`.
- **Source:** one wiki collection; watcher filtered to the BA's edits and comments, every 10 minutes.
- **Host:** agent host, tmux `example`, work dir `widget-wt/`, test DB `example-pg` :5440.
- **Agents:** 1-2 Opus agents per request through the project's LiteLLM key.
- **Checks:** pytest, vitest on the CI Node version, `tsc -b`, build; CI = backend, frontend, docker build.
- **Delivery:** PR -> `uat`, UAT deploys when checks pass; QA on UAT with screenshots;
  result as a child page of the request page; Telegram report.
- **PROD:** only when asked, after approval: release PR `uat` -> `main`, PROD deploy, smoke.
- **Keys:** shared Outline key; `example.creds` (LiteLLM key, notify channel); keychain `render-api-key`,
  `example-uat-*` QA logins.

## Example: pilot (Plane board), UAT then PROD

Profile: `assets/profiles/example-pilot.json`. Same host, agents, checks and delivery as above; differences:
- **Source:** one Plane project; the watcher runs every 2 minutes and hands over one card at a time.
- **Questions:** in a comment, card in Escalation; the person answers and moves it to Todo.
- **Result:** comments on the card; **PROD:** the whole UAT column in one approved release.

## Variants

- **Requirement docs outside the wiki (for example Google Drive):** service account file path in the
  project creds file, the file itself outside every repo.
- **Contract-first repo:** the flow skill carries "read the contracts first and change the contract in
  the same PR"; the contract guard test is part of the checks.
- **Slack-driven, no UAT:** the watcher reads a dedicated project channel every 5 minutes; the
  integration branch is the production branch, and every merge + deploy waits for the owner's ✅ on
  the approval DM. Deploy order and rollback go in the flow skill.
- **Tests that could call a real model:** unset `ANTHROPIC_BASE_URL` in the test command.

## Choosing for a new project

| Question | If yes |
|---|---|
| Should work be cards on a board, started by moving one to Todo? | `mode: pilot`, needs a UAT branch |
| Does a BA write requests on the wiki? | wiki watcher, filtered to the BA |
| Do requests arrive in a project Slack channel? | Slack watcher; `request` kind only if the channel is dedicated |
| Is there a UAT? | integration branch = `uat`, PROD by release PR on request |
| No UAT, demo is live? | integration = production branch, approval before every merge |
| Repo has contracts/guard tests? | put "update the contract in the same PR" in `rules` |
| Client data in the repo? | add a rule naming the files that must never move |
