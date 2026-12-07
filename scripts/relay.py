#!/usr/bin/env python3
"""relay: keep one coding project moving across Claude Code, Codex and OpenCode.

  relay.py install      # once: always-on handoffs in every installed tool
  relay.py uninstall
  relay.py run "Build X" --agents claude:opus,codex:gpt-5.2-codex,opencode   # unattended rotation
  relay.py snapshot --tool T   # called by the hooks after every turn; you never run it
  relay.py roots ~/Dropbox/Projects D:/Projects   # where to look for your projects
  relay.py projects            # list recent projects (also shown when Claude Code starts)
  relay.py status              # in a project: everything an agent needs to resume it
  relay.py selftest

Knowledge lives in each project's .relay/ folder, never in a model:
  HANDOFF.md  written by the agents (global instructions tell them to)
  recent.md   written by hooks after every turn: last messages and changed files
  log.md      who worked when
Stdlib only. macOS, Linux and Windows.
"""
import argparse
import ast
import atexit
import functools
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve()
SKILL_DIR = SCRIPT.parent.parent
HOME = Path.home()
CODEX = Path(os.environ.get("CODEX_HOME", HOME / ".codex"))
OPENCODE = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "opencode"
ROOTS_FILE = HOME / ".relay-roots"  # one folder per line: where projects live on THIS machine
SHOW_PROJECTS = 5
KEEP_TURNS = 5

SECTIONS = ("Goal", "Status", "Next step", "How to verify", "Decisions", "Dead ends", "Gotchas")  # HANDOFF.md layout
START, END = "<!-- relay:start -->", "<!-- relay:end -->"
PROTOCOL = f"""{START}
## Relay: cross-agent handoff (always on)
A usage or context limit may cut you off at any moment. If that happens, another agent (Claude Code, Codex or OpenCode, on any model) continues this work. In any git project:
- At the start of a session, if `.relay/HANDOFF.md` exists, read it and `.relay/recent.md`, then check them against `git status` before you work.
- Whenever you change files, update `.relay/HANDOFF.md` before your turn ends. Create it if it's missing, with this layout: first line `STATUS: IN PROGRESS` (or `STATUS: DONE` once the goal is done and verified), then the sections Goal, Status, Next step (one exact action), How to verify, Decisions (with the reason), Dead ends (do NOT retry), Gotchas. Keep it short. Never replace the overall Goal with your current subtask: list subtasks under Status instead.
- A turn that changes no files (questions, explanations) doesn't need a handoff update.
- `.relay/recent.md` and `.relay/log.md` are written automatically by a hook. Don't edit them.
{END}"""

PLUGIN = """// relay: record a handoff snapshot after every OpenCode turn (installed by relay.py)
const PY = __PY__, SCRIPT = __SCRIPT__
export const RelayPlugin = async ({ $, directory }) => ({
  event: async ({ event }) => {
    if (event.type === "session.idle")
      await $`${PY} ${SCRIPT} snapshot --tool opencode --cwd ${directory}`.quiet().nothrow()
  },
})
"""

OPENCODE_CMD = """---
description: Resume, save or hand off this project between AI coding tools (relay)
---
Load the `relay` skill and follow it with these arguments: $ARGUMENTS
If the skill tool can't find it, read __SKILL__ and follow that file.
"""

# ---------- unattended runner ----------
# Order = preference; the runner always goes back to the first agent that's off cooldown.
AGENTS = {
    "claude": ["claude", "-p", "{p}", "--permission-mode", "acceptEdits"],
    "codex": ["codex", "exec", "--sandbox", "workspace-write", "{p}"],
    "opencode": ["opencode", "run", "{p}"],
}
LIMIT_COOLDOWN, ERROR_COOLDOWN, MAX_ROUNDS = 60 * 60, 5 * 60, 30
# ponytail: regex on the output tail; switch to each CLI's JSON output if it misfires.
LIMIT_RE = re.compile(
    r"rate.?limit|usage limit|quota|\b429\b|limit (reached|exceeded)|too many requests|out of credits", re.I
)
PROMPT = "Continue the task in .relay/HANDOFF.md from its 'Next step', following the Relay rules."
TEMPLATE = "STATUS: IN PROGRESS\n\n## Goal\n{task}\n\n## Status\nNot started.\n\n## Next step\nPlan the work.\n"

