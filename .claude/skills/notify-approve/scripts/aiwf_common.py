"""Shared helpers for notify-approve scripts: credentials, Slack and Telegram calls. Never prints secrets."""
import json
import os
import shutil
import subprocess
import sys
import urllib.error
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


def hermes_bin():
    return shutil.which("hermes") or os.path.expanduser("~/.local/bin/hermes")


def has_hermes():
    return os.path.exists(hermes_bin()) and not os.environ.get("AIWF_NO_HERMES")


def telegram_api(call, creds=DEFAULT_CREDS, wait=25, **params):
    """One Bot API call; gives its result. An error never holds the address, because the token is in it."""
    data = urllib.parse.urlencode(params).encode()
    try:
        with urllib.request.urlopen(f"{TELEGRAM_API}/bot{cred('TELEGRAM_BOT_TOKEN', creds)}/{call}", data=data, timeout=wait) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"telegram {call}: HTTP {e.code}") from None
    except (OSError, ValueError) as e:
        raise RuntimeError(f"telegram {call}: {type(e).__name__}") from None
    if not d.get("ok"):
        raise RuntimeError(f"telegram {call} failed")
    return d.get("result")


def telegram(text, creds=DEFAULT_CREDS):
    """Hermes first (it owns the bot token), Bot API as fallback."""
    if has_hermes():
        r = subprocess.run([hermes_bin(), "send", "-t", "telegram", "-q", text], capture_output=True, text=True)
        if r.returncode == 0:
            return
    telegram_api("sendMessage", creds, chat_id=cred("TELEGRAM_CHAT_ID", creds), text=text)
