#!/usr/bin/env python3
"""Ask a person on Telegram to merge a green pull request, with a Merge button.

  merge_button.py --repo acme/widget --base dev --checks ci --workdir ~/work/widget-wt WID-12 <PR url>

Called through ./ask-merge in the work dir. It refuses a PR that is not ready, sends the message and records
<workdir>/merges/<card>.json. The control page (scripts/dashboard.py) listens for the answer with Merges below:
it merges, and types "[merge] <card> MERGED | NOT YET | BLOCKED: why" into the orchestrator session.

A tap counts only from the person's own Telegram account, for the commit the message was about, and only while the
PR is still open, green and aimed at --base. There is no button for a production branch (PROTECTED), for a group
chat without TELEGRAM_APPROVER_ID, or when Hermes owns the bot; the message then holds the link only.
"""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent / "request-watcher" / "scripts")]
from aiwf_common import DEFAULT_CREDS, cred, has_hermes, telegram, telegram_api  # noqa: E402

PROTECTED = {"main", "master", "prod", "production", "release", "live"}
FIELDS = "number,state,isDraft,baseRefName,headRefName,headRefOid,title,url,mergeable,statusCheckRollup"
KEEP = 14 * 86400  # seconds an unanswered request is followed


class GitHubError(Exception):
    """GitHub could not be asked; nothing is known about the PR."""


def gh(*args):
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=90)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitHubError(type(e).__name__)
    if r.returncode:
        raise GitHubError((r.stderr or r.stdout).strip()[-200:] or f"gh failed ({r.returncode})")
    return r.stdout


def look(url):
    try:
        return json.loads(gh("pr", "view", url, "--json", FIELDS))
    except ValueError:
        raise GitHubError("unexpected answer from gh")


def checks_problem(rollup, wanted):
    """Why the checks do not allow a merge, or "". Without names in the profile every check counts."""
    seen = {}
    for c in rollup or []:
        seen.setdefault(c.get("name") or c.get("context") or "?", []).append((c.get("conclusion") or c.get("state") or "PENDING").upper())
    for name in wanted or seen:
        got = set(seen.get(name, []))
        if not got:
            return f"check {name} has not reported" + (" (the names come from ci_checks in the project profile)" if wanted else "")
        if got - {"SUCCESS", "NEUTRAL", "SKIPPED"}:
            return f"check {name} is not green"
        if wanted and "SUCCESS" not in got:
            return f"check {name} was skipped"
    return ""


def problem(pr, repo, base, card, wanted):
    """Why this PR must not be merged now, or ""."""
    if not re.fullmatch(rf"https://github\.com/{re.escape(repo)}/pull/\d+", pr["url"], re.I):
        return f"it is not a pull request of {repo}"
    if pr["state"] != "OPEN":
        return f"it is {pr['state'].lower()}"
    if pr["baseRefName"] != base:
        return f"it goes into {pr['baseRefName']}, not {base}"
    if not re.search(rf"(?<![\w-]){re.escape(card)}(?![\w])", f"{pr['title']} {pr['headRefName']}", re.I):
        return f"neither its title nor its branch names {card}"
    if pr["isDraft"]:
        return "it is a draft"
    if pr["mergeable"] == "CONFLICTING":
        return f"it conflicts with {base}"
    return checks_problem(pr["statusCheckRollup"], wanted)


def approver(creds):
    """Telegram user id whose taps count. A private chat has the id of the person; a group needs it named."""
    chat = cred("TELEGRAM_CHAT_ID", creds, required=False)
    return cred("TELEGRAM_APPROVER_ID", creds, required=False) or ("" if chat.startswith("-") else chat)


def no_button(base, creds):
    if base.lower() in PROTECTED:
        return f"{base} counts as a production branch"
    if has_hermes():
        return "Hermes reads this bot's messages"
    if not approver(creds):
        return "a group chat needs TELEGRAM_APPROVER_ID"
    return ""


def save(path, rec):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(path)


def read(path):
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
        return rec if isinstance(rec, dict) and rec.get("card") and rec.get("url") else None
    except (OSError, ValueError):
        return None


