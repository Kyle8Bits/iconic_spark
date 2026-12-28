# Changing the mode and how agents reach the model

Every project has **two independent switches**. Changing one never affects the other; all four combinations work.

| Switch | Answers | Values | Default |
|---|---|---|---|
| **mode** | Where does work come from? | `sky-team`: wiki, Slack · `pilot`: a Plane board | `sky-team` |
| **auth** | How do agents reach the model? | `litellm`: API through the gateway · `subscription`: the machine's Claude plan | `litellm` |

Exact rules and reasons: [`specs/modes.md`](specs/modes.md).

## Commands

```bash
cd ~/work/iconic_spark/.claude/skills/ai-workflow-setup/scripts

python3 switch.py --profile <slug>                       # show both
python3 switch.py --profile <slug> --mode pilot          # to Plane
python3 switch.py --profile <slug> --mode sky-team       # back to wiki / Slack
python3 switch.py --profile <slug> --auth subscription   # to the Claude plan
python3 switch.py --profile <slug> --auth litellm        # back to the API
```

The command checks the target first. If something is missing, it says what and **changes nothing**.

## Changing the mode

**Prepare, once per project:**

1. Put both sources in the profile `<slug>.json`. `"mode"` picks the active one; the other waits:
   ```json
   "mode": "sky-team",
   "branches": {"integration": "uat", "production": "main"},
   "sources": {
     "wiki": {"collection": "<id>", "authors": ["<BA>"], "every": "10m"},
     "slack": null,
     "plane": {"workspace": "<workspace slug>", "project": "WID", "every": "2m"}
   }
   ```
2. Run `python3 scaffold_project.py --profile <slug>`. Existing files are kept; only what is missing is added.
3. With Plane: run `./board setup --name "<name>"` in the work dir, read the list, then add `--apply` to create it.
   It also puts one sample card in Backlog, so that Plane shows the columns; leave it there.
4. Register **both** watchers in cron with the commands step 2 printed. Cron never needs another change.

**Each time:**

1. Let the work in progress finish, or stop it. Switching does not stop agents or move work to the new source.
2. Run `switch.py --profile <slug> --mode ...`.
3. Tell the orchestrator to read its flow skill again (the command prints the sentence to send).

| When you switch to | Know that |
|---|---|
| `pilot` | Cards already in Todo are taken on the first run. Clear Todo first if they should wait. |
| `sky-team` | Wiki / Slack changes made while in `pilot` count as seen. Add `--keep-pending` to receive them too. Cards left on Plane stay where they are. |

Your own edits to the flow are not lost: each mode has its copy (`flow.<mode>.md`), which comes back when you switch back.

Project without UAT: give `integration` and `production` the same branch. The board then has no UAT column and merged is Done.
To merge yourself instead of letting the agent do it, add `"merge": "person"`.
With Telegram set up ([`GETTING-STARTED.md`](GETTING-STARTED.md), part 6) you then get each green PR on your phone with a Merge button.

## Changing auth

| When you switch to | You need |
|---|---|
| `subscription` | `claude auth login` done on the machine that runs the agents |
| `litellm` | `AIWF_LITELLM_URL`, `AIWF_LITELLM_KEY`, `AIWF_OPUS_MODEL`, `AIWF_SONNET_MODEL` in a credentials file |

- It applies from the **next** agent that starts. Running agents keep what they started with.
- The orchestrator always uses the machine's Claude login; this switch does not affect it.
- With `subscription`, agents and orchestrator share one usage limit. When it runs out, both stop.
- Default for all projects: put `AIWF_AUTH=...` in `~/.config/ai-workflow/credentials`. A project's own choice wins over it.
- For one agent only: `run_worker.sh --auth ...`.

## Troubleshooting

| Symptom | What to do |
|---|---|
| `not ready, missing: ...` | Run `scaffold_project.py --profile <slug>` again, then the commands it prints |
| Plane shows an empty page instead of the columns | the project has no card left. `./board setup --apply` puts the sample card back |
| `not ready, the Plane board` | `./board setup` shows the missing columns / labels; add `--apply` |
| `not ready: cannot find the ... flow` | The first heading of the flow part, or `## Project rules`, was renamed in the flow skill. Restore it |
| scaffold says `runs in mode X but the profile says Y` | `"mode"` was edited by hand in the profile. Use `switch.py` |
| Switched, but the watcher takes no work | `switch.py --profile <slug>` shows the mode; `hermes cron list` shows whether that mode's job is registered |
| Changing auth has no effect | `auth: ... (environment)` means `AIWF_AUTH` in the shell wins: `unset AIWF_AUTH` |
