---
name: request-watcher
description: Poll an Outline wiki collection, a Slack channel or a Plane board (pilot mode) every few minutes and hand new requests to the project's orchestrator Claude Code session in tmux (inbox file + one typed prompt), silently and without spending model tokens. Use this when setting up or fixing the "watcher" of an agent workflow, when someone wants Claude to pick up BA wiki updates or Slack requests automatically, when a Hermes cron watch job misbehaves, or says "tự check wiki/slack 10 phút một lần", "watch kênh slack rồi giao cho agent", "lấy card Todo trên Plane làm", or wants the project's Plane board created or its cards moved.
---

# Request watcher

The watcher is the supporting component between the sources (wiki and Slack in sky-team mode, a Plane board in pilot mode) and the orchestrator.
It polls, writes what is new to the project's `inbox/`, and types one short prompt into the tmux
pane where the orchestrator runs. Polling is chosen over webhooks because it needs no public
endpoint, and an empty poll costs nothing.

## Scripts

| Script | Does |
|---|---|
| `scripts/outline_watch.py` | new/updated pages and new comments in one Outline collection, optional author filter |
| `scripts/slack_watch.py` | new messages in one channel: mentions, @channel, followed threads, other requests |
| `scripts/plane_watch.py` | pilot mode: Todo -> In Queue, then one card at a time to the orchestrator |
| `scripts/plane_board.py` | pilot mode: create the board, read cards, move them within the workflow |
| `scripts/tmux_prompt.py` | types a prompt into a pane safely; `--check` tells whether the pane is ready |

All print `--help`. Credentials come from the environment or the credentials file
(`--creds`, default `~/.config/ai-workflow/credentials`) and are never printed.

## Set up a watch

1. **Find the ids.** Outline collection id: open the collection, `documents.list` or the URL.
   Slack channel id: channel details → bottom of the About tab. Your Slack user id: profile → "Copy member ID".
2. **Seed the state once**, so old content is not handed over as new:
   ```bash
   python3 scripts/outline_watch.py --collection <id> --init
   python3 scripts/slack_watch.py --channel <id> --init
   ```
3. **Dry run** after posting a test message or editing a test page: `--dry-run` prints what would be handed over.
4. **Schedule it.** With Hermes, the job script must live in `~/.hermes/scripts/` and takes no
   arguments, so add a one-line wrapper per project (the `ai-workflow-setup` scaffold writes them):
   ```bash
   # ~/.hermes/scripts/<slug>-wiki-watch.sh
   exec python3 /path/to/request-watcher/scripts/outline_watch.py --collection <id> \
     --author "<ba name>" --pane <slug>:0.0 --inbox ~/work/<slug>-wt/inbox
   ```
   ```bash
   hermes cron create "every 10m" --name <slug>-wiki-watch --script <slug>-wiki-watch.sh \
     --no-agent --deliver telegram
   ```
   `--no-agent` runs the script without a model; its output goes to Telegram, and the scripts print
   only when they could not hand something over. Without Hermes, a launchd/systemd timer or cron
   running the same command works; route its output to `notify-approve/scripts/notify.py`.

## Pilot mode: a Plane board

One shared Plane workspace, one project per code repo, with the columns
`Backlog, Todo, In Queue, In Progress, PR, UAT, Escalation, Done, Cancel`. A person puts a card in
Todo; the watcher and the orchestrator move it from there. The scaffold writes `./board` in the work
dir (= `plane_board.py` with this project's options).

```bash
./board setup --name "Widget"            # lists the project, columns, labels and sample card it would create
./board setup --name "Widget" --apply    # creates them; never renames or deletes
AIWF_MODE=pilot bash ~/.hermes/scripts/<slug>-plane-watch.sh --dry-run
```

- Setup leaves one sample card in Backlog: without any card Plane shows an empty page instead of the columns.
  No agent takes cards from Backlog. If it was deleted, `setup --apply` puts it back.
- The job does nothing unless the project's `AIWF_MODE` is `pilot` (wiki and Slack jobs: `sky-team`);
  change it with `ai-workflow-setup/scripts/switch.py`. To try a job early: `AIWF_MODE=pilot bash <job> --dry-run`.
- No `--init`: the board itself says what is waiting. State only remembers what was handed over.
- One card at a time: the next one goes out when nothing is In Progress or PR. Order: priority, then
  oldest. UAT and Escalation do not block the queue.
- A card still In Queue 30 minutes after hand-over (`--retry-after`) is handed over again, with a message.
- A person moves a worked card to Cancel or Backlog, or deletes it -> the orchestrator is told to stop
  and revert. Back to Todo -> it queues again and the inbox file says where it came from.
- `move` refuses what only a person may do (Backlog, Todo, Cancel), Escalation without a question,
  and Done without an approved release that names the card.
- Everyone who can edit the project can start work by moving a card to Todo: keep membership tight.
- `PLANE_API_URL` points both scripts at another server (self-hosted or a fake one in tests).

## How it behaves

- Hands over → inbox file + prompt, prints nothing, marks the items seen.
- Pane missing or Claude Code not running → prints the items (so you get them on Telegram) and does
  **not** mark them seen, so they are retried after `session-recovery` brings the session back.
- Long text is written to the inbox file; the typed prompt stays one line and points to the file,
  because a newline in `send-keys` would submit half a prompt.

## Choosing filters

- Filter the wiki watch to the BA's name when other people edit the same collection all day;
  otherwise the orchestrator gets pinged for its own wiki updates. The orchestrator's own edits
  are made with the API key's user, so filtering on the BA also removes that echo.
- For Slack, `--kinds mention,broadcast,thread` is the quieter choice; add `request` when the
  channel is dedicated to the project and every message is work.

## Testing without real services

`AIWF_SLACK_API`, `AIWF_TELEGRAM_API` (base URLs) and `AIWF_NO_HERMES=1` point the scripts at a
fake or staging server instead of Slack / Telegram / Hermes; `OUTLINE_URL` does the same for the
wiki. The repo's `tests/` use them. Leave them unset on a real host.

## Fixing a watch

- `hermes cron list` shows last run and status; `hermes cron runs <id>` the history.
- Nothing arrives: run the wrapper by hand with `--dry-run`; check the state file under
  `~/.config/ai-workflow/state/` (delete it and `--init` again to reset).
- Prompt typed but not submitted: the pane had a suggestion or copy mode; `tmux_prompt.py` handles
  both, so check the pane name (`tmux list-panes -a`).
