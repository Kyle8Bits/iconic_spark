# Knowledge base layers in detail

## Contents
1. Host context
2. Workspace map
3. Repo CLAUDE.md and docs
4. Project flow skill
5. common.md
6. Per-request files
7. Wiki
8. Memory
9. Search
- What never goes in any layer
- Budgets

## 1. Host context (`~/.config/ai-workflow/CONTEXT.md`)

What a session on this machine needs before it touches anything: which services run here and on
which port, the LaunchAgents and cron jobs, the tmux sessions and what each is for, where each key
lives (keychain item name, credentials file, `gh` keyring), the remote hosts reachable from here.
`context_sync.sh` pushes it into the other agent CLIs on the host.

## 2. Workspace map (`<workspace>/CLAUDE.md`)

One table: folder -> what it is -> stack -> git remote and branch -> deploy target. Plus the rules
that cross repos ("repo X is the convention source", "these three clones are the same repo; check the
branch before committing"). It is a map, not a manual: details belong to the repo.

## 3. Repo `CLAUDE.md` and `docs/`

Read by every agent that works in the repo. Mandatory rules first (contracts, gitflow, what not to
touch), then the map of the code, commands to run, and pitfalls with the reason behind each. The
reason matters: an agent that knows why a rule exists applies it to cases the rule did not list.
Long material (architecture, deployment runbooks, contracts) lives in `docs/` with a pointer.

## 4. Project flow skill (`<workdir>/.claude/skills/<slug>-flow/SKILL.md`)

The orchestrator's playbook: pinned facts table (branches, service ids, URLs, environments, keys by
name, people by role) and the request flow from intake to production. It is a skill rather than a
`CLAUDE.md` so its description can say when it applies, and so it only loads in that project's
session.

## 5. `common.md`

The 10-15 lines every agent prompt starts with. Anything longer stops being read carefully.

## 6. Per-request files

`<id>-common.md` (what was asked, decisions and why, open questions), `<id>-a-full.md` (the agent
prompt), `<id>-a-report.md` (what the agent did). They are the audit trail of a request. When the
request is closed, promote anything reusable to layers 3, 4 or 7.

## 7. Wiki

The layer people read. Requests, decisions that need the client's agreement, QA results with
screenshots, business docs. Write it generic (no file:line, no secrets, diagrams as Mermaid) so it
stays true when the code moves. Keep trees shallow.

## 8. Memory

Claude's auto-memory (per config dir) for facts about people and preferences that apply across
projects ("reply in Vietnamese", "PROD only on explicit request"). Not for project facts: those go
to layers 3-4 where every account and every agent sees them.

## 9. Search

When something was solved before but is written nowhere, it is in a past session. `kb_search.py`
indexes Claude transcripts (user and assistant text, not tool output), memory files, `CLAUDE.md`
files and any folder listed in `~/.config/ai-workflow/kb-roots`, in a local SQLite FTS5 index with
accent-insensitive matching (`so nhieu` finds `số nhiều`). The index stays on the host, `chmod 600`,
because transcripts can contain anything that was pasted into a session.

## What never goes in any layer

Secret values; real customer personal data; production passwords of real users. Write the key's
name and where it is stored instead.

## Budgets

| Layer | Budget | When over |
|---|---|---|
| Host context | ~150 lines | move service runbooks to their own files |
| Workspace map | ~120 lines | move per-repo detail into the repo |
| Repo CLAUDE.md | ~300-500 lines | move sections to `docs/` with a pointer |
| Flow skill | ~300 lines | move long procedures to `references/` |
| common.md | ~15 lines | it is too detailed: move to the repo CLAUDE.md |
