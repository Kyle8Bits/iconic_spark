#!/usr/bin/env python3
"""Local control page: the machine, tmux sessions, repos on the kit, how agents reach the model.

  python3 scripts/dashboard.py [--port 8787]     run the page; it prints the link to open
  python3 scripts/dashboard.py --link            print the address of the running page again
  python3 scripts/dashboard.py --set-password    choose the password, kept in .env of this folder

- It listens on 127.0.0.1 only. Other accounts of this machine can reach the port, so the page asks for the
  password. Without a password the link holds a key; a new key is made at every start and kept in a file
  only you can read.
- A browser stays signed in for 30 days, until the program restarts or the password changes.
- Standard library only; it calls no model.
- "Pick up cards" runs the project's watcher every 2 minutes while this program runs. It is off
  each time the program starts, so nothing begins to work (and use tokens) by surprise.
- While a pull request waits for the person, it listens for the Merge button on Telegram (merge_button.py).
- Status links (status_page.py) are served on a second local port, the only one that may be published.
- Closing this program stops nothing else: tmux sessions and agents go on.
"""
import argparse
import getpass
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
SKILLS = KIT / ".claude" / "skills"
SETUP = SKILLS / "ai-workflow-setup" / "scripts"
sys.path[:0] = [str(SETUP), str(SKILLS / "request-watcher" / "scripts"), str(SKILLS / "notify-approve" / "scripts")]
import merge_button  # noqa: E402
import plane_board as pb  # noqa: E402
import scaffold_project as sp  # noqa: E402
import status_page  # noqa: E402
import switch  # noqa: E402
import tmux_prompt  # noqa: E402

PROFILES = Path(os.environ.get("AIWF_PROFILES", sp.ASSETS / "profiles"))
ENV = Path(os.environ.get("AIWF_DASHBOARD_ENV", KIT / ".env"))
STATUS_URL = "AIWF_STATUS_URL"  # in .env: the public https address that leads to the status port
PASSWORD, SHORTEST = "AIWF_DASHBOARD_PASSWORD", 8  # its name in .env, and the fewest characters
WATCH_EVERY, BOARD_EVERY, CARDS_EVERY = 120, 45, float(os.environ.get("AIWF_CARDS_EVERY") or 30)
LIVE_LINK = "Watch live:"
SHELLS = tmux_prompt.SHELLS
KEYS = {"Enter", "Escape", "Up", "Down", "Left", "Right", "Tab", "BTab", "BSpace", "Space", "C-c"}
MODEL_FIELDS = {"url": "AIWF_LITELLM_URL", "key": "AIWF_LITELLM_KEY", "opus": "AIWF_OPUS_MODEL", "sonnet": "AIWF_SONNET_MODEL"}
FONTS = {f.name: f for f in Path(__file__).with_name("fonts").glob("*.woff2")}
AGENTS = {"claude", "codex", "gemini", "opencode", "aider", "cursor-agent", "copilot", "amp", "goose"}
RUNNERS = re.compile(r"(node|bun|deno|python[\d.]*|sh|bash|zsh)$", re.I)  # programs that run an agent written as a script
LOGO = {"/logo.svg": "image/svg+xml", "/logo.png": "image/png"}
SHOWN = ["Todo", "In Queue", "In Progress", "PR", "UAT", "Escalation"]


class Refused(Exception):
    """A request that cannot be done; the text is for the person."""


def tmux(*args):
    return tmux_prompt.run(*args)


def sh(*cmd, timeout=600, **kw):
    try:
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout, **kw)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def projects():
    """slug -> work dir, from sessions.conf."""
    conf, out = sp.CONFIG / "sessions.conf", {}
    for line in conf.read_text(encoding="utf-8").splitlines() if conf.is_file() else []:
        parts = line.split("|")
        if len(parts) >= 3 and re.fullmatch(r"[\w-]+", parts[0]):
            out[parts[0]] = Path(parts[1]).expanduser()
    return out


def profile(slug):
    f = PROFILES / f"{slug}.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def session_state(slug):
    """running (a program is in the pane), shell (Claude is not running), off."""
    if tmux("has-session", "-t", "=" + slug).returncode:
        return "off"
    # read only: tmux_prompt.pane_state would throw a person out of scroll mode
    cmd = tmux("display-message", "-p", "-t", f"{slug}:0.0", "#{pane_current_command}").stdout.strip()
    return "shell" if cmd in SHELLS or not cmd else "running"