# ---------- optional Judgment tracing ----------
# Off unless judgeval is installed AND JUDGMENT_API_KEY + JUDGMENT_ORG_ID are set; relay itself stays stdlib only.
# RELAY_JUDGMENT_PROJECT (default "first project"), RELAY_JUDGMENT_ENV (environment label),
# RELAY_JUDGMENT_LABEL (app.data_label on every span, e.g. "synthetic-onboarding"; works with ingest keys,
# unlike Tracer.tag, which ingest keys may not call).
TRACER = None
if os.environ.get("JUDGMENT_API_KEY") and os.environ.get("JUDGMENT_ORG_ID"):
    try:
        from judgeval import Tracer as TRACER
        TRACER.init(project_name=os.environ.get("RELAY_JUDGMENT_PROJECT", "first project"),
                    environment=os.environ.get("RELAY_JUDGMENT_ENV") or None)
        atexit.register(TRACER.shutdown)  # flushes queued spans, also on sys.exit
    except Exception as e:  # opted in but judgeval is missing, broken or rejected init: say so, keep working
        print(f"relay: Judgment tracing off: {e}", file=sys.stderr)
        TRACER = None
LABEL = os.environ.get("RELAY_JUDGMENT_LABEL")


def traced(span_type, name, root=False):
    """Record a call as a Judgment span (args = input, return value = output); a no-op without tracing."""
    def deco(f):
        if not TRACER:
            return f

        @functools.wraps(f)
        def outer(*a, **k):
            # judgeval 1.12.1 ends sync spans only on Exception; a SystemExit leaves the span open and it is
            # never exported. So catch it inside the span, record it as the output, and re-raise outside.
            exits = []

            @functools.wraps(f)
            def inner(*a, **k):
                if root and LABEL:
                    TRACER.set_propagating_attribute("app.data_label", LABEL)
                try:
                    return f(*a, **k)
                except SystemExit as e:
                    exits.append(e)
                    if e.code not in (None, 0):
                        from opentelemetry.trace import Status, StatusCode
                        TRACER.get_current_span().set_status(Status(StatusCode.ERROR, str(e.code)))
                    return f"exit: {e.code}"
            result = TRACER.observe(inner, span_type=span_type, span_name=name)(*a, **k)
            if exits:
                raise exits[0]
            return result
        return outer
    return deco


HEADER = "# Recent turns, newest first (written automatically by relay; don't edit)\n"
SEP = "\n<!-- turn -->\n"


@traced("tool", "git")
def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True).stdout.strip()


@traced("tool", "record_turn")
def record(cwd, tool, message):
    """Add this turn to .relay/recent.md (keeps the last KEEP_TURNS) and to log.md."""
    root = git(cwd, "rev-parse", "--show-toplevel")
    if not root:
        return  # not a git project: nothing to hand off
    root = Path(root)
    d = root / ".relay"
    d.mkdir(exist_ok=True)
    exclude = root / git(root, "rev-parse", "--git-path", "info/exclude")
    if ".relay/" not in (exclude.read_text() if exclude.exists() else ""):
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a") as f:
            f.write("\n.relay/\n")  # local-only ignore: never committed, never in the user's .gitignore
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    entry = (
        f"## {stamp} - {tool}\n\nChanged files (git status):\n```\n{git(root, 'status', '--short') or '(clean)'}\n```\n\n"
        f"Last message:\n\n{(message or '(not captured)').strip()[-4000:]}\n"
    )
    recent = d / "recent.md"
    old = recent.read_text().split(SEP)[1:] if recent.exists() else []
    recent.write_text(SEP.join([HEADER, entry, *old[: KEEP_TURNS - 1]]))
    with (d / "log.md").open("a") as f:
        f.write(f"- {stamp} {tool} @ {socket.gethostname()}\n")


@traced("tool", "read_claude_transcript")
def last_claude_text(path):
    if not path or not Path(path).exists():
        return ""
    for line in reversed(Path(path).read_text().splitlines()):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "assistant":
            content = e.get("message", {}).get("content", [])
            texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
            if texts:
                return "\n".join(texts)
    return ""


