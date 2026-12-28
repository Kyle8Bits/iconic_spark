---
name: common-skills
description: Manage the shared ("common") Claude skills an agent workflow depends on - which skills are shared across projects, where each one's source of truth lives, and syncing them down to a host or project (~/.claude/skills, <workdir>/.claude/skills, Hermes skills) without clobbering local edits. Use this whenever someone sets up a new project or host and asks which skills to install, wants to copy a skill from another repo (wiki, Slack, LiteLLM, deploy, test skills), finds two copies of a skill drifting apart, or says "skill dùng chung", "sync skill xuống project", "cài skill cho máy mới".
---

# Common skills

A workflow uses three tiers of skills. Keeping them apart is what lets one fix reach every project.

| Tier | Examples | Source of truth | Installed to |
|---|---|---|---|
| Workflow skills | `ai-workflow-setup`, `agent-workers`, `request-watcher`, `notify-approve`, `session-recovery`, `common-skills`, `knowledge-base` | this repo (`iconic_spark/.claude/skills`) | `~/.claude/skills` on every agent host |
| Org common skills | wiki (Outline), Slack, LiteLLM gateway ops, Plane tasks, code review, UI/automation test, deploy runbooks | one org repo | the project work dir or repo that needs them |
| Project skill | `<slug>-flow` (pinned facts + request flow) | the project work dir | only that project's session |

The catalog of what exists today and what each one is for: `references/catalog.md`.

## The one rule

Edit a skill only at its source, then sync down. A copy edited in place drifts, and the next sync
either loses the fix or overwrites someone else's. When a project needs different behaviour, put it
in the project skill (or the repo's `CLAUDE.md`), not in a forked copy of the common skill.

## Sync

```bash
scripts/sync_skills.py --from <source>/.claude/skills --list                       # what is there
scripts/sync_skills.py --from <source>/.claude/skills --to ~/.claude/skills --status
scripts/sync_skills.py --from <source>/.claude/skills --to ~/.claude/skills --only wiki,slack --dry-run
scripts/sync_skills.py --from <source>/.claude/skills --to ~/.claude/skills --only wiki,slack
```

It keeps a manifest (`.skill-sync.json`) in the target with the hash of what it last copied, so it
can tell three cases apart:
- **new / outdated** -> copied
- **locally modified** (target changed since the last sync) -> skipped and reported; move the
  change to the source, or rerun with `--force` to discard it
- **up to date** -> nothing

`__pycache__`, virtualenvs and `.DS_Store` are ignored. Skill scripts that need packages should
say so in their SKILL.md; create the venv on the host, never sync it.

## Which skills a new project needs

Start minimal and add when a step of the flow needs it:
1. Always: the workflow skills (global) + the project's `<slug>-flow`.
2. Source = wiki -> the wiki skill; source = Slack -> the Slack skill.
3. Deploy platform -> its runbook skill (Render/Vercel checks are short enough to live in the flow skill).
4. QA with screenshots -> the UI test skill.

Every installed skill costs a line of context in every session (name + description), so a project
session should not carry skills it never uses: install org skills per project work dir, not globally.