def agents(workdir):
    out = []
    for f in sorted(workdir.glob("*.pid"), key=lambda p: p.stat().st_mtime, reverse=True)[:12]:
        try:
            pid = int(f.read_text().strip())
        except ValueError:
            continue
        # a pid can be reused after a reboot: only a claude process counts as this agent
        info = subprocess.run(["ps", "-o", "etime=,command=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        alive = "claude" in info
        report = workdir / f"{f.stem}-report.md"
        lines = report.read_text(encoding="utf-8", errors="replace").splitlines()[:1] if report.is_file() else []
        out.append({"id": f.stem, "pid": pid, "alive": alive, "time": info.split()[0] if alive else "",
                    "report": lines[0][:160] if lines else ("" if alive else "no report")})
    return out


def number(pattern, text, default=0.0):
    m = re.search(pattern, text)
    return float(m.group(1)) if m else default


def cpu_and_memory():
    """(cpu %, used bytes, total bytes, swap bytes, pressure) of the whole machine."""
    if sys.platform == "darwin":
        # the first sample of top is since boot, the second one is now
        cpu = 100 - float((re.findall(r"([\d.]+)% idle", sh("top", "-l", "2", "-n", "0", "-s", "1")[1]) or ["100"])[-1])
        vm = sh("vm_stat")[1]
        page = number(r"page size of (\d+)", vm, 4096)
        pages = {k: number(k + r":\s+(\d+)", vm) for k in ("Anonymous pages", "Pages purgeable", "Pages wired down", "Pages occupied by compressor")}
        used = page * (sum(pages.values()) - 2 * pages["Pages purgeable"])  # what Activity Monitor calls Memory Used
        ctl = sh("sysctl", "hw.memsize", "vm.swapusage", "kern.memorystatus_vm_pressure_level")[1]
        level = int(number(r"pressure_level: (\d)", ctl, 1))
        return cpu, used, number(r"memsize: (\d+)", ctl), number(r"used = ([\d.]+)M", ctl) * 2**20, {1: "normal", 2: "high"}.get(level, "critical")

    def ticks():
        t = [int(x) for x in Path("/proc/stat").read_text().split("\n")[0].split()[1:9]]
        return sum(t), t[3] + t[4]
    a, b = ticks(), (time.sleep(0.5), ticks())[1]
    m = {k: int(v.split()[0]) * 1024 for k, _, v in (l.partition(":") for l in Path("/proc/meminfo").read_text().splitlines())}
    used = m["MemTotal"] - m["MemAvailable"]
    share = m["MemAvailable"] / m["MemTotal"]
    return (100 * (1 - (b[1] - a[1]) / max(1, b[0] - a[0])), used, m["MemTotal"], m["SwapTotal"] - m["SwapFree"],
            "normal" if share > .15 else "high" if share > .05 else "critical")


def tasks(cores):
    rows = []
    for line in sh("ps", "-Ao", "pid=,user=,pcpu=,rss=,comm=")[1].splitlines():
        p = line.split(None, 4)
        if len(p) == 5 and p[0].isdigit():
            name = p[4].rsplit("/", 1)[-1] if p[4].startswith("/") else p[4]
            rows.append({"pid": int(p[0]), "user": p[1], "cpu": round(float(p[2]) / cores, 1), "mem": int(p[3]) * 1024, "name": name[:60]})
    top = {r["pid"]: r for k in ("cpu", "mem") for r in sorted(rows, key=lambda r: -r[k])[:12]}
    return list(top.values())


def machine():
    cores = os.cpu_count() or 1
    cpu, used, total, swap, pressure = cpu_and_memory()
    disk = shutil.disk_usage(Path.home())
    boot = number(r"sec = (\d+)", sh("sysctl", "-n", "kern.boottime")[1]) if sys.platform == "darwin" else \
        time.time() - float(Path("/proc/uptime").read_text().split()[0])
    return {"host": socket.gethostname().split(".")[0], "cores": cores, "cpu": round(cpu, 1), "load": [round(x, 1) for x in os.getloadavg()],
            "mem_used": used, "mem_total": total, "swap": swap, "pressure": pressure, "disk_used": disk.total - disk.free,
            "disk_total": disk.total, "uptime": int(time.time() - boot), "tasks": tasks(cores)}


def capture(pane, *more):
    """What a pane shows, with colour codes, but without the key in the link this program prints."""
    return re.sub(r"(/\?key=)[\w-]+", r"\1(hidden)", tmux("capture-pane", "-e", "-p", "-t", pane, *more).stdout.rstrip())


def agent_of(args):
    """The coding agent a command line runs, or "". Codex often shows as `node /usr/local/bin/codex`."""
    names = [re.sub(r"\.(js|mjs|cjs|py)$", "", a.rsplit("/", 1)[-1].lstrip("-")) for a in args.split()[:2]]
    if len(names) == 2 and RUNNERS.match(names[0]):
        names = names[1:]
    return names[0] if names and names[0] in AGENTS else ""


def processes():
    """pid -> process, for every process of the machine."""
    out = {}
    for line in sh("ps", "-axo", "pid=,ppid=,uid=,tty=,pgid=,tpgid=,etime=,rss=,stat=,args=")[1].splitlines():
        p = line.split(None, 9)
        if len(p) == 10 and p[0].isdigit():
            out[int(p[0])] = {"pid": int(p[0]), "ppid": int(p[1]), "uid": int(p[2]), "tty": p[3], "front": p[4] == p[5],
                              "leads": p[0] == p[4], "age": seconds(p[6]), "mem": int(p[7]) * 1024, "paused": p[8].startswith("T"), "args": p[9]}
    return out


def seconds(etime):
    """ps prints [[days-]hours:]minutes:seconds"""
    days, _, clock = etime.rpartition("-")
    total = 0
    for part in clock.split(":"):
        total = total * 60 + int(float(part))
    return total + 86400 * int(days or 0)


def is_shell(args):
    """A shell that waits for commands, not one that runs a script."""
    first, *more = args.split()
    return first.rsplit("/", 1)[-1].lstrip("-") in SHELLS and all(a.startswith("-") and "c" not in a for a in more)


def program(args):
    """A short name for a command line; its other arguments may hold secrets and are not shown."""
    p = args.split()
    name = p[0].rsplit("/", 1)[-1].lstrip("-")
    if agent_of(args):
        return agent_of(args)
    if RUNNERS.match(name) and len(p) > 1:
        script = p[2] if p[1] == "-m" and len(p) > 2 else "" if p[1].startswith("-") else p[1].rsplit("/", 1)[-1]
        return f"{name} {script}".strip()
    return name


def agent_sessions():
    """Session name -> the coding agent in the foreground of one of its panes."""
    on = {p["tty"]: agent_of(p["args"]) for p in processes().values() if p["front"] and agent_of(p["args"])}
    panes = [l.split("\t") for l in tmux("list-panes", "-a", "-F", "#{session_name}\t#{pane_tty}").stdout.splitlines()]
    return {p[0]: on[p[1][5:]] for p in panes if len(p) == 2 and p[1][5:] in on}


def terminals():
    """Every tmux session and every other open terminal of this account, with the memory of all that runs in it."""
    procs, below = processes(), {}
    for p in procs.values():
        below.setdefault(p["ppid"], []).append(p["pid"])

    def tree(pid):
        return [pid] + [x for c in below.get(pid, []) if c != pid for x in tree(c)] if pid in procs else []

    def item(roots, **more):
        inside = {x: procs[x] for r in roots for x in tree(r)}
        runs = [program(p["args"]) for p in inside.values() if p["front"] and p["leads"] and not is_shell(p["args"])]
        return {**more, "roots": roots, "mem": sum(p["mem"] for p in inside.values()), "runs": sorted(set(runs)),
                "paused": sum(p["paused"] and p["leads"] for p in inside.values()), "own": os.getpid() in inside}

    tmuxes, ttys = {}, set()
    fmt = "\t".join("#{%s}" % k for k in ("session_name", "session_created", "session_attached", "pane_pid", "pane_tty", "pane_current_path"))
    for line in tmux("list-panes", "-a", "-F", fmt).stdout.splitlines():
        name, since, attached, pid, tty, folder = line.split("\t", 5)
        t = tmuxes.setdefault(name, {"since": int(since), "attached": attached != "0", "dir": folder, "roots": []})
        t["roots"].append(int(pid))
        ttys.add(tty[5:])
    out = [item(t["roots"], id=f"tmux:{n}:{t['since']}", kind="tmux", name=n, age=max(0, int(time.time()) - t["since"]),
                attached=t["attached"], dir=t["dir"], ssh=False, shows="") for n, t in sorted(tmuxes.items(), key=lambda x: x[0].lower())]
    shows = dict(l.split("\t") for l in tmux("list-clients", "-F", "#{client_tty}\t#{session_name}").stdout.splitlines() if "\t" in l)
    mine = {pid: p for pid, p in procs.items() if p["uid"] == os.getuid() and p["tty"].strip("?-") and p["tty"] not in ttys}
    for tty in {p["tty"] for p in mine.values()}:
        roots = [pid for pid, p in mine.items() if p["tty"] == tty and mine.get(p["ppid"], {}).get("tty") != tty]
        up, ssh = procs[roots[0]]["ppid"], False
        while up in procs and up > 1 and not ssh:
            ssh, up = "sshd" in procs[up]["args"], procs[up]["ppid"]
        out.append(item(roots, id=f"tty:{tty}:{min(roots)}", kind="terminal", name=tty, age=max(procs[r]["age"] for r in roots),
                        attached=False, dir="", ssh=ssh, shows=shows.get("/dev/" + tty, "")))
    return sorted(out, key=lambda t: (t["kind"] != "tmux", 0 if t["kind"] == "tmux" else -t["age"]))


def activity(screen):
    """What Claude Code is doing, read from its screen: asking (a menu waits for a choice), working or idle."""
    end = "\n".join([l for l in screen.splitlines() if l.strip()][-25:])
    if re.search(r"^\W*❯\s*\d\. .*(\n.*){0,6}\n\W*\d\. ", end, re.M) or re.search(r"^\W*1\. .*(\n.*){0,6}\n\W*❯\s*\d\. ", end, re.M):
        return "asking"
    return "working" if re.search(r"esc to interrupt|^[✻✽✶✳✢·] (Waiting|\S+…)", end, re.M) else "idle"


class Control:
    def __init__(self):
        self.lock = threading.Lock()
        self.boards, self.auto, self.last_watch, self.log = {}, set(), {}, []
        self.job = None          # the onboarding run: {"title", "lines", "state"}
        self.seen = 0            # last time a page asked for the state
        self.wake = threading.Event()
        self.machine_lock, self.machine_at, self.machine_was = threading.Lock(), 0, None
        self.known_file = sp.CONFIG / "state" / "dashboard-sessions.json"  # name -> folder, to open them again
        try:
            self.known = json.loads(self.known_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.known = {}
        self.status_port = 0     # set once the status pages are served
        self.links = status_page.Links(sp.CONFIG / "state" / "status-links.json", self.live)
        self.live_lock, self.live_was = threading.Lock(), {}
        self.own = tmux("display-message", "-p", "-t", os.environ["TMUX_PANE"], "#{session_name}").stdout.strip() if "TMUX_PANE" in os.environ else ""

    def note(self, slug, text):
        with self.lock:
            self.log = [{"at": time.strftime("%H:%M:%S"), "slug": slug, "text": text[:600]}, *self.log][:40]

    # --- reading ---
    def state(self):
        self.seen = time.time()
        found = projects()
        rows = []
        for slug, wd in found.items():
            pr = profile(slug)
            creds = sp.CONFIG / "projects" / f"{slug}.creds"
            flow = wd / ".claude" / "skills" / f"{slug}-flow" / "SKILL.md"
            rows.append({
                "slug": slug, "name": pr.get("display", slug), "repo": pr.get("repo", ""), "workdir": str(wd),
                "mode": sp.setting(creds, "AIWF_MODE") or "sky-team",
                "model": self.model(slug), "sources": self.sources(pr),
                "session": session_state(slug), "agents": agents(wd), "auto": slug in self.auto,
                "last_watch": self.last_watch.get(slug, ""), "board": self.boards.get(slug),
                "unfinished": flow.is_file() and "TODO before the first" in flow.read_text(encoding="utf-8")})
        return {"projects": rows, "sessions": self.sessions(found), "log": self.log, "job": self.job,
                "links": self.links.shared()}

    def sessions(self, found):
        """Every tmux session of this account, plus those seen before or registered that are off now."""
        out = {}
        fmt = "\t".join("#{%s}" % k for k in ("session_name", "session_attached", "session_created", "pane_current_command", "pane_current_path"))
        for line in tmux("list-sessions", "-F", fmt).stdout.splitlines():
            p = line.split("\t")
            if len(p) == 5:
                out[p[0]] = {"name": p[0], "attached": p[1] != "0", "since": int(p[2]), "command": p[3], "dir": p[4],
                             "state": "shell" if p[3] in SHELLS else "running"}
        running = agent_sessions()
        for n, s in out.items():
            s["agent"] = running.get(n, "")
            s["preview"] = "\n".join(capture(f"={n}:").split("\n")[-45:])
            s["activity"] = activity(re.sub(r"\x1b\[[0-9;:]*m", "", s["preview"])) if "claude" in s["command"] else ""
        with self.lock:
            now = {**self.known, **{n: s["dir"] for n, s in out.items() if n not in found}}
            if now != self.known:
                self.known = now
                self.save_known()
        for n, d in {**self.known, **{n: str(d) for n, d in found.items()}}.items():
            out.setdefault(n, {"name": n, "attached": False, "since": 0, "command": "", "dir": d, "state": "off", "agent": "", "activity": "", "preview": ""})
        return [{**s, "project": n in found, "own": n == self.own} for n, s in sorted(out.items(), key=lambda x: x[0].lower())]

    def save_known(self):
        self.known_file.parent.mkdir(parents=True, exist_ok=True)
        self.known_file.write_text(json.dumps(self.known, indent=1), encoding="utf-8")

    def machine(self):
        with self.machine_lock:  # several open pages share one reading
            if time.time() - self.machine_at > 3:
                self.machine_was, self.machine_at = machine(), time.time()
            return self.machine_was

    def model(self, slug):
        """How agents of this project reach the model. The key itself never leaves this program."""
        creds, shared = sp.CONFIG / "projects" / f"{slug}.creds", sp.CONFIG / "credentials"
        auth, where = switch.auth_of(creds)
        out = {"auth": auth, "from": where}
        for name, key in MODEL_FIELDS.items():
            own, common = sp.setting(creds, key), sp.setting(shared, key)
            out[name] = {"set": bool(own or common), "shared": not own and bool(common), "value": "" if name == "key" else own or common}
        return out

    @staticmethod
    def sources(pr):
        src, out = pr.get("sources") or {}, {}
        if src.get("plane"):
            out["pilot"] = [f"Plane {src['plane'].get('workspace')}/{src['plane'].get('project')}"]
        old = [f"Wiki collection {src['wiki'].get('collection')}"] if src.get("wiki") else []
        old += ["Slack channel"] if src.get("slack") else []
        if old:
            out["sky-team"] = old
        return out

    def plane(self, slug):
        """The Plane board of a project, or None when it has none."""
        pr = profile(slug)
        src = (pr.get("sources") or {}).get("plane")
        if not src:
            return None
        done_on = None if sp.has_uat(pr) else f"{pr['repo']}:{pr['branches']['integration']}"
        creds = f"{sp.CONFIG}/projects/{slug}.creds:{sp.CONFIG}/credentials"
        return (self.boards.get(slug) or {}).get("_board") or pb.Board(src["workspace"], src["project"], pb.find_token(creds), done_on)

    def read_board(self, slug):
        try:
            b = self.plane(slug)
            if not b:
                return None
            cols = b.columns()
            names = {cols[c]: c for c in SHOWN if c in cols}
            cards = [{"key": x["identifier"], "title": x["name"], "column": names[x["state_id"]], "priority": x.get("priority"),
                      "url": b.url(x["identifier"])} for x in b.cards(list(names)) if x["state_id"] in names]
            return {"_board": b, "columns": [c for c in SHOWN if c in cols], "cards": cards, "error": ""}
        except (pb.PlaneError, KeyError) as e:
            return {"columns": [], "cards": [], "error": str(e)[:300]}
        except SystemExit:
            return {"columns": [], "cards": [], "error": "No Plane token on this machine"}

    # --- status links ---
    def known_secrets(self):
        """Values in the credentials files of this machine, to keep them off the status pages."""
        out = set()
        for f in (ENV, sp.CONFIG / "credentials", *(sp.CONFIG / "projects").glob("*.creds")):
            try:
                pairs = [l.partition("=") for l in f.read_text(encoding="utf-8").splitlines()]
            except (OSError, UnicodeDecodeError):
                continue
            out |= {v.strip().strip("'\"") for k, _, v in pairs if re.search(r"TOKEN|KEY|SECRET|PASS", k)}
        return {v for v in out if len(v) >= 8}

    def live(self, slug):
        """The screen of a project's session for the status pages; read at most every 2 seconds."""
        with self.live_lock:
            at, was = self.live_was.get(slug, (0, None))
            if time.time() - at < 2:
                return was
            now, screen = session_state(slug), ""
            if now == "running":
                screen = tmux("capture-pane", "-p", "-J", "-t", f"{slug}:0.0").stdout.rstrip()
                now = activity(screen)
                screen = status_page.hide(re.sub(r"(/\?key=)[\w-]+", r"\1(hidden)", screen), self.known_secrets()).replace(str(Path.home()), "~")
            session = {"working": "Claude is working", "asking": "Claude waits for an answer", "idle": "Claude is idle"}.get(now, "Claude is off")
            self.live_was[slug] = time.time(), {"session": session, "screen": screen}
            return self.live_was[slug][1]

    def address(self, token):
        base = sp.setting(ENV, STATUS_URL).rstrip("/")
        return f"{base or f'http://127.0.0.1:{self.status_port}'}/s/{token}", base

    def share(self, slug, wd, body):
        card = body.get("card")
        if card not in [c["key"] for c in (self.boards.get(slug) or {}).get("cards", [])]:
            raise Refused("this card is not on the board now")
        if not self.status_port:
            raise Refused("the port of the status pages was taken at the start; set AIWF_STATUS_PORT to a free one and start this program again")
        url, base = self.address(self.links.add(slug, card))
        return {"url": url, "public": bool(base)}

    def unshare(self, slug, wd, body):
        self.links.end(slug, body.get("card"))

    def follow_cards(self, slug):
        """Read the whole board: for the status pages, and to attach their links."""
        b = self.plane(slug)
        if not b:
            return
        pr, cols = profile(slug), b.columns()
        names = {v: k for k, v in cols.items()}
        items = {x["identifier"]: x for x in b.listing(b.path("work-items/"))}
        cards = {k: names.get(x["state_id"], "Unknown") for k, x in items.items()}
        self.links.seen(slug, pr.get("display", slug), list(cols), cards, pr.get("merge") == "person")
        if self.status_port and sp.setting(ENV, STATUS_URL):
            self.links.start_attaching()
            for key, x in items.items():
                new = str(x.get("created_at") or "") >= self.links.since and x["name"] != pb.SAMPLE
                if cards[key] in SHOWN or cards[key] == "Backlog" and new:
                    self.attach(slug, b, x)

    def attach(self, slug, b, x):
        """Put the live link on the card, once per public address."""
        link = self.links.find(slug, x["identifier"])[1]
        if link and link["closed"]:
            return
        token = self.links.add(slug, x["identifier"])
        url, base = self.address(token)
        if self.links.links[token]["posted"] == base:
            return
        if not any(url in (c.get("comment_html") or "") for c in b.comments(x["id"])):  # an earlier try may have got through
            b.add_comment(x["id"], f"{LIVE_LINK} {url}", link=url)
        self.links.posted(token, base)

    def loop_cards(self):
        while True:
            for slug in projects():
                try:
                    self.follow_cards(slug)
                except (Exception, SystemExit):  # Plane did not answer: the pages keep the last board and say how old it is
                    pass
            time.sleep(CARDS_EVERY)

    # --- background: watchers and board reads ---
    def loop(self):
        read_at, watched = {}, {}
        while True:
            now = time.time()
            for slug in projects():
                if slug in self.auto and now - watched.get(slug, 0) >= WATCH_EVERY:
                    watched[slug] = now
                    self.watch(slug)
                    read_at.pop(slug, None)
                if now - self.seen < 60 and now - read_at.get(slug, 0) >= BOARD_EVERY or self.wake.is_set():
                    read_at[slug] = now
                    self.boards[slug] = self.read_board(slug)
            self.wake.clear()
            self.wake.wait(3)

    def watch(self, slug):
        jobs = sorted(sp.jobs_dir().glob(f"{slug}-*-watch.sh"))
        for job in jobs:  # the wrapper of a mode that is not active does nothing
            code, out = sh("bash", job, timeout=180)
            if out or code:
                self.note(slug, out or f"{job.name} failed ({code})")
        self.last_watch[slug] = time.strftime("%H:%M:%S")
        return bool(jobs)

    # --- the Merge button on Telegram ---
    def merge_projects(self):
        out = {}
        for slug, wd in projects().items():
            pr = profile(slug)
            if pr.get("merge") == "person" and pr.get("repo") and pr.get("branches"):
                out[slug] = {"dir": wd, "repo": pr["repo"], "base": pr["branches"]["integration"], "checks": sp.named_checks(pr),
                             "method": pr.get("merge_method", "squash"), "creds": f"{sp.CONFIG}/projects/{slug}.creds:{sp.CONFIG}/credentials"}
        return out

    def tell(self, slug, text):
        """Type a prompt into the project's session, unless it is off or a menu would take the keys."""
        pane = f"{slug}:0.0"
        if session_state(slug) != "running" or activity(tmux("capture-pane", "-p", "-t", pane).stdout) == "asking" or tmux_prompt.pane_state(pane)[0]:
            return False
        tmux_prompt.send(pane, text)
        return True

    def loop_merges(self):
        merges = merge_button.Merges(self.merge_projects, self.tell, self.note)
        while True:
            try:
                busy = merges.step()
            except Exception as e:  # keep listening whatever one record or answer looks like
                self.note("", f"the Merge button had a problem: {type(e).__name__}")
                busy = False
            if not busy:
                time.sleep(3)

    # --- actions ---
    def act(self, name, body):
        fn = {"start": self.start, "resume": self.resume, "stop": self.stop, "stop-agent": self.stop_agent, "auto": self.set_auto,
              "check": self.check_now, "share": self.share, "unshare": self.unshare, "model": self.set_model, "preview": self.preview, "onboard": self.onboard,
              "open": self.open_other, "close": self.close_other, "forget": self.forget, "type": self.type, "fit": self.fit, "end": self.end}.get(name)
        if not fn:
            raise Refused("unknown action")
        if name in ("preview", "onboard", "open", "close", "forget", "type", "fit", "end"):
            return fn(body)
        slug = body.get("slug")
        if slug not in projects():
            raise Refused("unknown project")
        return fn(slug, projects()[slug], body)

    def launch(self, slug, wd, command):
        if not wd.is_dir():
            raise Refused(f"work dir is missing: {wd}")
        state = session_state(slug)
        if state == "running":
            raise Refused("already running")
        if state == "off":
            r = tmux("new-session", "-d", "-s", slug, "-c", str(wd), "-x", "200", "-y", "50")
            if r.returncode:
                raise Refused(r.stderr.strip() or "tmux could not start")
            time.sleep(1)
        else:
            command = f"cd {sp.shlex.quote(str(wd))} && {command}"
        tmux("send-keys", "-t", f"{slug}:0.0", "-l", command)
        tmux("send-keys", "-t", f"{slug}:0.0", "Enter")

    def start(self, slug, wd, _):
        self.launch(slug, wd, "claude")
        self.note(slug, "started a new Claude session")

    def resume(self, slug, wd, _):
        self.launch(slug, wd, "claude --continue || claude")
        self.note(slug, "resumed the last Claude session")

    def stop(self, slug, wd, _):
        if session_state(slug) == "off":
            raise Refused("not running")
        self.auto.discard(slug)
        tmux("kill-session", "-t", "=" + slug)
        self.note(slug, "stopped the session; picking up cards is off")

    def stop_agent(self, slug, wd, body):
        match = [a for a in agents(wd) if a["id"] == body.get("id") and a["alive"]]
        if not match:
            raise Refused("that agent is not running")
        os.kill(match[0]["pid"], signal.SIGTERM)
        self.note(slug, f"stopped agent {match[0]['id']}")

    def set_auto(self, slug, wd, body):
        if body.get("on"):
            if session_state(slug) != "running":
                raise Refused("start the session first")
            self.auto.add(slug)
        else:
            self.auto.discard(slug)
        self.note(slug, f"picking up cards is {'on' if body.get('on') else 'off'}")
        self.wake.set()

    def check_now(self, slug, wd, _):
        if not self.watch(slug):
            raise Refused("this project has no watcher")
        self.wake.set()

    # --- any tmux session of this account ---
    def pane(self, name):
        """tmux target of a live session: Claude's pane of a project, else the pane in use."""
        if not isinstance(name, str) or name not in tmux("list-sessions", "-F", "#{session_name}").stdout.splitlines():
            raise Refused("that session is off")
        return f"={name}:0.0" if name in projects() else f"={name}:"

    def screen(self, name):
        """The last lines with their colour codes."""
        return capture(self.pane(name), "-S", "-300")

    def fit(self, body):
        """Make a session as wide as the page shows it, unless a terminal is attached and decides the size."""
        pane = self.pane(body.get("name"))
        cols, rows = (min(max(int(body.get(k) or 0), lo), hi) for k, lo, hi in (("cols", 60, 240), ("rows", 20, 80)))
        size, attached = tmux("display-message", "-p", "-t", pane, "#{window_width}x#{window_height} #{session_attached}").stdout.split()
        if attached == "0" and size != f"{cols}x{rows}":
            window = pane.partition(":")[0] + ":"
            tmux("resize-window", "-t", window, "-x", str(cols), "-y", str(rows))
            tmux("set-option", "-wu", "-t", window, "window-size")  # a terminal that attaches later sets its own size again

    def type(self, body):
        pane, text, key = self.pane(body.get("name")), str(body.get("text") or ""), body.get("key")
        if key and key not in KEYS or len(text) > 4000 or re.search(r"[\x00-\x1f\x7f]", text):
            raise Refused("that cannot be typed here")
        if tmux("display-message", "-p", "-t", pane, "#{pane_in_mode}").stdout.strip() not in ("", "0"):
            tmux("send-keys", "-t", pane, "-X", "cancel")  # scrolled up: keys would not reach the program
        if text:
            tmux("send-keys", "-t", pane, "-l", "--", text)
            time.sleep(0.3)  # Claude Code takes text and Enter in one burst for a paste
        if key:
            tmux("send-keys", "-t", pane, key)

    def open_other(self, body):
        name = body.get("name")
        if name in projects() or name not in self.known:
            raise Refused("unknown session")
        if not Path(self.known[name]).is_dir():
            raise Refused(f"its folder is gone: {self.known[name]}")
        r = tmux("new-session", "-d", "-s", name, "-c", self.known[name], "-x", "200", "-y", "50")
        if r.returncode:
            raise Refused(r.stderr.strip() or "tmux could not start")
        self.note(name, "opened the session in its folder")

    def close_other(self, body):
        name = body.get("name")
        if name in projects():
            raise Refused("stop it as a project")
        self.pane(name)
        self.note(name, "turned the session off")
        tmux("kill-session", "-t", "=" + name)

    def end(self, body):
        """Turn a tmux session off (it can be turned on again), or close another terminal with all that runs in it."""
        t = next((t for t in terminals() if t["id"] == body.get("id")), None)
        if not t:
            raise Refused("that one is already closed")
        if t["kind"] == "tmux":
            self.auto.discard(t["name"])
            with self.lock:
                if t["name"] not in projects() and t["name"] not in self.known:
                    self.known[t["name"]] = t["dir"]
                    self.save_known()
            self.note(t["name"], "turned the session off")
            tmux("kill-session", "-t", "=" + t["name"])
            return
        self.note(t["name"], "closed the terminal")
        for pid in t["roots"]:
            for how in (signal.SIGHUP, signal.SIGCONT):  # a paused program only sees the first once it goes on
                try:
                    os.kill(pid, how)
                except (ProcessLookupError, PermissionError):
                    pass

    def forget(self, body):
        with self.lock:
            if self.known.pop(body.get("name"), None):
                self.save_known()

    # --- how agents reach the model ---
    def set_model(self, slug, wd, body):
        auth = body.get("auth")
        if auth not in ("litellm", "subscription"):
            raise Refused("choose the subscription or LiteLLM")
        creds = sp.CONFIG / "projects" / f"{slug}.creds"
        given = {k: str(body.get(k) or "").strip() for k in MODEL_FIELDS} if auth == "litellm" else {}
        for name, value in given.items():
            if value and not re.fullmatch(r"[!-~]+", value) or re.search("[\"'`$\\\\]", value):
                raise Refused(f"the {name} has a space or a character that is not allowed")
        if given.get("url") and not re.match(r"https?://[\w.-]", given["url"]):
            raise Refused("the url must start with https://")
        if not creds.is_file():
            raise Refused(f"missing {creds}")
        with self.lock:
            for name, value in given.items():
                if value and value != self.model(slug)[name]["value"]:  # empty keeps what is there
                    switch.put(creds, MODEL_FIELDS[name], value)
        prof = PROFILES / f"{slug}.json"
        code, out = sh(sys.executable, SETUP / "switch.py", "--profile", prof, "--auth", auth, timeout=60)
        if code:
            raise Refused(out[-400:])
        self.note(slug, f"new agents use {'LiteLLM' if auth == 'litellm' else 'the Claude subscription'}")

    # --- add a repo ---
    def form(self, body):
        f = {k: str(body.get(k, "")).strip() for k in ("repo", "name", "workspace", "key", "branch", "production", "merge", "auth")}
        f["repo"] = re.sub(r"^https://github\.com/|\.git$|/$", "", f["repo"])
        rules = {"repo": r"[\w.-]+/[\w.-]+", "workspace": r"[\w-]+", "key": r"[A-Za-z][A-Za-z0-9]{1,11}", "branch": r"[\w./-]+",
                 "production": r"[\w./-]*", "merge": "person|agent", "auth": "subscription|litellm"}
        for k, rx in rules.items():
            if not re.fullmatch(rx, f[k]) or f[k].startswith("-"):
                raise Refused(f"check the field: {k}")
        f["key"], f["slug"] = f["key"].upper(), re.sub(r"[^a-z0-9-]+", "-", f["repo"].split("/")[1].lower()).strip("-")
        f["name"] = f["name"] or f["slug"]
        f["production"] = f["production"] or f["branch"]
        f["retry"] = bool(self.job and self.job["slug"] == f["slug"] and self.job["state"] == "failed")
        if f["slug"] in projects() and not f["retry"]:
            raise Refused(f"{f['slug']} is already here")
        return f

    def preview(self, body):
        f = self.form(body)
        code, out = sh("gh", "repo", "view", f["repo"], "--json", "viewerPermission", "--jq", ".viewerPermission", timeout=60)
        if code:
            raise Refused(f"cannot open {f['repo']} on GitHub: {out[-300:]}")
        if out.splitlines()[-1] not in ("WRITE", "MAINTAIN", "ADMIN"):
            raise Refused(f"you need write access to {f['repo']}")
        for b in {f["branch"], f["production"]}:
            if sh("gh", "api", f"repos/{f['repo']}/branches/{b}", "--silent", timeout=60)[0]:
                raise Refused(f"{f['repo']} has no branch {b}")
        done = [] if f["production"] != f["branch"] else ["--done-on", f"{f['repo']}:{f['branch']}"]
        code, plan = sh(sys.executable, SKILLS / "request-watcher/scripts/plane_board.py", "--workspace", f["workspace"], "--project", f["key"],
                        "--creds", f"{sp.CONFIG}/credentials", *done, "setup", "--name", f["name"], timeout=90)
        if code:
            raise Refused(plan[-400:])
        repo_dir = Path("~/work").expanduser() / f["repo"].split("/")[1]
        steps = [f"{'use' if repo_dir.exists() else 'clone into'} {repo_dir}", f"write the profile {f['slug']}.json" if f["retry"] or not (PROFILES / f"{f['slug']}.json").exists()
                 else f"use the existing profile {f['slug']}.json; its branches, Plane project and merge rule win over this form",
                 f"create the work dir {repo_dir}-wt and the watcher job", f"agents use: {f['auth']}"]
        board = [re.sub("^would create", "Plane: create", l) for l in plan.splitlines() if l.startswith("would create")]
        return {"steps": steps + (board or [f"Plane: project {f['key']} already has everything"])}

    def onboard(self, body):
        f = self.form(body)
        with self.lock:
            if self.job and self.job["state"] == "working":
                raise Refused("another repo is being added")
            made = self.job["made"] if f["retry"] else set()  # what an earlier failed try wrote, so may be replaced
            self.job = {"title": f["name"], "slug": f["slug"], "lines": [], "state": "working", "made": made}
        threading.Thread(target=self.run_onboard, args=(f, self.job), daemon=True).start()

    def run_onboard(self, f, job):
        def step(title, *cmd):
            job["lines"].append(title)
            code, out = sh(*cmd)
            if code:
                raise Refused(out[-800:] or f"failed ({code})")
        try:
            repo_dir = Path("~/work").expanduser() / f["repo"].split("/")[1]
            repo_dir.parent.mkdir(exist_ok=True)
            if not repo_dir.exists():
                step("Cloning", "gh", "repo", "clone", f["repo"], repo_dir)
            dst = PROFILES / f"{f['slug']}.json"
            if not dst.exists() or "profile" in job["made"]:
                dst.unlink(missing_ok=True)  # only ever one that a failed try wrote
                step("Reading the repo", sys.executable, SETUP / "detect_repo.py", "--repo", repo_dir, "--slug", f["slug"],
                     "--mode", "pilot", "--write", "--profiles-dir", PROFILES)
                job["made"].add("profile")
                pr = json.loads(dst.read_text(encoding="utf-8"))
                if pr["repo"].lower() != f["repo"].lower():
                    dst.unlink()
                    raise Refused(f"{repo_dir} is a clone of {pr['repo']}, not {f['repo']}")
                pr.update(display=f["name"], workroot="~/work", branches={"integration": f["branch"], "production": f["production"]},
                          sources={"plane": {"workspace": f["workspace"], "project": f["key"], "every": "2m"}},
                          approver_slack_id="", notify_channel="", merge=f["merge"])
                dst.write_text(json.dumps(pr, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            wd = Path(f"{repo_dir}-wt")
            force = ["--force"] if "workdir" in job["made"] else []
            if not wd.exists():
                job["made"].add("workdir")
            step("Creating the work dir", sys.executable, SETUP / "scaffold_project.py", "--profile", dst, *force)
            step("Setting how agents reach the model", sys.executable, SETUP / "switch.py", "--profile", dst, "--auth", f["auth"])
            step("Creating the Plane board", wd / "board", "setup", "--name", f["name"], "--apply")
            job["lines"].append("Done. Start its session, then ask Claude there to finish the TODO in the flow skill.")
            job["state"] = "done"
        except (Refused, OSError, ValueError, KeyError) as e:
            job["lines"].append(str(e))
            job["state"] = "failed"
        self.wake.set()


def public(data):
    """Drop private keys (the board object holds the token)."""
    if isinstance(data, dict):
        return {k: public(v) for k, v in data.items() if not str(k).startswith("_")}
    return [public(x) for x in data] if isinstance(data, (list, tuple, set)) else data


LOCKED = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Iconic Spark</title><link rel="icon" href="/logo.svg">
<script>try{if(localStorage.theme=='light')document.documentElement.className='light'}catch(e){}</script>
<style>:root{--bg:#14140f;--card:#24241e;--lift:#30302a;--line:#4a4a41;--text:#f5f5eb;--soft:#b9b9ad;color-scheme:dark}
.light{--bg:#fff;--card:#f5f5eb;--lift:#fff;--line:#d2d2c8;--text:#14140f;--soft:#66665c;color-scheme:light}
body{margin:0;min-height:100vh;display:grid;place-content:center;background:var(--bg);color:var(--text);font:15px/1.45 Inter,system-ui,sans-serif}
main{box-sizing:border-box;width:min(400px,92vw);background:var(--card);border-radius:28px;padding:32px;display:grid;gap:18px}form{display:grid;gap:18px}
h1{margin:0;font-size:32px;font-weight:500;letter-spacing:-.03em;line-height:1.1}p{margin:0;color:var(--soft)}pre{margin:0;white-space:pre-wrap}label{display:grid;gap:6px;font-weight:500}
input{font:inherit;color:inherit;background:var(--lift);border:1px solid var(--line);border-radius:8px;padding:10px 13px}
button{font:inherit;font-weight:500;background:#beff50;color:#14140f;border:0;border-radius:28px;padding:11px;cursor:pointer}button:disabled{opacity:.5}
:focus-visible{outline:2px solid var(--text);outline-offset:2px}</style><main><img src="/logo.svg" width="44" height="44" alt="">%s</main></html>"""
SIGN_IN = LOCKED % """<h1>Sign in</h1><form><input name="username" autocomplete="username" value="dashboard" hidden>
<label>Password<input type="password" name="password" autocomplete="current-password" required autofocus></label>
<button>Sign in</button><p role="alert"></p></form><script>
const f=document.forms[0],b=f.querySelector('button'),say=f.querySelector('[role=alert]')
f.onsubmit=async e=>{e.preventDefault();b.disabled=true;say.textContent=''
try{const r=await fetch('/api/login',{method:'POST',headers:{'X-AIWF':'1'},body:JSON.stringify(Object.fromEntries(new FormData(f)))})
if(r.ok)return location.reload();say.textContent=(await r.json()).error}catch(e){say.textContent='No answer. Is the page program or the tunnel still running?'}
b.disabled=false;f.password.select()}</script>"""
NO_PASSWORD = LOCKED % f"""<h1>This page needs its link</h1><p>On the machine that runs it, in the iconic_spark folder:</p><pre>scripts/dashboard.sh</pre>
<p>Open the link it prints. To sign in with a password instead, run this once (at least {SHORTEST} characters):</p><pre>scripts/dashboard.sh password</pre>"""


def password():
    """The password from .env, or "" when there is none or it is too short to protect anything."""
    try:
        if ENV.stat().st_mode & 0o077:
            ENV.chmod(0o600)
        value = sp.setting(ENV, PASSWORD)
    except (OSError, UnicodeDecodeError):
        return ""
    return value if len(value) >= SHORTEST else ""


def set_password():
    if sys.stdin.isatty():
        new = getpass.getpass(f"New password for the page, at least {SHORTEST} characters: ")
        if getpass.getpass("Again: ") != new:
            sys.exit("the two are different; nothing was changed")
    else:
        new = sys.stdin.readline().rstrip("\n")
    if len(new) < SHORTEST:
        sys.exit(f"use at least {SHORTEST} characters; nothing was changed")
    if new != new.strip().strip("'\"") or not new.isprintable():
        sys.exit("do not start or end it with a space or a quote; nothing was changed")
    lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.is_file() else []
    lines = [l for l in lines if not l.startswith(f"{PASSWORD}=")] + [f"{PASSWORD}={new}"]
    part = ENV.with_name(".env.part")
    part.unlink(missing_ok=True)
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    part.replace(ENV)
    print(f"saved in {ENV}; browsers that were signed in must sign in again")


class Guard:
    """Checks the password; after 5 wrong ones in a row nobody can try for a minute."""

    def __init__(self):
        self.lock, self.wrong, self.closed_until = threading.Lock(), 0, 0.0

    def check(self, given):
        with self.lock:
            if time.monotonic() < self.closed_until:
                return 429, "Too many wrong passwords. Wait a minute, then try again."
            real = password()
            if real and hmac.compare_digest(str(given).encode("utf-8", "replace"), real.encode()):
                self.wrong = 0
                return 200, ""
            self.wrong += 1
            if self.wrong >= 5:
                self.wrong, self.closed_until = 0, time.monotonic() + 60
            return 401, "Wrong password"


def handler(control, port, key):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    cookie, guard = f"aiwf{port}", Guard()

    def ticket():
        """What a signed-in browser holds: useless after a restart or a new password."""
        return hmac.new(key.encode(), password().encode(), "sha256").hexdigest()

    def signing_in():
        return "Set-Cookie", f"{cookie}={ticket()}; HttpOnly; SameSite=Strict; Path=/; Max-Age={30 * 86400}"

    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body, kind="application/json", *more):
            data = body if isinstance(body, bytes) else json.dumps(public(body)).encode()
            self.send_response(code)
            for k, v in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                         ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"), *more, ("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; frame-ancestors 'none'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def allowed(self):
            # another website open in the browser must not reach this page (DNS rebinding, cross-site posts)
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and (not origin or origin.replace("http://", "", 1) in hosts)

        def signed_in(self):
            pairs = (c.strip().partition("=") for c in (self.headers.get("Cookie") or "").split(";"))
            return any(n == cookie and hmac.compare_digest(v.encode(), ticket().encode()) for n, _, v in pairs)

        def do_GET(self):
            if not self.allowed():
                return self.reply(403, {"error": "forbidden"})
            given = urllib.parse.parse_qs(self.path.partition("?")[2]).get("key", [""])[0]
            if self.path.startswith("/?key=") and hmac.compare_digest(given.encode(), key.encode()):
                return self.reply(303, b"", "text/html", ("Location", "/"), signing_in())
            if self.path in LOGO:  # also on the page that asks for the password
                return self.reply(200, Path(__file__).with_name(self.path[1:]).read_bytes(), LOGO[self.path])
            if not self.signed_in():
                return self.reply(401, {"error": "locked"}) if self.path.startswith("/api/") else self.reply(401, (SIGN_IN if password() else NO_PASSWORD).encode(), "text/html")
            try:
                if self.path == "/":
                    return self.reply(200, Path(__file__).with_name("dashboard_page.html").read_bytes(), "text/html")
                if self.path.startswith("/fonts/") and self.path[7:] in FONTS:
                    return self.reply(200, FONTS[self.path[7:]].read_bytes(), "font/woff2")
                if self.path == "/api/machine":
                    return self.reply(200, control.machine())
                if self.path == "/api/terminals":
                    return self.reply(200, terminals())
                if self.path == "/api/state":
                    return self.reply(200, control.state())
                if self.path.startswith("/api/screen/"):
                    return self.reply(200, {"text": control.screen(urllib.parse.unquote(self.path[len("/api/screen/"):]))})
            except Refused as e:
                return self.reply(409, {"error": str(e)})
            self.reply(404, {"error": "not found"})

        def do_POST(self):
            if not self.allowed() or self.headers.get("X-AIWF") != "1":
                return self.reply(403, {"error": "forbidden"})
            entering = self.path == "/api/login"
            if not entering and not self.signed_in():
                return self.reply(401, {"error": "locked"})
            try:
                body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 20000)) or b"{}")
                if entering:
                    code, problem = guard.check(body.get("password") or "")
                    return self.reply(code, {"error": problem}) if problem else self.reply(200, {"ok": True}, "application/json", signing_in())
                self.reply(200, {"ok": True, **(control.act(self.path.replace("/api/", "", 1), body) or {})})
            except Refused as e:
                self.reply(409, {"error": str(e)})
            except (ValueError, AttributeError):
                self.reply(400, {"error": "bad request"})

        def log_message(self, *a):
            pass
    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # HTTPServer looks up the name of 127.0.0.1 here; with a slow DNS that takes half a minute and nothing uses it
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--link", action="store_true", help="print the address of the running page")
    ap.add_argument("--set-password", action="store_true", help="choose the password of the page")
    a = ap.parse_args(argv)
    link_file = sp.CONFIG / "state" / f"dashboard-{a.port}.link"
    plain = f"http://127.0.0.1:{a.port}"
    if a.set_password:
        return set_password()
    if a.link:
        print(f"no page was started on port {a.port}" if not link_file.is_file() else plain if password() else link_file.read_text().strip())
        return 0
    if not shutil.which("tmux"):
        sys.exit("tmux is not installed")
    control, key = Control(), secrets.token_urlsafe(24)
    try:
        server = Server(("127.0.0.1", a.port), handler(control, a.port, key))
    except OSError as e:
        sys.exit(f"port {a.port}: {e.strerror}. Already running? See --link, or use --port")
    status_port = int(os.environ.get("AIWF_STATUS_PORT") or a.port + 100)
    try:
        pages = Server(("127.0.0.1", status_port), status_page.handler(control.links))
        control.status_port = status_port
        threading.Thread(target=pages.serve_forever, daemon=True).start()
    except (OSError, OverflowError) as e:
        control.note("", f"status links are off, port {status_port}: {e}")
    threading.Thread(target=control.loop_cards, daemon=True).start()
    threading.Thread(target=control.loop, daemon=True).start()
    threading.Thread(target=control.loop_merges, daemon=True).start()
    link_file.parent.mkdir(parents=True, exist_ok=True)
    link_file.unlink(missing_ok=True)
    with os.fdopen(os.open(link_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(f"http://127.0.0.1:{a.port}/?key={key}\n")
    print((f"Open {plain} and sign in with your password.\n" if password() else
           f"Open this link (it holds the key, do not share it):\n{link_file.read_text()}") + f"Ctrl+C closes the page; sessions and agents go on.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