@traced("function", "snapshot_hook", root=True)
def snapshot(tool, cwd=None, payload=None):
    try:
        if tool == "claude":  # Claude Code Stop hook: JSON on stdin
            data = json.loads(sys.stdin.read() or "{}")
        else:  # Codex notify: JSON as the last argument; OpenCode passes --cwd only
            data = json.loads(payload) if payload else {}
        msg = data.get("last-assistant-message") or last_claude_text(data.get("transcript_path"))
        record(cwd or data.get("cwd") or os.getcwd(), tool, msg)
    except Exception as e:  # a hook must never break the agent
        print(f"relay snapshot skipped: {e}", file=sys.stderr)


@traced("function", "codex_notify_hook", root=True)
def codex_notify(args):
    """Chain the user's existing Codex notify command, then record Relay's snapshot."""
    if len(args) < 2:
        return 2
    try:
        original = json.loads(args[0])
        payload = args[-1]
        if not isinstance(original, list) or not all(isinstance(x, str) for x in original):
            raise ValueError("saved Codex notify command is not an argv list")
    except (ValueError, TypeError) as e:
        print(f"relay notify: invalid saved command: {e}", file=sys.stderr)
        return 2
    result = 0
    if original:
        try:
            result = subprocess.run([*original, payload], check=False).returncode
        except OSError as e:
            print(f"relay notify: existing Codex notify failed to start: {e}", file=sys.stderr)
            result = 1
    snapshot("codex", payload=payload)
    return result


def handoff_problems(text):
    """Ways HANDOFF.md breaks the layout PROTOCOL asks for; empty when it's fine."""
    problems = [] if re.match(r"STATUS: (IN PROGRESS|DONE)\s*$", text.split("\n", 1)[0]) else [
        "first line must be STATUS: IN PROGRESS or STATUS: DONE"]
    return problems + [f"missing section: ## {s}" for s in SECTIONS
                       if not re.search(rf"^##\s+{re.escape(s)}\b", text, re.M | re.I)]


def show_status(cwd="."):
    """One print with everything a resuming agent must read, plus what HANDOFF.md fails to record."""
    root = git(cwd, "rev-parse", "--show-toplevel")
    if not root:
        sys.exit("relay: not a git project")
    root = Path(root)
    d = root / ".relay"
    read = lambda f: (d / f).read_text(errors="replace").strip() if (d / f).exists() else ""
    handoff = read("HANDOFF.md")
    changed = git(root, "diff", "--name-only", "HEAD").splitlines() + \
        git(root, "ls-files", "--others", "--exclude-standard").splitlines()
    unrecorded = [f for f in dict.fromkeys(changed) if f not in handoff and Path(f).name not in handoff]
    for title, body in (
        ("HANDOFF.md", handoff or "(missing: rebuild it from recent.md, git and the code)"),
        ("recent.md (newest first)", read("recent.md") or "(none)"),
        ("log.md (last 10)", "\n".join(read("log.md").splitlines()[-10:]) or "(none)"),
        ("git log --oneline -15", git(root, "log", "--oneline", "-15") or "(no commits)"),
        ("git diff --stat HEAD", git(root, "diff", "--stat", "HEAD") or "(no changes)"),
        ("HANDOFF.md layout problems", ("\n".join(handoff_problems(handoff)) or "(none)") if handoff else "(no HANDOFF.md)"),
        ("Changed files HANDOFF.md doesn't mention: inspect them and record them", "\n".join(unrecorded) or "(none)"),
    ):
        print(f"===== {title}\n{body}\n")


# ---------- recent projects (shown when Claude Code starts) ----------
def set_roots(paths):
    roots = [str(Path(p).expanduser().resolve()) for p in paths]
    for r in roots:
        if not Path(r).is_dir():
            sys.exit(f"relay: not a folder: {r}")
    ROOTS_FILE.write_text("\n".join(roots) + "\n" if roots else "")
    print("relay: looking for projects in\n  " + "\n  ".join(roots) if roots else "relay: no project folders set")


def ago(seconds):
    for unit, size in (("d", 86400), ("h", 3600), ("min", 60)):
        if seconds >= size:
            return f"{int(seconds // size)}{unit} ago"
    return "just now"


