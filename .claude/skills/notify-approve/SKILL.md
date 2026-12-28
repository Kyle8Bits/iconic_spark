---
name: notify-approve
description: Send workflow reports and alerts to Telegram and a Slack channel, and ask a human for approval (PROD release, risky action) with a reaction-based yes/no that a poller turns back into a prompt for the orchestrator. Use this whenever an agent workflow must report a finished request, alert on CI/deploy failure or a dead session, or wait for "duyệt" before going to production; also when setting up the notifier/approval part of a new project, or someone says "bắn alert lên tele và slack", "xin duyệt PROD", "approve bằng reaction".
---

# Notify and approve

Two supporting components of the workflow: the **notifier** (one call, both channels) and the
**approval loop** (ask -> human reacts -> poller hands the answer to the orchestrator). Approvals
by reaction work from a phone in two seconds, which is what makes "PROD only after approval"
bearable in practice.

## Notify

```bash
scripts/notify.py --level info   "CR42 xong: PR #88 merged, UAT live (sha abc123). Wiki: <url>"
scripts/notify.py --level alert  "CI fail trên PR #88 (frontend). Đang xem."
scripts/notify.py --to slack --level info "..."     # one channel only
```

- Telegram goes through `hermes send -t telegram` when Hermes is installed (it already holds the
  bot token), otherwise through the Bot API with `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID`.
- Slack goes to `SLACK_NOTIFY_CHANNEL` with `SLACK_BOT_TOKEN`.
- `--level alert` prefixes the message so it stands out; use it for things a person must look at
  (CI failed twice, deploy failed, session down, quota exhausted on every key).

What to send, so the channels stay worth reading:
- one message when a request is done (what changed, PR, environment + commit, wiki page, open questions)
- alerts as they happen, once each, not on every retry
- nothing for intermediate progress unless someone asked

## Approve

```bash
scripts/ask_approval.py --id prod-CR42 --approver U0456 \
  --workdir ~/work/widget-wt "Release CR42 lên PROD: PR uat->main #90, 3 checks xanh, smoke UAT ok"
scripts/check_approvals.py --workdir ~/work/widget-wt --approver U0456 --pane example:0.0
```

1. `ask_approval.py` posts the request to the approver's DM (or `--channel`), mirrors it to
   Telegram, and records `<workdir>/approvals/<id>.json` with status `pending`.
2. The approver reacts ✅ / 👍 (approve) or ❌ (reject). Only the approver's reaction counts.
3. `check_approvals.py` (cron, every 5 minutes, no model) reads reactions on pending records,
   writes the decision, and types `[approval] <id> APPROVED|REJECTED` into the orchestrator pane.
   Schedule it like a watcher (see `request-watcher`, step 4).
4. The orchestrator continues only on APPROVED. On REJECTED it stops and asks what to change.

Text replies to the DM are not read (that needs extra scopes); corrections go by Telegram or
the channel, where the watcher picks them up.

## Merge from the phone

For a pilot project with `"merge": "person"` the scaffold writes `./ask-merge` in the work dir:

```bash
./ask-merge WID-12 https://github.com/<org>/<repo>/pull/9
```

It checks the PR (open, right branch, names the card, `ci_checks` of the profile green, no conflict), sends it to Telegram
with **Merge** and **Chưa** (not yet) and records `<workdir>/merges/WID-12.json`. The control page (`docs/DASHBOARD.md`)
must be running: it takes the tap, checks everything again, merges that exact commit and types
`[merge] WID-12 MERGED | NOT YET | BLOCKED: why` into the session. A merge on GitHub is noticed too.

- Only the person's own Telegram account counts. For a group chat set `TELEGRAM_APPROVER_ID` (a user id) next to the token.
- No button, only the link: a branch called main, master, prod, production, release or live; Hermes owns the bot.
- `"merge_method": "merge"` in the profile makes a merge commit; the default is `squash`.
- One program at a time may read a bot. Two people need two bots.

## Testing without real services

`AIWF_SLACK_API`, `AIWF_TELEGRAM_API` (base URLs) and `AIWF_NO_HERMES=1` point the scripts at a
fake or staging server instead of Slack / Telegram / Hermes; `OUTLINE_URL` does the same for the
wiki. The repo's `tests/` use them. Leave them unset on a real host.

## Rules

- PROD never moves without a recorded `approved` file for that exact id.
- An approval covers what the message described. If the release changes after approval (new
  commit, extra migration), ask again with a new id.
- Do not put secrets, customer data or full logs in messages; link to the PR, the run or the wiki page.