def close_message(rec, line, creds):
    """Take the buttons off and say what happened. The result does not depend on it."""
    if not rec.get("message"):
        return
    try:
        telegram_api("editMessageText", creds, chat_id=rec["chat"], message_id=rec["message"], text=f"{rec['text']}\n\n{line}")
    except Exception:
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("card", type=str.upper)
    ap.add_argument("url")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--base", required=True, help="the integration branch")
    ap.add_argument("--checks", action="append", default=[], help="a check that must be green; repeatable")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--project", default="")
    ap.add_argument("--creds", default=DEFAULT_CREDS)
    a = ap.parse_args(argv)
    if not re.fullmatch(r"[A-Z][A-Z0-9]*-\d+", a.card):
        ap.error("the card key looks like WID-12")
    if not re.fullmatch(rf"https://github\.com/{re.escape(a.repo)}/pull/\d+", a.url, re.I):
        ap.error(f"give the link of a pull request of {a.repo}")
    if not has_hermes() and not (cred("TELEGRAM_BOT_TOKEN", a.creds, required=False) and cred("TELEGRAM_CHAT_ID", a.creds, required=False)):
        sys.exit("Telegram is not set up; tell the person in this session that the PR waits for them")
    try:
        pr = look(a.url)
    except GitHubError as e:
        sys.exit(f"cannot read the PR: {e}")
    why = problem(pr, a.repo, a.base, a.card, a.checks)
    if why:
        sys.exit(f"not asked: {why}")
    path = Path(a.workdir).expanduser() / "merges" / f"{a.card}.json"
    old = read(path)
    if old and old["status"] == "pending":
        if old["head"] == pr["headRefOid"] and old["url"] == pr["url"]:
            print(f"{a.card} was already asked for this commit; wait for the answer")
            return 0
        close_message(old, "Đã có bản mới, xem tin sau.", a.creds)

    tag = f"[{a.project}] " if a.project else ""
    ci = ", ".join(a.checks) + " xanh" if a.checks else "xanh" if pr["statusCheckRollup"] else "repo này không có check nào"
    text = f"{tag}{a.card}: PR sẵn sàng merge vào {a.base}\n{pr['title']}\n{pr['url']}\nCI: {ci}. Commit {pr['headRefOid'][:8]}."
    rec = {"card": a.card, "url": pr["url"], "head": pr["headRefOid"], "status": "pending", "told": False, "asked": time.time(), "text": text}
    plain = no_button(a.base, a.creds)
    try:
        if plain:
            telegram(text + "\nMerge trên GitHub.", a.creds)
        else:
            rec["token"] = secrets.token_urlsafe(12)
            keys = [[{"text": "✅ Merge", "callback_data": f"{rec['token']}:y"}, {"text": "❌ Chưa", "callback_data": f"{rec['token']}:n"}]]
            sent = telegram_api("sendMessage", a.creds, chat_id=cred("TELEGRAM_CHAT_ID", a.creds), text=text,
                                reply_markup=json.dumps({"inline_keyboard": keys}))
            rec.update(message=sent["message_id"], chat=sent["chat"]["id"])
    except Exception as e:
        sys.exit(f"Telegram did not take the message ({e}); tell the person in this session")
    save(path, rec)
    print(f"asked for {a.card}" + (f" without a button: {plain}. The person merges on GitHub" if plain else "") + "; the answer comes as a [merge] prompt")
    return 0


