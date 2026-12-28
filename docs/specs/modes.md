# Spec: the two switches `mode` and `auth`

How to use them: [`../MODES.md`](../MODES.md). This file says how the system **must** behave; change it together with the scripts.

## 1. Goals

- A project can change its source of work (`mode`) and how agents reach the model (`auth`) any number of times, one command each.
- The switches do not depend on each other: no command reads one to decide about the other.
- Switching away and back restores the configuration and the hand-edited flow.

Out of scope: two modes at once for one project; moving unfinished work from the wiki to Plane or back;
changing the model or account of the orchestrator session.

## 2. Where they are stored

| | `mode` | `auth` |
|---|---|---|
| Variable | `AIWF_MODE` | `AIWF_AUTH` |
| Live value | `~/.config/ai-workflow/projects/<slug>.creds` | that file, then `~/.config/ai-workflow/credentials` |
| When absent | `sky-team` | `litellm` |
| Read by | watcher wrappers, `check_prereqs.sh`, `switch.py` | `run_worker.sh`, `check_prereqs.sh`, `switch.py` |
| Also written to | `"mode"` in the profile, the flow skill | nothing |

- An environment variable of the same name wins over the files.
- `"mode"` in the profile is the value at setup. If it differs from `AIWF_MODE`, the scaffold stops and points to `switch.py`.
- The orchestrator calls `run_worker.sh` with the project's `--creds`; otherwise the project's own choice would not be read.
- `run_worker.sh` also accepts `keychain:<service>` and `env`; `switch.py` does not set those.

## 3. The four combinations

| | `litellm` | `subscription` |
|---|---|---|
| `sky-team` | wiki/Slack, agents through the gateway (the original) | wiki/Slack, agents on the Claude plan |
| `pilot` | Plane, agents through the gateway | Plane, agents on the Claude plan |

## 4. Changing the mode

Conditions. If one fails, exit with code 1 and change nothing:

1. The profile has the source of the target mode.
2. The watcher wrappers of the target mode exist. `pilot` also needs `./board`, and `./board check` must pass.
3. The current flow part is found in the flow skill: from its first heading to `## Project rules`.
4. To `sky-team` without `--keep-pending`: `--init` of the wiki / Slack watchers works. This writes the watchers'
   "seen" state, the only thing that may already have changed if a later watcher fails.

Then, in this order:

1. Save the current flow part as `flow.<old mode>.md`.
2. Replace it with `flow.<new mode>.md` if there is one, else from the template. Update the Mode and Sources rows and the
   prefixes in the description.
3. Write `"mode"` in the profile.
4. Write `AIWF_MODE`. It comes last because it is what turns the new watcher on and the old one off.

The watchers of both modes stay in cron. A wrapper compares `AIWF_MODE` with its own mode and, if they differ, exits 0
without output. So switching never touches cron, and two sources never hand over work at the same time.

## 5. Changing auth

1. `subscription`: `claude auth status` must pass. `litellm`: all four keys, `AIWF_LITELLM_*` and `AIWF_*_MODEL`, must have
   a value. Values are not printed and the gateway is not called.
2. Write `AIWF_AUTH` in the project creds file. No other line changes and the file stays at mode 600.
3. It applies from the next agent on.

## 6. Mode `pilot`

One shared Plane workspace, one project per code repo. Branch `uat` = Done + UAT, branch `main` = Done.
Tickets and card comments are in English unless a person asks for another language.

| From | To | Who |
|---|---|---|
| Backlog | Todo | a person |
| Todo | In Queue | watcher |
| In Queue | In Progress, Escalation | orchestrator |
| In Progress | PR, Escalation | orchestrator |
| PR | UAT, In Progress, Escalation | orchestrator |
| UAT | Done, In Progress, Escalation | orchestrator |
| Escalation | In Progress | orchestrator (when answered directly in the session) |
| any | Todo, Backlog, Cancel | a person |

- `./board move` refuses every other step. Escalation needs the question. Done needs an `approved` record that names the card.
  This is a guard in the script; anyone with a token can still move cards in Plane.
- Plane's own `Cancelled` / `Canceled` column is used as Cancel.
- The watcher hands over one card at a time, when no card is In Progress or PR. Order: priority, then the older card.
- A card handed over but still In Queue after 30 minutes is handed over again, with a message. Moved back to Todo, it is
  handed over again as soon as its turn comes.
- `board setup --apply`, also run by **Add repo**, makes sure Backlog has one sample card, because Plane hides the columns
  of a project without cards. Agents never take cards from Backlog.
- When a card being worked on is cancelled, moved back to Backlog or deleted, the orchestrator is told to stop before it
  gets another card.
- Orchestrator session not ready: say so once, leave the card, try again on the next run.
- A PROD release is the whole UAT column. A failed card is reverted from `uat` first.

**Without UAT:** the profile gives `integration` and `production` the same branch (for example `dev`). The board has no UAT
column, PR goes straight to Done, and Done means the PR is merged into that branch: `./board move <card> Done --pr <url>`
asks GitHub and only accepts a merged PR of the right repo and branch with the card key in its title or branch name. No
release approval is needed. The orchestrator does not touch other environment branches.

**Who merges:** with `"merge": "person"` in the profile the orchestrator stops at a green PR and waits. Without it, the
orchestrator merges when CI is green. This is a rule in the flow skill, not a technical lock.

**Merge button.** `./ask-merge <card> <pr>` sends the green PR to Telegram; the control page merges when the person taps.

- A tap counts only from `TELEGRAM_APPROVER_ID`, or without it from the person of the private chat `TELEGRAM_CHAT_ID`.
- It merges only the commit the message was about, into the integration branch of the profile, with `ci_checks` green at that
  moment. New commits, a red check or another target branch: no merge, and the orchestrator is told why.
- Never a button for main, master, prod, production, release or live.
- GitHub not reachable: nothing changes and the button stays. Session off or showing a menu: the answer waits for it.
- Works while the control page runs, also when **Pick up cards** is off.

## 7. Verification

| Requirement | Test |
|---|---|
| Four combinations, one switch never changes the other | `test_setup.py` `test_switches_are_independent` |
| There and back keeps hand edits, only one source runs | `test_mode_there_and_back_keeps_edits` |
| Not ready changes nothing | `test_not_ready_changes_nothing` |
| The scaffold does not override the running mode | `test_scaffold_refuses_a_hand_edited_mode` |
| Section 6 | `test_plane.py`; Merge button: `test_merge_button.py` |
