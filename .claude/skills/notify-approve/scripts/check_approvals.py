#!/usr/bin/env python3
"""Turn the approver's reaction on pending approvals into decisions (run from cron, no model).

  check_approvals.py --workdir ~/work/widget-wt [--approver U0456] [--pane example:0.0]

For each approvals/*.json with status pending: reads reactions, records approved/rejected.
With --pane: types "[approval] <id> APPROVED|REJECTED (...)" into the orchestrator pane and prints
nothing; if the pane is not ready, prints the decisions so cron delivers them instead.
Token: SLACK_BOT_TOKEN (needs reactions:read); SLACK_USER_TOKEN is tried if the bot cannot read the DM.
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "request-watcher" / "scripts"))
from aiwf_common import DEFAULT_CREDS, cred, slack  # noqa: E402

YES = {"white_check_mark", "heavy_check_mark", "+1", "ballot_box_with_check", "ok_hand"}
NO = {"x", "no_entry", "-1", "no_entry_sign", "negative_squared_cross_mark"}


def reactions(rec, creds):
    for key in ("SLACK_BOT_TOKEN", "SLACK_USER_TOKEN"):
        tok = cred(key, creds, required=False)
        if not tok:
            continue
        try:
            return slack("reactions.get", tok, channel=rec["channel"], timestamp=rec["ts"]).get("message", {}).get("reactions", [])
        except RuntimeError:
            continue
    raise RuntimeError("cannot read reactions (check reactions:read scope)")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--approver", help="only this user's reactions count (default: the one recorded)")
    ap.add_argument("--pane")
    ap.add_argument("--creds", default=DEFAULT_CREDS)
    a = ap.parse_args(argv)
    folder = Path(a.workdir).expanduser() / "approvals"
    if not folder.is_dir():
        return 0
    lines = []
    for path in sorted(folder.glob("*.json")):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if rec.get("status") != "pending":
            continue
        who = a.approver or rec.get("approver")
        mine = {r["name"].split("::")[0] for r in reactions(rec, a.creds) if not who or who in r.get("users", [])}
        status = "rejected" if mine & NO else "approved" if mine & YES else None
        if not status:
            continue
        rec["status"], rec["decided_at"] = status, datetime.datetime.now().isoformat(timespec="seconds")
        path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        lines.append(f"[approval] {rec['id']} {status.upper()} (\"{rec.get('what', '')[:80]}\")")
    if not lines:
        return 0
    if a.pane:
        import tmux_prompt
        code, reason = tmux_prompt.pane_state(a.pane)
        if code == 0:
            tmux_prompt.send(a.pane, " ; ".join(lines))
            return 0
        print(f"Không giao được cho {a.pane}: {reason}")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
