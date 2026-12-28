---
name: knowledge-base
description: Set up and maintain the knowledge base an agent workflow runs on - the layered context every Claude session loads (host CONTEXT.md, workspace and repo CLAUDE.md, project flow skill, common.md, per-request decisions, wiki, memory) plus a local full-text search over memory and past sessions. Use this when onboarding a project or host, when agents keep re-discovering the same facts or asking things that are written down somewhere, when context files grow too long or contradict each other, to audit a project's context for gaps or leaked secrets, or when someone says "knowledge base", "agent không nhớ", "tìm lại session cũ", "CLAUDE.md quá dài".
---

# Knowledge base

Agents are only as good as what they can read at the right moment. The knowledge base is not one
store; it is a set of layers, each loaded at a different time, each with one owner. Facts go in the
lowest layer that every reader who needs them will load, and nowhere else: a fact in two places
eventually says two different things.

| # | Layer | Loaded | Holds | Owner |
|---|---|---|---|---|
| 1 | Host context `~/.config/ai-workflow/CONTEXT.md` | every session on the host (imported by `~/.claude/CLAUDE.md`) | services, ports, where keys live (names), cron jobs, sessions | whoever runs the host |
| 2 | Workspace map `CLAUDE.md` | sessions under the workspace folder | which repo is which, deploy targets, cross-repo rules | tech lead |
| 3 | Repo `CLAUDE.md` + `docs/` | sessions in the repo, every agent | conventions, commands, architecture, pitfalls | repo maintainers |
| 4 | Project flow skill `<slug>-flow` | the orchestrator, when a request arrives | pinned facts (branches, service ids, URLs), the request flow | project owner |
| 5 | `common.md` | pasted into every agent prompt | the short rules every agent must follow | project owner |
| 6 | `<id>-common.md`, reports | one request | decisions, open questions, what each agent did | orchestrator |
| 7 | Wiki | people + agents on demand | requests, decisions, QA evidence, business docs | BA + orchestrator |
| 8 | Memory | Claude's auto-memory per account | preferences and corrections that apply across projects | Claude, reviewed by people |
| 9 | Search index | on demand | every past session, memory, notes | `kb_search.py` / `harness-ctx` |

Details, size budgets and examples of what goes where: `references/layers.md`.

## Set up for a host

1. Write the host context from `assets/CONTEXT.md.tmpl` (names and locations only, no values).
2. `scripts/context_sync.sh --dry-run`, then without it: adds `@~/.config/ai-workflow/CONTEXT.md`
   to `~/.claude/CLAUDE.md` and copies the same text, between markers, into other agents' global
   files (Codex `AGENTS.md`, Gemini `GEMINI.md`) if they exist, so every tool knows the same host.
3. `scripts/kb_search.py update` once, then search when you need history:
   `scripts/kb_search.py search "render deploy fail" -n 5`, `scripts/kb_search.py show <id>`.

## Set up for a project

The scaffold (`ai-workflow-setup`) creates layers 4-5 and the work dir `CLAUDE.md`. Then:

```bash
python3 scripts/kb_audit.py --workdir ~/work/<repo>-wt --repo ~/work/<repo>
```

It checks each layer exists, flags TODO / `<placeholder>` left in the flow skill, files that are
too long to stay useful, broken memory index links, and anything that looks like a secret (it prints
the file, line and kind, never the value). Fix FAIL lines before the first real request.

## Keeping it healthy

- After each request, the orchestrator moves anything that will matter next time out of
  `<id>-common.md` into the layer it belongs to: a new pitfall into the repo `CLAUDE.md`, a new
  service id into the flow skill, a business decision onto the wiki.
- When a file passes its budget, split by reader, not by date: move details to `docs/` or
  `references/` and leave a one-line pointer.
- When two layers disagree, fix the lower one and delete the copy, then note which layer wins
  (repo docs beat the workspace map for that repo).
- Run `kb_audit.py` again after big changes; it is cheap.
