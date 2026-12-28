# iconic_spark

Kit to put a project on the agent workflow (watcher -> orchestrator -> Claude agents -> CI/CD ->
approval -> PROD). If you were asked to set up a project, follow `docs/AI-SETUP.md`: it says what
you do yourself and the few things only a person does.

- Skills: `.claude/skills/` (start with `ai-workflow-setup`). Sample profile:
  `ai-workflow-setup/assets/profiles/example.json` (mode sky-team: wiki/Slack) and `example-pilot.json`
  (mode pilot: Plane board). Changing mode or model access: `docs/MODES.md`, rules in
  `docs/specs/modes.md` (keep it in step with the scripts). Registered: `ghsisa-ifm` (pilot, no UAT).
- Keys: names and how to obtain them in `ai-workflow-setup/references/keys-and-access.md`. Never
  print, commit or ask for a secret value in chat.
- Diagrams: `docs/diagrams/` (edit the `.excalidraw` files on excalidraw.com, then export).
- Changing a script: run `python3 -m unittest discover -s tests` before committing (stdlib only,
  ~100 s, never touches real sessions or APIs; see `tests/README.md`). Add a test with the change.
  CI runs the same suite plus shellcheck on Linux and macOS.
- Hosts run a copy of this repo (`~/.config/ai-workflow/kit` on the Mac mini): after a merge, copy
  it there again, or the LaunchAgent keeps running the old scripts.
- Reply to people in Vietnamese; docs, tickets, code, comments and commits in English.
