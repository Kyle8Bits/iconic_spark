---
name: agent-workers
description: Launch and supervise headless Claude Code agents (claude -p) for one request - write the agent prompt, run 1-2 agents in their own worktree through the LiteLLM key pool, the machine's Claude subscription login or an OAuth token, wait for them, read their reports, then verify and review before a PR. Use this whenever the orchestrator needs to hand coding work to background agents, when someone asks how the "Claude agent" step works, how many agents to run, how quota/key switching works for agents, or says "spawn worker", "chạy agent headless", "chia việc cho 2 agent".
---

# Agent workers

The orchestrator does not write the bulk of the code. It writes a precise prompt, starts one or
two headless agents, waits, and then checks their work like a reviewer. This keeps the
orchestrator's context for decisions, and keeps each agent's context on one job.

## Before launching

1. **Worktree per agent**, inside the project work dir, from the integration branch:
   `git -C ../<repo> worktree add $PWD/<id>-a -b feature/<id> origin/<integration-branch>`.
   Its own test database and port, so two requests never share state.
2. **Decide one or two agents.** Two only when the files split cleanly (for example backend and
   frontend); two agents editing the same files waste more than they save.
3. **Write the prompt** `<id>-a-full.md` from `assets/worker-prompt.md.tmpl`: the project's
   `common.md` + the request's `<id>-common.md` (decisions already made) + this agent's scope. A good
   prompt names the files it owns, the decisions it must not reopen, the test commands, and the
   report path. Agents that have to guess scope drift.

## Launch and wait

Run from the project work dir (the tmux session's folder):

```bash
scripts/run_worker.sh --id CR42-a --worktree CR42-a --prompt CR42-a-full.md --model opus --effort high
scripts/run_worker.sh --id CR42-b --worktree CR42-b --prompt CR42-b-full.md
scripts/wait_workers.sh --out . --ids CR42-a,CR42-b --timeout 120m
```

- Auth defaults to `AIWF_AUTH` from the env or credentials files, else `--auth litellm`: `ANTHROPIC_BASE_URL` / `ANTHROPIC_AUTH_TOKEN` and the
  `opus`/`sonnet` model names come from the credentials files (`AIWF_CREDS`, project file first).
  Quota and key switching happen in the gateway, so the agent never needs to know which key it used.
- `--auth subscription` uses the Claude login of this machine, the same account as the orchestrator:
  no gateway, key or token to set up. Agents and orchestrator share one usage limit, so prefer one
  agent at a time and Sonnet for reviews; when the limit is hit, everything on that account stops
  until it resets. To make it the default, put `AIWF_AUTH=subscription` in the credentials file.
- `--auth keychain:<service>` uses a Claude OAuth token from the macOS keychain instead (the setup
  before the gateway). Give each account its own `--config-dir` so sessions do not mix.
- Output, next to the worktree (not inside it): `<id>.log`, `<id>.pid`, and the report the prompt
  asks for, `<id>-report.md`.
- `wait_workers.sh` returns when every listed agent has exited. It prints each report's first
  lines and exits non-zero if a report is missing or blocked, or a log ends in an error, so a crash
  is not mistaken for success.

Agents run with permission checks off (`--permission-mode bypassPermissions`), which is why they
must run in an isolated worktree, commit locally only, and never get production credentials.

## After the agents finish

The pipeline is code -> self-test -> review -> full rerun, and the last two are the orchestrator's:

1. **Read the reports**, then `git log --oneline origin/<integration-branch>..` and the diff.
2. **Review pass.** Start a fresh agent (Sonnet is enough) with the diff and the request, asking
   only for bugs, missing tests and scope creep: a reviewer that did not write the code catches
   more. Fix or send back what it finds.
3. **Rerun everything yourself**: the full test suite, lint, type check and build, with the same
   versions CI uses (Node version especially). Agents sometimes run only "their" tests.
4. Only then push and open the PR.

If an agent stopped half way (quota, crash), read its log tail, write a short continuation prompt
("continue from commit X, remaining: ...") and launch it again with a new `--id`.
