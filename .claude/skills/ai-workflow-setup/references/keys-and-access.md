# Keys per component, and how to get each one

Names only. Values never go into a repo, a prompt, a log, a wiki page or a chat message.

## Contents
- Where keys are stored (and how to put a value there without the AI seeing it)
- Table: component -> key -> scope -> store
- How to get each key (step by step)
- LiteLLM: how the key pool works
- Rules

## Where keys are stored

| Store | For | How a person puts a value in (the AI never types it) |
|---|---|---|
| macOS keychain | tokens tools read in the GUI/tmux session | `security add-generic-password -a "$USER" -s <name> -w` (asks for the value, hidden, not in shell history) |
| `~/.config/ai-workflow/credentials` (chmod 600) | keys several projects share | open it in an editor and fill `KEY=value` |
| `~/.config/ai-workflow/projects/<slug>.creds` (chmod 600) | keys of one project | same; the scaffold creates it with empty `KEY=` lines |
| `gh auth login` keyring | GitHub | interactive login |
| Hermes config | Telegram bot | `hermes setup` / gateway config |
| deploy platform env vars | the app's own secrets | Render / Vercel dashboard; never on the agent host |

The AI checks with `check_prereqs.sh`, which prints only SET / MISSING.

## Component -> key

| Component | Key (name) | Scope / permission | Store | Needed when |
|---|---|---|---|---|
| Orchestrator (Git, PR, merge) | GitHub login | `repo`, `workflow`, `read:org`; SSO-authorised for the org | `gh auth` | always |
| Watcher (wiki) + wiki result pages | `OUTLINE_URL`, `OUTLINE_API_KEY` | user that can read/write the project collection | shared credentials | source = wiki |
| Watcher (Slack) + replies | `SLACK_BOT_TOKEN` (`xoxb-`) | `channels:history`, `groups:history`, `chat:write`, `users:read`, `reactions:read`, `files:read`; bot invited to the channel | shared credentials | source = Slack, or Slack notifications |
| Approvals by DM reaction | `SLACK_USER_TOKEN` (`xoxp-`) | `reactions:read`, `im:history` of the approver | project creds | approvals via DM |
| Notifier (Slack) | `SLACK_NOTIFY_CHANNEL` | channel id (not secret) | project creds | always |
| Notifier (Telegram) | Hermes bot, or `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` | bot can message the approver/group | Hermes config / shared credentials | always |
| Claude agents (model calls) | `AIWF_AUTH` | `litellm` (default) or `subscription`; not secret | shared or project creds | agents use the Claude subscription |
| | `AIWF_LITELLM_URL`, `AIWF_OPUS_MODEL`, `AIWF_SONNET_MODEL` | — | shared credentials | `litellm` |
| | `AIWF_LITELLM_KEY` | virtual key, one per project, budget + model allowlist | project creds | `litellm` |
| | `claude-oauth-<account>` (fallback) | Claude subscription token | keychain | only without LiteLLM |
| Deploy check / deploy (Render) | `render-api-key` | account API key (read deploys; trigger deploys if autoDeploy is off) | keychain | deploys to Render |
| Deploy (Vercel) | `vercel-token` | token scoped to the team that owns the project | keychain | deploys to Vercel |
| QA agent on UAT | `<slug>-uat-<role>` | seed/test accounts only | keychain | QA with login |
| Requirement docs on Drive | `<SLUG>_DRIVE_SA_FILE` (path) | service account with Viewer on the shared folder | project creds (path), JSON file chmod 600 outside repos | source includes Drive |
| Plane board (watcher, `./board`) | `PLANE_API_TOKEN` | personal API token of a member of the project; admin of the workspace to run `./board setup` | shared credentials, or keychain `plane-api-token` | pilot mode |
| Mode of the project | `AIWF_MODE` | `sky-team` or `pilot`, written by the scaffold, changed with `switch.py`; not secret | project creds | always |
| Recovery | none | — | — | — |

## How to get each key

**GitHub.** The account must be a member of the org with write access to the repo. Then
`gh auth login` -> GitHub.com -> HTTPS -> login with browser; if the org uses SSO, click
"Authorize" for the org in the browser step. Check with `gh auth status` inside the tmux session
(the keychain is locked over plain SSH).

**Outline (wiki).** Wiki -> avatar -> Settings -> API & Apps (API Keys) -> New API key, name it
`agent-<host>`. Copy once into `OUTLINE_API_KEY`; `OUTLINE_URL` is the wiki base URL. Use an account
that is a member of the project collections (private collections need explicit membership).

