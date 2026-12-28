"""Shared helpers for notify-approve scripts: credentials, Slack and Telegram calls. Never prints secrets."""
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_CREDS = os.environ.get("AIWF_CREDS", "~/.config/ai-workflow/credentials")
# API bases are overridable so tests can point them at a local fake server
SLACK_API = os.environ.get("AIWF_SLACK_API", "https://slack.com/api")
TELEGRAM_API = os.environ.get("AIWF_TELEGRAM_API", "https://api.telegram.org")


def cred(key, path=DEFAULT_CREDS, required=True):
    if os.environ.get(key):
        return os.environ[key]
    for one in str(path).split(":"):  # "project.creds:shared" - first file that has the key wins
        p = Path(os.path.expanduser(one))
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                k, _, v = line.partition("=")
                if k.strip() == key and v.strip():
                    return v.strip().strip("'\"")
    if required:
        sys.exit(f"missing {key} (env or {path})")
    return ""


def slack(method, token, payload=None, **params):
    url = f"{SLACK_API}/{method}"
    if payload is None:
        req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                     headers={"Authorization": "Bearer " + token})
    else:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={"Authorization": "Bearer " + token,
                                              "Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=25) as r:
        d = json.load(r)
    if not d.get("ok"):
        raise RuntimeError(f"slack {method}: {d.get('error')}")
    return d


def telegram(text, creds=DEFAULT_CREDS):
    """Hermes first (it owns the bot token), Bot API as fallback."""
    hermes = shutil.which("hermes") or os.path.expanduser("~/.local/bin/hermes")
    if os.path.exists(hermes) and not os.environ.get("AIWF_NO_HERMES"):
        r = subprocess.run([hermes, "send", "-t", "telegram", "-q", text], capture_output=True, text=True)
        if r.returncode == 0:
            return
    tok, chat = cred("TELEGRAM_BOT_TOKEN", creds), cred("TELEGRAM_CHAT_ID", creds)
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    with urllib.request.urlopen(f"{TELEGRAM_API}/bot{tok}/sendMessage", data=data, timeout=25) as r:
        if not json.load(r).get("ok"):
            raise RuntimeError("telegram sendMessage failed")