class Merges:
    """The listening side. `projects()` gives {slug: {"dir", "repo", "base", "checks", "method", "creds"}};
    `tell(slug, text)` types into the session and says whether it could; `note(slug, text)` logs."""

    def __init__(self, projects, tell, note):
        self.projects, self.tell, self.note = projects, tell, note
        self.offset, self.looked, self.failing = {}, {}, {}

    def records(self):
        for slug, p in self.projects().items():
            for path in sorted((Path(p["dir"]) / "merges").glob("*.json")):
                rec = read(path)
                if rec and (not rec.get("told") or rec["status"] == "declined") and time.time() - rec.get("asked", 0) < KEEP:
                    yield slug, p, path, rec

    def settle(self, slug, p, path, rec, status, prompt, line):
        rec.update(status=status, prompt=prompt, told=False)
        save(path, rec)
        close_message(rec, line, p["creds"])
        self.note(slug, prompt)
        self.pass_on(slug, path, rec)

    def pass_on(self, slug, path, rec):
        if self.tell(slug, rec["prompt"]):
            rec["told"] = True
            save(path, rec)

    def step(self, wait=10):
        """One round. True when it listened, False when there was nothing to wait for."""
        bots = {}
        for slug, p, path, rec in list(self.records()):
            if rec.get("prompt") and not rec["told"]:
                self.pass_on(slug, path, rec)
            if rec["status"] in ("pending", "declined") and time.time() - self.looked.get(path, 0) >= 60:
                self.looked[path] = time.time()
                self.follow(slug, p, path, rec)
            if rec["status"] == "pending" and rec.get("token"):
                bots.setdefault(cred("TELEGRAM_BOT_TOKEN", p["creds"], required=False), p["creds"])
        bots.pop("", None)
        for bot, creds in bots.items():
            try:
                updates = telegram_api("getUpdates", creds, wait + 15, timeout=wait if len(bots) == 1 else 1, offset=self.offset.get(bot, 0),
                                       allowed_updates='["callback_query"]')
                self.failing.pop(bot, None)
            except Exception as e:
                if self.failing.get(bot) != str(e):  # once, not every few seconds
                    self.failing[bot] = str(e)
                    self.note("", f"Telegram buttons do not work now: {e}")
                time.sleep(min(wait, 5))
                continue
            for u in updates:
                self.offset[bot] = u["update_id"] + 1
                if "callback_query" in u:
                    self.tapped(u["callback_query"], creds, bot)
        return bool(bots)

    def follow(self, slug, p, path, rec):
        """The person may also merge or close on GitHub, or the agent may push again."""
        try:
            pr = look(rec["url"])
        except GitHubError:
            return
        if pr["state"] == "MERGED":
            self.settle(slug, p, path, rec, "merged", f"[merge] {rec['card']} MERGED on GitHub: {rec['url']}. Go on with the flow.", "✅ Đã merge trên GitHub.")
        elif pr["state"] == "CLOSED":
            self.settle(slug, p, path, rec, "closed", f"[merge] {rec['card']} BLOCKED: the PR was closed without a merge: {rec['url']}. "
                        "Ask the person here what to do.", "PR đã bị đóng, không merge.")
        elif pr["headRefOid"] != rec["head"] and rec["status"] == "pending":
            self.stale(slug, p, path, rec)

    def stale(self, slug, p, path, rec):
        self.settle(slug, p, path, rec, "stale", f"[merge] {rec['card']} BLOCKED: there are new commits since the question. "
                    "When the checks are green, run ./ask-merge again.", "Có commit mới, nút này hết hiệu lực. Chờ tin sau.")

    def tapped(self, q, creds, bot):
        def answer(text):
            try:
                telegram_api("answerCallbackQuery", creds, callback_query_id=q["id"], text=text)
            except Exception:
                pass  # an old tap can no longer be answered; it still counts
        token, _, choice = str(q.get("data", "")).rpartition(":")
        for slug, p, path, rec in self.records():
            if (token and rec.get("token") and secrets.compare_digest(rec["token"].encode(), token.encode()) and rec["status"] == "pending"
                    and cred("TELEGRAM_BOT_TOKEN", p["creds"], required=False) == bot):
                break
        else:
            return answer("Nút này đã hết hiệu lực.")
        where = q.get("message") or {}
        if (str(q["from"]["id"]) != approver(p["creds"]) or where.get("message_id") != rec["message"]
                or (where.get("chat") or {}).get("id") != rec["chat"]):
            self.note(slug, f"{rec['card']}: a tap from another Telegram account was ignored")
            return answer("Bạn không có quyền duyệt PR này.")
        if choice == "n":
            answer("Đã ghi nhận: chưa merge.")
            return self.settle(slug, p, path, rec, "declined", f"[merge] {rec['card']} NOT YET: the person does not want to merge {rec['url']} now. "
                               "Wait for their comments on the PR or here.", "❌ Chưa merge. Ghi nhận xét trên PR hoặc nhắn trong session.")
        if choice != "y":
            return answer("Nút này đã hết hiệu lực.")
        answer("Đang merge…")
        self.merge(slug, p, path, rec)

    def merge(self, slug, p, path, rec):
        try:
            pr = look(rec["url"])
            if pr["state"] != "OPEN":
                return self.follow(slug, p, path, rec)
            if pr["headRefOid"] != rec["head"]:
                return self.stale(slug, p, path, rec)
            why = problem(pr, p["repo"], p["base"], rec["card"], p["checks"]) or no_button(p["base"], p["creds"])
            if why:
                return self.settle(slug, p, path, rec, "blocked", f"[merge] {rec['card']} BLOCKED: {why}. Fix it, then run ./ask-merge again.",
                                   f"Chưa merge: {why}.")
            gh("pr", "merge", rec["url"], "--squash" if p["method"] == "squash" else "--merge", "--match-head-commit", rec["head"])
            if look(rec["url"])["state"] != "MERGED":
                raise GitHubError("GitHub took the request but has not merged yet")
        except GitHubError as e:  # the buttons stay, so the person can try again
            self.note(slug, f"{rec['card']} was not merged: {e}")
            try:
                telegram_api("sendMessage", p["creds"], chat_id=rec["chat"], text=f"{rec['card']}: chưa merge được. {e}\nBấm lại Merge, hoặc merge trên GitHub: {rec['url']}")
            except Exception:
                pass
            return
        self.settle(slug, p, path, rec, "merged", f"[merge] {rec['card']} MERGED: {rec['url']}. Go on with the flow.", f"✅ Đã merge vào {p['base']}.")


if __name__ == "__main__":
    sys.exit(main())