@traced("tool", "find_projects")
def find_projects():
    """Relay projects under the saved roots, newest first. Finished ones (STATUS: DONE) are left out."""
    roots = ROOTS_FILE.read_text().split("\n") if ROOTS_FILE.exists() else []
    found = {}
    for root in filter(None, (r.strip() for r in roots)):
        # ponytail: looks 3 levels deep; raise if projects sit deeper
        for pattern in (".relay", "*/.relay", "*/*/.relay"):
            for d in Path(root).glob(pattern):
                files = [f for f in d.iterdir() if f.is_file()]
                handoff = d / "HANDOFF.md"
                text = handoff.read_text(errors="replace") if handoff.exists() else ""
                if not files or "STATUS: DONE" in text:
                    continue
                log = (d / "log.md").read_text(errors="replace").strip().splitlines() if (d / "log.md").exists() else []
                nxt = re.search(r"## Next step\s*\n+(.+)", text)
                found[d.parent] = {
                    "path": d.parent,
                    "when": max(f.stat().st_mtime for f in files),
                    "who": log[-1].split(" ", 3)[-1] if log else "",  # "- date time tool @ host" -> "tool @ host"
                    "next": nxt.group(1).strip() if nxt else "(no handoff yet)",
                }
    return sorted(found.values(), key=lambda p: p["when"], reverse=True)


@traced("function", "projects_hook", root=True)
def projects(hook=False):
    try:
        found = find_projects()[:SHOW_PROJECTS]
    except OSError:
        if hook:
            return  # a start-up hook must never block Claude Code
        raise
    if not found:
        if not hook:
            print("relay: no projects found." + ("" if ROOTS_FILE.exists() else " Set your folders first: relay.py roots <folder>..."))
        return
    lines = ["Recent relay projects, newest first:"]
    for i, p in enumerate(found, 1):
        lines.append(f"{i}. {p['path'].name}: {ago(time.time() - p['when'])}"
                     + (f", by {p['who']}" if p["who"] else "") + f"\n   Next: {p['next'][:120]}\n   {p['path']}")
    text = "\n".join(lines)
    if not hook:
        return print(text)
    print(json.dumps({  # Claude Code SessionStart hook: show the list and tell Claude about it
        "systemMessage": text + "\nSay a number (e.g. \"resume 2\") to continue one.",
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": text + "\nThe user sees this list. If they pick a project by number or name, "
                                        "follow the relay skill's Resume steps on that project's path.",
        },
    }))


# ---------- install / uninstall ----------
def backup(p):
    if p.exists() and not p.with_suffix(p.suffix + ".relay-bak").exists():
        shutil.copy2(p, p.with_suffix(p.suffix + ".relay-bak"))


def strip_block(text):
    return re.sub(rf"\n*{re.escape(START)}.*?{re.escape(END)}\n*", "\n\n", text, flags=re.S).strip("\n")


def set_block(path, on):
    if not on and not path.exists():
        return
    rest = strip_block(path.read_text()) if path.exists() else ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text((rest + "\n\n" if rest else "") + (PROTOCOL + "\n" if on else ""))


def link_skill(d, on):
    """Copy the skill in (not a symlink: some tools skip symlinked skills, and Windows needs admin for them)."""
    dest = d / "relay"
    if dest.is_symlink():
        dest.unlink()  # older relay installs symlinked; some tools never see those, so replace with a copy
    elif dest.resolve() == SKILL_DIR:
        return  # cloned straight into a skills folder: leave it alone
    elif (dest / "SKILL.md").exists() and "name: relay" in (dest / "SKILL.md").read_text():
        shutil.rmtree(dest)  # our own earlier copy: refresh it
    if on and not dest.exists():
        shutil.copytree(SKILL_DIR, dest, ignore=shutil.ignore_patterns(".git", ".github", ".relay", "__pycache__", "eval"))


def codex_notify_assignment(text):
    """Return the source span and parsed argv of the top-level notify array, if any."""
    lines = text.splitlines(keepends=True)
    offset, section = 0, ""
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped
        match = re.match(r"^\s*notify\s*=", line) if not section else None
        if match:
            start, depth, quoted, escaped = offset, 0, False, False
            end = offset + len(line)
            for candidate in lines[i:]:
                for ch in candidate:
                    if quoted:
                        if escaped:
                            escaped = False
                        elif ch == "\\":
                            escaped = True
                        elif ch == '"':
                            quoted = False
                    elif ch == '"':
                        quoted = True
                    elif ch == "[":
                        depth += 1
                    elif ch == "]":
                        depth -= 1
                if depth <= 0 and not quoted:
                    break
                end += len(candidate)
            raw = text[start:end]
            value = ast.literal_eval(raw.split("=", 1)[1].strip())
            if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                raise ValueError("Codex notify must be an array of strings")
            return start, end, value
        offset += len(line)
    return None