**Slack bot token.** api.slack.com/apps -> Create New App (from scratch) in the workspace ->
OAuth & Permissions -> Bot Token Scopes: add the scopes in the table -> Install to Workspace (an
admin may need to approve) -> copy "Bot User OAuth Token" (`xoxb-`). In each project channel:
`/invite @<bot name>` (private channels too). Channel id: channel name -> About -> bottom.
Member id of a person: profile -> ⋯ -> Copy member ID.

**Slack user token** (approval reactions on DMs). Same app -> OAuth & Permissions -> User Token
Scopes: `reactions:read`, `im:history` -> Reinstall -> the approver authorises -> copy
"User OAuth Token" (`xoxp-`). Store it only in the project creds file of that project.

**Telegram.** With Hermes: `hermes setup` and follow the Telegram step; `hermes send -t telegram "test"`.
Without Hermes: @BotFather -> `/newbot` -> name -> copy the token. Send any message to the bot,
then open `https://api.telegram.org/bot<token>/getUpdates` once and read `chat.id` (a group id
starts with `-100`).

**LiteLLM virtual key.** Done by the gateway admin (skill `llm-gateway`): one key per project with
a budget and a model allowlist (the Opus and Sonnet aliases), via the admin UI (`<gateway>/ui` ->
Virtual Keys -> Create) or the `/key/generate` API with the master key. Hand the key over in a way
that leaves no trace (the admin types it into the project creds file, or a one-time secret link).
`AIWF_OPUS_MODEL` / `AIWF_SONNET_MODEL` are the model names the gateway exposes.

**Claude subscription** (no gateway). `claude auth login` once on the host, then put
`AIWF_AUTH=subscription` in the shared or project credentials file. Nothing else to store; agents
share the usage limit of that account with the orchestrator.

**Claude OAuth token** (fallback only, a separate account per agent). `claude setup-token` on a machine with a browser, log in
with the subscription account, copy the token, store it in the keychain as `claude-oauth-<account>`.

**Render.** dashboard.render.com -> avatar -> Account Settings -> API Keys -> Create API Key ->
store as `render-api-key`. Service ids (`srv-...`) are in each service's URL; put them in the
profile, they are not secret.

**Vercel.** vercel.com -> avatar -> Account Settings -> Tokens -> Create, scope = the team that
owns the project, expiry as policy allows -> store as `vercel-token`. The account must be a member
of the team, or git-triggered deploys are blocked (then deploy by API with this token).

**Google Drive service account.** console.cloud.google.com -> IAM & Admin -> Service Accounts ->
Create -> no roles needed -> Keys -> Add key -> JSON. Save the file outside every repo,
`chmod 600`, put its path in `<SLUG>_DRIVE_SA_FILE`. Share the Drive folder with the service
account's email as Viewer.

**Plane.** app.plane.so -> Profile settings -> API tokens -> Add token -> `PLANE_API_TOKEN`, or the keychain:
`security add-generic-password -a "$USER" -s plane-api-token -w`. A separate Plane account for the agents
keeps their moves and comments apart from yours; with a shared account, comments start with `[agent]`.

**UAT test accounts.** From the project's seed data or the wiki page that lists demo/UAT accounts.
Store each as `<slug>-uat-<role>` in the keychain. Never PROD users.

## LiteLLM: how the key pool works

The agents hold one virtual key per project. The gateway maps `opus` / `sonnet` to model groups,
each group has several provider keys; when one returns a quota or rate-limit error the gateway
retries the next. So "hết quota -> đổi key" is configured once on the gateway, not on each agent
host. `agent-workers/scripts/run_worker.sh` sets for each agent:

```
ANTHROPIC_BASE_URL=$AIWF_LITELLM_URL
ANTHROPIC_AUTH_TOKEN=$AIWF_LITELLM_KEY
ANTHROPIC_DEFAULT_OPUS_MODEL=$AIWF_OPUS_MODEL
ANTHROPIC_DEFAULT_SONNET_MODEL=$AIWF_SONNET_MODEL
```

## Rules

- Never `cat`, `echo` or print a token, also not "to check it is set": use `check_prereqs.sh`.
- The AI asks a person to enter values; it does not ask for the value in chat.
- Never commit a credentials file; rotate any key that appeared in a log, a screenshot or a chat.
