#!/usr/bin/env python3
"""Send one message to Telegram and/or the project's Slack channel.

  notify.py [--to telegram,slack] [--level info|alert] [--project EXAMPLE] "message"
  notify.py --to auto "message"      every channel that has its keys
  echo "message" | notify.py --level alert

Exit 0 when every target got it; 1 when at least one failed (the error says which).
Credentials: SLACK_BOT_TOKEN, SLACK_NOTIFY_CHANNEL; Telegram via Hermes or TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aiwf_common import DEFAULT_CREDS, cred, has_hermes, slack, telegram  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("message", nargs="?")
    ap.add_argument("--to", default="telegram,slack")
    ap.add_argument("--level", choices=["info", "alert"], default="info")
    ap.add_argument("--project", default="")
    ap.add_argument("--channel", help="Slack channel id (default SLACK_NOTIFY_CHANNEL)")
    ap.add_argument("--creds", default=DEFAULT_CREDS)
    a = ap.parse_args(argv)
    text = (a.message or sys.stdin.read()).strip()
    if not text:
        ap.error("empty message")
    head = ("[ALERT] " if a.level == "alert" else "") + (f"[{a.project}] " if a.project else "")
    text = head + text

    failed = []
    targets = [t.strip() for t in a.to.split(",") if t.strip()]
    if targets == ["auto"]:
        have = lambda *keys: all(cred(k, a.creds, required=False) for k in keys)
        targets = [n for n, ok in (("telegram", has_hermes() or have("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")),
                                   ("slack", have("SLACK_BOT_TOKEN") and (a.channel or have("SLACK_NOTIFY_CHANNEL")))) if ok]
        if not targets:
            failed.append("neither Telegram nor Slack is set up")
    if "telegram" in targets:
        try:
            telegram(text, a.creds)
        except Exception as e:  # keep going: the other channel may still work
            failed.append(f"telegram: {e}")
    if "slack" in targets:
        try:
            slack("chat.postMessage", cred("SLACK_BOT_TOKEN", a.creds),
                  {"channel": a.channel or cred("SLACK_NOTIFY_CHANNEL", a.creds), "text": text})
        except Exception as e:
            failed.append(f"slack: {e}")
    for f in failed:
        print("send failed -", f, file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