def toml_argv(argv):
    # JSON string/array syntax is a compatible subset of TOML basic strings/arrays.
    return json.dumps(argv, ensure_ascii=False)


def set_codex_notify(path, on, py, script):
    text = path.read_text() if path.exists() else ""
    assignment = codex_notify_assignment(text)
    if assignment:
        start, end, current = assignment
    else:
        start = end = len(text)
        current = None
    is_relay = bool(current and len(current) >= 3 and
                    Path(current[1]).resolve() == Path(script).resolve() and
                    current[2] in ("notify", "snapshot"))
    if on:
        if is_relay:
            return
        original = (json.loads(current[3]) if current[2] == "notify" and len(current) >= 4 else []) if is_relay else (current or [])
        wrapped = [py, script, "notify", json.dumps(original, ensure_ascii=False)]
        replacement = "notify = " + toml_argv(wrapped) + "\n"
        if current is None and text and not text.endswith("\n"):
            text += "\n"
            start = end = len(text)
        text = text[:start] + replacement + text[end:]
    elif is_relay:
        original = json.loads(current[3]) if current[2] == "notify" and len(current) >= 4 else []
        replacement = ("notify = " + toml_argv(original) + "\n") if original else ""
        text = text[:start] + replacement + text[end:]
    else:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def install(on=True):
    py, done = sys.executable, []
    if shutil.which("claude") or (HOME / ".claude").exists():
        set_block(HOME / ".claude/CLAUDE.md", on)
        sp = HOME / ".claude/settings.json"
        backup(sp)
        s = json.loads(sp.read_text()) if sp.exists() else {}
        before, had_hooks = json.dumps(s), "hooks" in s
        for event, extra, args in (("Stop", {}, "snapshot --tool claude"),
                                   ("SessionStart", {"matcher": "startup"}, "projects --hook")):
            hooks = s.setdefault("hooks", {}).setdefault(event, [])
            hooks[:] = [h for h in hooks if "relay.py" not in json.dumps(h)]
            if on:
                hooks.append({**extra, "hooks": [{"type": "command", "command": f'"{py}" "{SCRIPT}" {args}'}]})
            elif not hooks:
                del s["hooks"][event]
        if not on and not had_hooks and not s.get("hooks"):
            s.pop("hooks", None)
        if on or json.dumps(s) != before:  # don't invent or rewrite settings.json on a no-op uninstall
            sp.parent.mkdir(parents=True, exist_ok=True)
            sp.write_text(json.dumps(s, indent=2) + "\n")
        link_skill(HOME / ".claude/skills", on)
        done.append("Claude Code")
    if shutil.which("codex") or CODEX.exists():
        set_block(CODEX / "AGENTS.md", on)
        cp = CODEX / "config.toml"
        backup(cp)
        set_codex_notify(cp, on, py, str(SCRIPT))
        link_skill(HOME / ".agents/skills", on)
        link_skill(CODEX / "skills", on)
        done.append("Codex")
    if shutil.which("opencode") or OPENCODE.exists():
        set_block(OPENCODE / "AGENTS.md", on)
        pf = OPENCODE / "plugins/relay.js"
        if on:
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(PLUGIN.replace("__PY__", json.dumps(py)).replace("__SCRIPT__", json.dumps(str(SCRIPT))))
        elif pf.exists():
            pf.unlink()
        link_skill(HOME / ".agents/skills", on)  # OpenCode also reads ~/.claude/skills
        cmd = OPENCODE / "commands/relay.md"  # OpenCode's / menu lists commands, not skills
        if on:
            cmd.parent.mkdir(parents=True, exist_ok=True)
            cmd.write_text(OPENCODE_CMD.replace("__SKILL__", str(HOME / ".agents/skills/relay/SKILL.md")))
        elif cmd.exists():
            cmd.unlink()
        done.append("OpenCode")
    word = "on" if on else "removed"
    print(f"relay: {word} for {', '.join(done) or 'nothing (no supported tool found)'}."
          + (" Restart them to load it." if on and done else ""))
    if on and not ROOTS_FILE.exists():
        print("relay: to see your recent projects when Claude Code starts, run: relay.py roots <your projects folder>")
    return done


