# Tests

```bash
python3 -m unittest discover -s tests          # whole suite, ~40 s
python3 -m unittest discover -s tests -k slack # one area
```

Standard library only. Needs `tmux` and `git` on PATH; tmux tests are skipped without tmux.

Every test runs in a temp dir with a fake `HOME`, its own tmux server (`TMUX_TMPDIR`) and a local
fake HTTP API standing in for Slack, Outline and Telegram (`AIWF_SLACK_API`, `OUTLINE_URL`,
`AIWF_TELEGRAM_API`), so the suite never touches real sessions, real keys or real channels.
`claude` is replaced by a stub on PATH where a script would start it.

| File | Covers |
|---|---|
| `test_repo.py` | every script parses, has `--help`, is executable; SKILL.md frontmatter; files a SKILL.md names exist; profiles; no secret values in tracked files |
| `test_setup.py` | scaffold for each sample profile (files, creds names only + 600, sessions line, wrappers, rerun keeps edits), `detect_repo.py`, `bootstrap.sh` |
| `test_watchers.py` | Outline and Slack watchers: init, author / kind filters, seen state, dry run, creds lookup order, hand-over to a pane or keep pending; `tmux_prompt.py` pane states |
| `test_notify_approve.py` | notify to Slack + Telegram, partial failure; approval ask, approver-only reactions, reject wins, user-token fallback |
| `test_runtime.py` | `sessions_up.sh` full cycle (create, note id, resume, loop guard); LaunchAgent plist; `run_worker.sh` env, missing key and subscription login; `wait_workers.sh` |
