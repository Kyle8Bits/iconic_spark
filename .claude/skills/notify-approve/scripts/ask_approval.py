#!/usr/bin/env python3
"""Ask a person to approve something by reacting in Slack; mirror the ask to Telegram.

  ask_approval.py --id prod-CR42 --approver U0456 --workdir ~/work/widget-wt "what needs approval"
  ask_approval.py --id prod-CR42 --workdir ~/work/widget-wt --status

Posts to the approver's DM (or --channel), records <workdir>/approvals/<id>.json as pending.
check_approvals.py turns the approver's ✅/❌ reaction into a decision.
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aiwf_common import DEFAULT_CREDS, cred, slack, telegram  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="?")
    ap.add_argument("--id", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--approver", help="Slack user id; the DM goes there")
    ap.add_argument("--channel", help="post in this channel instead of a DM")
    ap.add_argument("--project", default="")
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--creds", default=DEFAULT_CREDS)
    a = ap.parse_args(argv)

    folder = Path(a.workdir).expanduser() / "approvals"
    path = folder / f"{a.id}.json"
    if a.status:
        print(path.read_text() if path.exists() else f"no approval {a.id}")
        return 0
    if not a.what:
        ap.error("say what needs approval")
    if path.exists() and json.loads(path.read_text()).get("status") == "pending":
        sys.exit(f"{a.id} is already pending; wait for it or use a new id")
    target = a.channel or a.approver
    if not target:
        ap.error("give --approver or --channel")

    tag = f"[{a.project}] " if a.project else ""
    text = (f"*{tag}Cần duyệt* (`{a.id}`)\n{a.what}\n\n"
            "Thả ✅ = duyệt · ❌ = không duyệt. Muốn sửa gì thì nhắn lại trong kênh dự án.")
    d = slack("chat.postMessage", cred("SLACK_BOT_TOKEN", a.creds), {"channel": target, "text": text})
    folder.mkdir(parents=True, exist_ok=True)
    rec = {"id": a.id, "channel": d["channel"], "ts": d["ts"], "what": a.what, "approver": a.approver,
           "status": "pending", "asked_at": datetime.datetime.now().isoformat(timespec="seconds")}
    path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    if not a.no_telegram:
        try:
            telegram(f"{tag}Cần duyệt ({a.id}): {a.what}\n-> thả ✅/❌ trên Slack")
        except Exception as e:
            print("telegram mirror failed:", e, file=sys.stderr)
    print(f"asked {a.id}; waiting for a reaction")
    return 0


if __name__ == "__main__":
    sys.exit(main())