# ---------- runner ----------
def choose(spec):
    """'codex:gpt-5.2-codex,claude' -> only these agents, in this order, with these models."""
    global AGENTS
    chosen = {}
    for item in spec.split(","):
        name, _, model = item.strip().partition(":")
        if name not in AGENTS:
            sys.exit(f"relay: unknown agent '{name}'; choose from {', '.join(AGENTS)}")
        chosen[name] = AGENTS[name] + (["--model", model] if model else [])  # all three CLIs take --model
    AGENTS = chosen


@traced("tool", "agent_cli")  # ponytail: records the full CLI output; trim if spans near 8 MiB
def run_agent(name):
    proc = subprocess.Popen([p.replace("{p}", PROMPT) for p in AGENTS[name]],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = []
    for line in proc.stdout:
        sys.stdout.write(line)
        out.append(line)
    proc.wait()
    return proc.returncode, "".join(out)


@traced("agent", "relay_run", root=True)
def run(task=None):
    handoff = Path(".relay/HANDOFF.md")
    if not handoff.exists():
        if not task:
            sys.exit('relay: no task yet. Usage: relay.py run "<task>"')
        handoff.parent.mkdir(exist_ok=True)
        handoff.write_text(TEMPLATE.format(task=task))
    bench = {}
    for _ in range(MAX_ROUNDS):
        if "STATUS: DONE" in handoff.read_text():
            return print("relay: done")
        ready = [a for a in AGENTS if bench.get(a, 0) <= time.time()]
        if not ready:
            wait = min(bench.values()) - time.time()
            if wait == float("inf"):
                sys.exit("relay: none of the chosen agent CLIs is installed")
            print(f"relay: every agent is limited, sleeping {wait / 60:.0f} min")
            time.sleep(max(wait, 1))
            continue
        name = ready[0]
        print(f"\nrelay: -> {name}")
        try:
            code, out = run_agent(name)
        except FileNotFoundError:
            print(f"relay: {name} is not installed, skipping")
            bench[name] = float("inf")
            continue
        limited = bool(LIMIT_RE.search(out[-3000:]))
        record(".", f"{name} (auto, {'limit hit' if limited else 'exit ' + str(code)})", out[-3000:])
        git(".", "add", "-A")
        git(".", "commit", "-qm", f"relay: checkpoint after {name}")
        if limited or code:
            bench[name] = time.time() + (LIMIT_COOLDOWN if limited else ERROR_COOLDOWN)
    print("relay: MAX_ROUNDS reached; run again to continue")


def selftest():
    for s in ["Claude AI usage limit reached|1733", "You've hit your usage limit.",
              "Error: 429 Too Many Requests", "rate_limit_error", "insufficient_quota"]:
        assert LIMIT_RE.search(s), s
    for s in ["All 42 tests passed", "edited src/limits.py", "port 4290 open"]:
        assert not LIMIT_RE.search(s), s
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["git", "init", "-q", t])
        for i in range(7):
            record(t, "codex", f"msg {i}")
        r = (Path(t) / ".relay/recent.md").read_text()
        assert r.count(SEP) == KEEP_TURNS and "msg 6" in r and "msg 1" not in r, r
        assert ".relay/" in (Path(t) / ".git/info/exclude").read_text()
    assert START not in strip_block("mine\n\n" + PROTOCOL + "\n") and "mine" in strip_block("mine\n" + PROTOCOL)
    assert all(s in PROTOCOL for s in SECTIONS), "PROTOCOL must name every HANDOFF.md section"
    good = "STATUS: IN PROGRESS\n" + "".join(f"\n## {s} (note)\nx\n" for s in SECTIONS)
    assert handoff_problems(good) == [], handoff_problems(good)
    assert handoff_problems("## Goal\nx") == ["first line must be STATUS: IN PROGRESS or STATUS: DONE"] + [
        f"missing section: ## {s}" for s in SECTIONS[1:]]
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["git", "init", "-q", t], check=True)
        for f in ("noted.py", "sneaky.py"):
            (Path(t) / f).write_text("x\n")
        (Path(t) / ".relay").mkdir()
        (Path(t) / ".relay/HANDOFF.md").write_text(good + "\nTouched noted.py\n")
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()) as out:
            show_status(t)
        unrecorded = out.getvalue().split("doesn't mention: inspect them and record them\n")[1]
        assert "sneaky.py" in unrecorded and "noted.py" not in unrecorded, out.getvalue()
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["git", "init", "-q", t], check=True)
        cfg = Path(t) / "config.toml"
        old = ["/usr/bin/example-notify", "turn-ended"]
        cfg.write_text("notify = " + toml_argv(old) + "\n\n[other]\nkeep = true\n")
        set_codex_notify(cfg, True, sys.executable, str(SCRIPT))
        set_codex_notify(cfg, True, sys.executable, str(SCRIPT))
        wrapped = codex_notify_assignment(cfg.read_text())[2]
        assert wrapped[2] == "notify" and json.loads(wrapped[3]) == old
        set_codex_notify(cfg, False, sys.executable, str(SCRIPT))
        assert codex_notify_assignment(cfg.read_text())[2] == old
        assert "[other]\nkeep = true" in cfg.read_text()
        set_codex_notify(cfg, True, sys.executable, str(SCRIPT))
        payload = json.dumps({"cwd": t, "last-assistant-message": "chained snapshot"})
        seen = Path(t) / "received.json"
        original = [sys.executable, "-c", "import pathlib,sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])", str(seen)]
        assert codex_notify([json.dumps(original), payload]) == 0
        assert seen.read_text() == payload
        assert "chained snapshot" in (Path(t) / ".relay/recent.md").read_text()
    global ROOTS_FILE
    saved = ROOTS_FILE
    with tempfile.TemporaryDirectory() as t:
        ROOTS_FILE = Path(t) / "roots"
        for i, (name, status) in enumerate([("old-app", "IN PROGRESS"), ("new-app", "IN PROGRESS"), ("done-app", "DONE")]):
            p = Path(t) / "code" / name
            subprocess.run(["git", "init", "-q", str(p)], check=True)
            record(p, "claude", "hi")
            (p / ".relay/HANDOFF.md").write_text(f"STATUS: {status}\n\n## Next step\nStep for {name}\n")
            os.utime(p / ".relay/HANDOFF.md", (time.time() - 100 + i, time.time() - 100 + i))
            for f in (p / ".relay").iterdir():
                os.utime(f, (time.time() - 100 + i * 10, time.time() - 100 + i * 10))
        ROOTS_FILE.write_text(f"{t}/code\n")
        found = find_projects()
        assert [p["path"].name for p in found] == ["new-app", "old-app"], found
        assert found[0]["next"] == "Step for new-app" and found[0]["who"].startswith("claude @ ")
    ROOTS_FILE = saved
    print("ok")


if __name__ == "__main__":
    if os.name == "nt" and not sys.flags.utf8_mode:  # Windows: read/write files as UTF-8 (default from Python 3.15)
        sys.exit(subprocess.run([sys.executable, "-X", "utf8", *sys.argv]).returncode)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["install", "uninstall", "run", "snapshot", "notify", "roots", "projects", "status", "selftest"])
    ap.add_argument("--hook", action="store_true", help="projects: print JSON for Claude Code's SessionStart hook")
    ap.add_argument("arg", nargs="*", help="task/payload; notify takes saved command JSON followed by Codex payload")
    ap.add_argument("--agents", help="comma list of agent[:model], e.g. codex:gpt-5.2-codex,claude:opus")
    ap.add_argument("--tool", help="snapshot: claude | codex | opencode")
    ap.add_argument("--cwd", help="snapshot: project folder (OpenCode passes it)")
    a = ap.parse_args()
    if a.agents:
        choose(a.agents)
    {
        "install": lambda: install(True),
        "uninstall": lambda: install(False),
        "run": lambda: run(a.arg[0] if a.arg else None),
        "snapshot": lambda: snapshot(a.tool, a.cwd, a.arg[0] if a.arg else None),
        "notify": lambda: sys.exit(codex_notify(a.arg)),
        "roots": lambda: set_roots(a.arg),
        "projects": lambda: projects(a.hook),
        "status": lambda: show_status(a.arg[0] if a.arg else "."),
        "selftest": selftest,
    }[a.cmd]()
