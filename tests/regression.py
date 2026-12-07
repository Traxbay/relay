#!/usr/bin/env python3
"""Regression suite for the relay installer (sandboxed HOME; live config untouched)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "relay.py"
PY = sys.executable
START, END = "<!-- relay:start -->", "<!-- relay:end -->"
SEP = "\n<!-- turn -->\n"
BASE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"

TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


def check(cond, msg, detail=""):
    if not cond:
        raise AssertionError(msg + (f"\n    detail: {detail}" if detail else ""))


def read(p):
    return Path(p).read_text()


def sub(home, *parts):
    return Path(home).joinpath(*parts)


def sandbox(tmp, stubs=("claude", "codex", "opencode")):
    home = Path(tmp) / "home"
    home.mkdir(parents=True)
    b = Path(tmp) / "bin"
    b.mkdir(parents=True)
    for name in stubs:
        p = b / name
        p.write_text("#!/bin/sh\nexit 0\n")
        p.chmod(0o755)
    (home / ".gitconfig").write_text("[user]\n\tname = Test\n\temail = test@example.com\n")
    env = dict(os.environ)
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),  # Path.home() on Windows reads this, not HOME: without it tests hit the real profile
        XDG_CONFIG_HOME=str(home / ".config"),
        CODEX_HOME=str(home / ".codex"),
        PATH=f"{b}:{BASE_PATH}",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.com",
        GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.com",
    )
    return home, env, b


def relay(env, *args, cwd=None, stdin=None, script=SCRIPT):
    return subprocess.run([PY, str(script), *args], cwd=cwd, env=env,
                          input=stdin, capture_output=True, text=True)


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True).stdout


def init_project(p):
    Path(p).mkdir(parents=True, exist_ok=True)
    git(p, "init", "-q")
    (Path(p) / "README.md").write_text("hello\n")
    git(p, "add", "-A")
    git(p, "commit", "-qm", "init")
    return Path(p)


def seed_user_config(home):
    sub(home, ".claude", "skills").mkdir(parents=True, exist_ok=True)
    sub(home, ".claude", "CLAUDE.md").write_text("# My rules\n\nBe nice.\n")
    sub(home, ".claude", "settings.json").write_text(json.dumps({
        "model": "opus",
        "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo user-hook"}]}]},
    }, indent=2) + "\n")
    sub(home, ".codex").mkdir(parents=True, exist_ok=True)
    sub(home, ".codex", "AGENTS.md").write_text("user codex rules\n")
    sub(home, ".config", "opencode").mkdir(parents=True, exist_ok=True)
    sub(home, ".config", "opencode", "AGENTS.md").write_text("user opencode rules\n")
    original_notify = ["/usr/bin/echo", "hi there]", "--flag=x"]
    sub(home, ".codex", "config.toml").write_text(
        'model = "gpt"\nnotify = ' + json.dumps(original_notify) + '\n\n[other]\nkeep = true\n')
    return original_notify


def notify_argv(cfg):
    for line in read(cfg).splitlines():
        if line.strip().startswith("notify"):
            return json.loads(line.split("=", 1)[1].strip())
    return None


def stop_hooks(home):
    return json.loads(read(sub(home, ".claude", "settings.json")))["hooks"]["Stop"]


# ---------------------------------------------------------------- static
@test
def static_selftest_and_compile(tmp):
    r = relay(dict(os.environ), "selftest")
    check(r.returncode == 0 and r.stdout.strip() == "ok", "selftest failed", r.stdout + r.stderr)
    r = subprocess.run([PY, "-m", "py_compile", str(SCRIPT)], capture_output=True, text=True)
    check(r.returncode == 0, "py_compile failed", r.stderr)


@test
def no_hardcoded_home_or_windows_only_assumptions(tmp):
    src = read(SCRIPT)
    check("/Users/" not in src, "script hardcodes a macOS home path")
    check("os.name == \"nt\"" in src, "Windows utf8 re-exec guard missing")
    check("subprocess.run([sys.executable, \"-X\", \"utf8\"" in src, "utf8 re-exec not present")


@test
def docs_match_code(tmp):
    """Facts README.md and SKILL.md state must match the code, so prose can't drift."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("relay_mod", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    readme, skill = read(REPO / "README.md"), read(REPO / "SKILL.md")
    check(skill.startswith("---\nname: relay\n"), "SKILL.md frontmatter must start with name: relay (link_skill relies on it)")
    check(f"last {m.KEEP_TURNS} turns" in readme, "README turn count != KEEP_TURNS")
    check(f"after {m.MAX_ROUNDS} rounds" in readme, "README round limit != MAX_ROUNDS")
    check(f"for {m.LIMIT_COOLDOWN // 3600} hour" in readme, "README cooldown != LIMIT_COOLDOWN")
    cmds = set(re.findall(r"(?:relay\.py|<relay>) (\w+)", readme + skill + read(SCRIPT)))
    choices = set(re.search(r'choices=\[([^\]]*)\]', read(SCRIPT)).group(1).replace('"', "").replace(" ", "").split(","))
    check(cmds <= choices, "docs mention subcommands the CLI lacks", cmds - choices)
    for spec_ in re.findall(r"--agents ([\w:.,-]+)", readme + skill):
        names = {a.partition(":")[0] for a in spec_.split(",")}
        check(names <= set(m.AGENTS), "docs name an unknown agent", spec_)


# ---------------------------------------------------------- fresh install
@test
def fresh_install_writes_everything(tmp):
    home, env, _ = sandbox(tmp)
    original_notify = seed_user_config(home)
    r = relay(env, "install")
    check(r.returncode == 0, "install exited nonzero", r.stderr)
    check("Claude Code, Codex, OpenCode" in r.stdout, "install did not report all tools", r.stdout)

    # rules blocks: user text kept, exactly one protocol block
    for p in (sub(home, ".claude/CLAUDE.md"), sub(home, ".codex/AGENTS.md"),
              sub(home, ".config/opencode/AGENTS.md")):
        t = read(p)
        check(t.count(START) == 1 and t.count(END) == 1, f"protocol block count wrong in {p}", t)
        check(".relay/HANDOFF.md" in t, f"protocol missing in {p}")
    check("Be nice." in read(sub(home, ".claude/CLAUDE.md")), "user CLAUDE.md text lost")
    check("user codex rules" in read(sub(home, ".codex/AGENTS.md")), "user AGENTS.md lost")
    check("user opencode rules" in read(sub(home, ".config/opencode/AGENTS.md")), "user text lost")

    # claude hooks
    stops = stop_hooks(home)
    check(sum("relay.py" in json.dumps(h) for h in stops) == 1, "relay Stop hook count != 1", stops)
    check(any("echo user-hook" in json.dumps(h) for h in stops), "user Stop hook lost", stops)
    check(json.loads(read(sub(home, ".claude/settings.json")))["model"] == "opus", "settings.json mangled")
    check(sub(home, ".claude/settings.json.relay-bak").exists(), "settings backup missing")

    # codex notify chained, unrelated config kept
    wrapped = notify_argv(sub(home, ".codex/config.toml"))
    check(wrapped and wrapped[2] == "notify", "codex notify not wrapped", wrapped)
    check(json.loads(wrapped[3]) == original_notify, "original codex notify argv not preserved", wrapped)
    cfg = read(sub(home, ".codex/config.toml"))
    check('[other]\nkeep = true' in cfg, "unrelated config.toml content lost", cfg)
    check(sub(home, ".codex/config.toml.relay-bak").exists(), "config backup missing")

    # skills copied, not symlinked, clean of dev junk
    for d in (sub(home, ".claude/skills/relay"), sub(home, ".agents/skills/relay"),
              sub(home, ".codex/skills/relay")):
        check(d.is_dir() and not d.is_symlink(), f"skill not a real copy: {d}")
        check((d / "SKILL.md").exists(), f"SKILL.md missing in {d}")
        check(not (d / ".git").exists() and not (d / ".relay").exists(), f"dev junk copied to {d}")

    # opencode plugin + command
    plugin = read(sub(home, ".config/opencode/plugins/relay.js"))
    # the plugin holds JS string literals (json.dumps), so non-ASCII and Windows paths appear escaped
    check(json.dumps(str(SCRIPT)) in plugin and json.dumps(PY) in plugin, "plugin lacks absolute python/script paths", plugin)
    cmd_path = sub(home, ".config/opencode/commands/relay.md")
    cmd = read(cmd_path)
    check("__SKILL__" not in cmd, "command still has placeholder", cmd)
    check("Load the `relay` skill" in cmd, "command does not invoke the skill", cmd)
    skill_ref = str(sub(home, ".agents/skills/relay/SKILL.md"))
    check(skill_ref in cmd and Path(skill_ref).exists(), "command fallback path wrong/missing", cmd)
    check("$ARGUMENTS" in cmd, "command does not forward $ARGUMENTS", cmd)


@test
def opencode_plugin_is_valid_js(tmp):
    if not shutil.which("node"):
        return
    home, env, _ = sandbox(tmp)
    check(relay(env, "install").returncode == 0, "install failed")
    src = sub(home, ".config/opencode/plugins/relay.js")
    mjs = Path(tmp) / "relay.mjs"
    mjs.write_text(read(src))
    r = subprocess.run(["node", "--check", str(mjs)], capture_output=True, text=True)
    check(r.returncode == 0, "installed OpenCode plugin is not valid JS", r.stderr)


# ------------------------------------------------------------ idempotency
@test
def install_is_idempotent(tmp):
    home, env, _ = sandbox(tmp)
    seed_user_config(home)
    check(relay(env, "install").returncode == 0, "first install failed")
    files = [sub(home, ".claude/CLAUDE.md"), sub(home, ".codex/AGENTS.md"),
             sub(home, ".config/opencode/AGENTS.md"), sub(home, ".claude/settings.json"),
             sub(home, ".codex/config.toml"), sub(home, ".config/opencode/plugins/relay.js"),
             sub(home, ".config/opencode/commands/relay.md")]
    first = {p: read(p) for p in files}
    bak = read(sub(home, ".claude/settings.json.relay-bak"))
    mtime = sub(home, ".claude/settings.json.relay-bak").stat().st_mtime_ns
    time.sleep(0.01)
    r = relay(env, "install")
    check(r.returncode == 0, "second install failed", r.stderr)
    for p in files:
        check(read(p) == first[p], f"second install changed {p}")
    check(read(sub(home, ".claude/settings.json.relay-bak")) == bak, "backup overwritten on reinstall")
    check(sub(home, ".claude/settings.json.relay-bak").stat().st_mtime_ns == mtime, "backup rewritten")
    check(read(sub(home, ".codex/config.toml")).count('"notify"') == 1, "codex notify double-wrapped")
    check(read(sub(home, ".claude/CLAUDE.md")).count(START) == 1, "protocol duplicated")
    check(sum("relay.py" in json.dumps(h) for h in stop_hooks(home)) == 1, "Stop hook duplicated")


@test
def reinstall_refreshes_stale_copy(tmp):
    home, env, _ = sandbox(tmp)
    check(relay(env, "install").returncode == 0, "install failed")
    stale = sub(home, ".agents/skills/relay/STALE.md")
    stale.write_text("old version")
    check(relay(env, "install").returncode == 0, "reinstall failed")
    check(not stale.exists(), "reinstall did not refresh the copied skill")


@test
def install_leaves_foreign_skill_alone(tmp):
    home, env, _ = sandbox(tmp)
    foreign = sub(home, ".claude/skills/relay")
    foreign.mkdir(parents=True)
    (foreign / "SKILL.md").write_text("---\nname: something-else\n---\nkeep me\n")
    check(relay(env, "install").returncode == 0, "install failed")
    check((foreign / "SKILL.md").exists() and "keep me" in read(foreign / "SKILL.md"),
          "install clobbered a foreign skill folder")


@test
def install_converts_old_symlinked_skill(tmp):
    """Upgrade path: earlier relay versions symlinked the skill, and Claude Code ignores that."""
    home, env, _ = sandbox(tmp)
    for d in (sub(home, ".claude/skills"), sub(home, ".agents/skills"), sub(home, ".codex/skills")):
        d.mkdir(parents=True)
        (d / "relay").symlink_to(REPO, target_is_directory=True)
    check(relay(env, "install").returncode == 0, "install failed")
    for d in (sub(home, ".claude/skills"), sub(home, ".agents/skills"), sub(home, ".codex/skills")):
        dest = d / "relay"
        check(not dest.is_symlink(), f"old symlink kept instead of a copy: {dest}")
        check((dest / "SKILL.md").exists(), f"skill not usable at {dest}")


@test
def cloned_skill_folder_is_left_alone(tmp):
    home, env, _ = sandbox(tmp)
    dest = sub(home, ".agents/skills/relay")
    dest.parent.mkdir(parents=True)
    shutil.copytree(REPO, dest, ignore=shutil.ignore_patterns(".git", ".relay", "__pycache__"))
    marker = dest / "MARKER"
    marker.write_text("cloned in place")
    copied_script = dest / "scripts/relay.py"
    r = relay(env, "install", script=copied_script)
    check(r.returncode == 0, "install failed", r.stderr)
    check(marker.exists(), "install replaced a repo cloned straight into the skills folder")
    r = relay(env, "uninstall", script=copied_script)
    check(marker.exists(), "uninstall deleted a repo cloned into the skills folder")


# --------------------------------------------------------------- uninstall
@test
def uninstall_round_trip(tmp):
    home, env, _ = sandbox(tmp)
    original_notify = seed_user_config(home)
    original_claude = read(sub(home, ".claude/CLAUDE.md"))
    original_settings = json.loads(read(sub(home, ".claude/settings.json")))
    check(relay(env, "install").returncode == 0, "install failed")
    r = relay(env, "uninstall")
    check(r.returncode == 0, "uninstall failed", r.stderr)
    check("removed for Claude Code, Codex, OpenCode" in r.stdout, "uninstall output", r.stdout)

    for p in (sub(home, ".claude/CLAUDE.md"), sub(home, ".codex/AGENTS.md"),
              sub(home, ".config/opencode/AGENTS.md")):
        t = read(p)
        check(START not in t and ".relay/HANDOFF.md" not in t, f"protocol left in {p}", t)
    check("Be nice." in read(sub(home, ".claude/CLAUDE.md")), "user CLAUDE.md text lost on uninstall")
    check("user codex rules" in read(sub(home, ".codex/AGENTS.md")), "user AGENTS.md lost on uninstall")

    s = json.loads(read(sub(home, ".claude/settings.json")))
    check(not any("relay.py" in json.dumps(h) for h in s["hooks"]["Stop"]), "relay Stop hook left behind")
    check(s["hooks"]["Stop"] == original_settings["hooks"]["Stop"], "user Stop hooks not restored", s)
    check(s["model"] == "opus", "settings.json mangled")
    check(json.loads(read(sub(home, ".claude/settings.json.relay-bak"))) == original_settings,
          "backup changed")

    check(notify_argv(sub(home, ".codex/config.toml")) == original_notify,
          "codex notify not restored", notify_argv(sub(home, ".codex/config.toml")))
    check("[other]\nkeep = true" in read(sub(home, ".codex/config.toml")), "config.toml content lost")

    for p in (sub(home, ".config/opencode/plugins/relay.js"),
              sub(home, ".config/opencode/commands/relay.md")):
        check(not p.exists(), f"uninstall left {p}")
    for d in (sub(home, ".claude/skills/relay"), sub(home, ".agents/skills/relay"),
              sub(home, ".codex/skills/relay")):
        check(not d.exists(), f"uninstall left skill copy {d}")


@test
def uninstall_without_install_is_harmless(tmp):
    home, env, _ = sandbox(tmp, stubs=())
    sub(home, ".claude").mkdir()
    sub(home, ".claude/CLAUDE.md").write_text("mine\n")
    r = relay(env, "uninstall")
    check(r.returncode == 0, "uninstall failed", r.stderr)
    check("mine" in read(sub(home, ".claude/CLAUDE.md")), "user file lost")
    check(not sub(home, ".claude/settings.json").exists(), "uninstall invented a settings.json")


@test
def codex_config_without_notify_round_trips(tmp):
    home, env, _ = sandbox(tmp)
    cfg = sub(home, ".codex/config.toml")
    cfg.parent.mkdir(parents=True)
    cfg.write_text('model = "gpt"')  # deliberately no trailing newline
    check(relay(env, "install").returncode == 0, "install failed")
    t = read(cfg)
    check(t.startswith('model = "gpt"\nnotify = '), "install merged the notify line", t)
    check(notify_argv(cfg)[2] == "notify", "notify not installed", t)
    check(relay(env, "uninstall").returncode == 0, "uninstall failed")
    check("notify" not in read(cfg), "uninstall left a notify line", read(cfg))
    check('model = "gpt"' in read(cfg), "model line lost", read(cfg))


@test
def multiline_notify_array_is_parsed(tmp):
    home, env, _ = sandbox(tmp)
    cfg = sub(home, ".codex/config.toml")
    cfg.parent.mkdir(parents=True)
    original = ["/usr/bin/echo", "a]b", '"quoted"']
    cfg.write_text('notify = [\n  "/usr/bin/echo",\n  "a]b",\n  "\\"quoted\\"",\n]\n')
    check(relay(env, "install").returncode == 0, "install failed")
    check(json.loads(notify_argv(cfg)[3]) == original, "multiline notify misparsed", notify_argv(cfg))
    check(relay(env, "uninstall").returncode == 0, "uninstall failed")
    check(notify_argv(cfg) == original, "multiline notify not restored", notify_argv(cfg))


@test
def only_installed_tools_are_touched(tmp):
    home, env, _ = sandbox(tmp, stubs=("codex",))
    check(relay(env, "install").returncode == 0, "install failed")
    check("Codex" in read(sub(home, ".agents/skills/relay/SKILL.md")), "codex skill copy missing")
    check(not sub(home, ".claude").exists(), "claude dir created without claude")
    check(not sub(home, ".config/opencode").exists(), "opencode dir created without opencode")
    home2, env2, _ = sandbox(Path(tmp) / "none", stubs=())
    r = relay(env2, "install")
    check(r.returncode == 0 and "nothing (no supported tool found)" in r.stdout,
          "no-tool install message wrong", r.stdout)


# --------------------------------------------------------------- snapshots
@test
def opencode_and_codex_snapshots(tmp):
    home, env, _ = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    (proj / "app.py").write_text("x = 1\n")
    payload = json.dumps({"cwd": str(proj), "last-assistant-message": "added x"})
    r = relay(env, "snapshot", "--tool", "codex", payload, cwd=str(Path(tmp)))
    check(r.returncode == 0, "codex snapshot failed", r.stderr)
    recent = read(proj / ".relay/recent.md")
    check("added x" in recent and "codex" in recent, "codex snapshot not recorded", recent)
    check("app.py" in recent, "changed files missing from snapshot", recent)
    check(".relay/" in read(proj / ".git/info/exclude"), ".relay not excluded via .git/info/exclude")
    check(not (proj / ".gitignore").exists(), "snapshot wrote a .gitignore")
    check(".relay" not in git(proj, "status", "--short"), ".relay shows up in git status")

    r = relay(env, "snapshot", "--tool", "opencode", "--cwd", str(proj))
    check(r.returncode == 0, "opencode snapshot failed", r.stderr)
    recent = read(proj / ".relay/recent.md")
    check("opencode" in recent and "(not captured)" in recent, "opencode snapshot wrong", recent)
    check(read(proj / ".relay/log.md").count("opencode") == 1, "log.md not updated")


@test
def claude_snapshot_uses_transcript(tmp):
    home, env, _ = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    transcript = proj / "t.jsonl"
    lines = [
        {"type": "user", "message": {"content": "hi"}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "first reply"}]}},
        {"type": "assistant", "message": {"content": [
            {"type": "text", "text": "final reply"},
            {"type": "tool_use", "name": "bash"}]}},
    ]
    transcript.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    payload = json.dumps({"cwd": str(proj), "transcript_path": str(transcript), "hook_event_name": "Stop"})
    r = relay(env, "snapshot", "--tool", "claude", stdin=payload)
    check(r.returncode == 0, "claude snapshot failed", r.stderr)
    recent = read(proj / ".relay/recent.md")
    check("final reply" in recent, "transcript text not captured", recent)
    check("first reply" not in recent, "captured the wrong (older) reply", recent)
    check("claude" in recent, "tool name missing", recent)


@test
def claude_stop_hook_enforces_handoff(tmp):
    """Ablation (eval/REPORT.md): agents broke the layout or skipped changed files; the Stop hook sends them back once."""
    home, env, _ = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    stop = lambda **k: relay(env, "snapshot", "--tool", "claude", stdin=json.dumps({"cwd": str(proj), **k}))
    (proj / "new.py").write_text("x\n")
    r = stop()
    check(r.returncode == 0 and r.stdout.strip() == "", "blocked a project that has no HANDOFF.md", r.stdout)
    (proj / ".relay/HANDOFF.md").write_text("Goal: something\n")
    r = stop()
    reason = json.loads(r.stdout)["reason"] if r.stdout.strip() else ""
    check(json.loads(r.stdout or "{}").get("decision") == "block", "bad handoff not blocked", r.stdout + r.stderr)
    check("STATUS" in reason and "## Next step" in reason and "new.py" in reason, "block reason incomplete", reason)
    check(stop(stop_hook_active=True).stdout.strip() == "", "blocked twice in a row (would loop)")
    good = "STATUS: IN PROGRESS\n" + "".join(f"\n## {s}\nnew.py\n" for s in
                                             ("Goal", "Status", "Next step", "How to verify", "Decisions", "Dead ends", "Gotchas"))
    (proj / ".relay/HANDOFF.md").write_text(good)
    check(stop().stdout.strip() == "", "blocked a complete handoff")


@test
def snapshot_rotation_and_truncation(tmp):
    home, env, _ = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    (proj / "f").write_text("1\n")
    for i in range(7):
        payload = json.dumps({"cwd": str(proj), "last-assistant-message": f"msg {i}"})
        check(relay(env, "snapshot", "--tool", "codex", payload).returncode == 0, f"snapshot {i} failed")
    recent = read(proj / ".relay/recent.md")
    check(recent.count(SEP) == 5, "did not keep exactly 5 turns", recent.count(SEP))
    check("msg 6" in recent and "msg 1" not in recent, "wrong turns kept", recent)
    check(recent.index("msg 6") < recent.index("msg 2"), "turns not newest-first")
    big = json.dumps({"cwd": str(proj), "last-assistant-message": "x" * 9000})
    check(relay(env, "snapshot", "--tool", "codex", big).returncode == 0, "big snapshot failed")
    body = read(proj / ".relay/recent.md").split("Last message:")[1]
    check(len(body) < 4200, "message not truncated", len(body))


@test
def snapshot_failures_never_break_the_agent(tmp):
    home, env, _ = sandbox(tmp)
    r = relay(env, "snapshot", "--tool", "codex", "{not json", cwd=tmp)
    check(r.returncode == 0, "bad payload should not fail the hook", r.stderr)
    check("relay snapshot skipped" in r.stderr, "no diagnostic for bad payload", r.stderr)
    plain = Path(tmp) / "notgit"
    plain.mkdir()
    r = relay(env, "snapshot", "--tool", "opencode", "--cwd", str(plain))
    check(r.returncode == 0, "non-git cwd should not fail the hook", r.stderr)
    check(not (plain / ".relay").exists(), "created .relay outside git")


# ---------------------------------------------------------- codex notify
@test
def notify_chains_original_and_snapshots(tmp):
    home, env, _ = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    seen = Path(tmp) / "seen.txt"
    original = [PY, "-c", "import pathlib,sys;pathlib.Path(sys.argv[1]).write_text(sys.argv[2])", str(seen)]
    payload = json.dumps({"cwd": str(proj), "last-assistant-message": "via notify"})
    r = relay(env, "notify", json.dumps(original), payload)
    check(r.returncode == 0, "notify failed", r.stderr)
    check(seen.read_text() == payload, "chained notify got the wrong payload", seen.read_text())
    check("via notify" in read(proj / ".relay/recent.md"), "notify did not snapshot")


@test
def notify_propagates_original_exit_and_survives_missing_binary(tmp):
    home, env, _ = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    payload = json.dumps({"cwd": str(proj), "last-assistant-message": "still saved"})
    original = [PY, "-c", "import sys;sys.exit(7)"]
    r = relay(env, "notify", json.dumps(original), payload)
    check(r.returncode == 7, "original exit code not propagated", str(r.returncode) + r.stderr)
    check("still saved" in read(proj / ".relay/recent.md"), "snapshot skipped when original fails")
    broken = ["/no/such/binary"]
    r = relay(env, "notify", json.dumps(broken), payload)
    check(r.returncode == 1, "missing original binary should report 1", str(r.returncode) + r.stderr)
    check("still saved" in read(proj / ".relay/recent.md"), "snapshot skipped when original missing")


@test
def notify_rejects_bad_saved_command(tmp):
    home, env, _ = sandbox(tmp)
    r = relay(env, "notify", '{"not": "a list"}', "{}")
    check(r.returncode == 2, "bad saved command should exit 2", str(r.returncode))
    check("invalid saved command" in r.stderr, "no diagnostic", r.stderr)
    r = relay(env, "notify")
    check(r.returncode == 2, "missing args should exit 2", str(r.returncode))


# ---------------------------------------------------------------- runner
def agent_stub(b, name, body, args_file=None):
    p = b / name
    script = "#!/bin/sh\n"
    if args_file:
        script += f'printf "%s\\n" "$@" > "{args_file}"\n'
    p.write_text(script + body)
    p.chmod(0o755)


@test
def runner_creates_handoff_and_stops_on_done(tmp):
    home, env, b = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    agent_stub(b, "claude",
               'printf "\\nSTATUS: DONE\\n" >> .relay/HANDOFF.md\n'
               'echo "edited" >> README.md\n'
               'echo "all good"\n',
               args_file=Path(tmp) / "args.txt")
    r = relay(env, "run", "Build X", "--agents", "claude", cwd=proj)
    check(r.returncode == 0, "runner failed", r.stderr)
    handoff = read(proj / ".relay/HANDOFF.md")
    check("Build X" in handoff and "STATUS: DONE" in handoff, "handoff not started/finished", handoff)
    check("relay: -> claude" in r.stdout and "relay: done" in r.stdout, "runner output wrong", r.stdout)
    args = read(Path(tmp) / "args.txt")
    check("Continue the task in .relay/HANDOFF.md" in args, "prompt not passed to agent", args)
    check("--permission-mode" in args, "claude flags missing", args)
    check("relay: checkpoint after claude" in git(proj, "log", "--oneline"), "no checkpoint commit",
          git(proj, "log", "--oneline"))
    check("claude (auto, exit 0)" in read(proj / ".relay/log.md"), "runner did not log the turn")


@test
def runner_passes_model_and_prefers_order(tmp):
    home, env, b = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    agent_stub(b, "codex",
               'printf "\\nSTATUS: DONE\\n" >> .relay/HANDOFF.md\n'
               'echo "edited" >> README.md\n',
               args_file=Path(tmp) / "codex-args.txt")
    r = relay(env, "run", "Build Y", "--agents", "codex:gpt-5.2-codex,claude", cwd=proj)
    check(r.returncode == 0, "runner failed", r.stderr)
    args = read(Path(tmp) / "codex-args.txt")
    check("--model" in args and "gpt-5.2-codex" in args, "model not passed through", args)
    check("--sandbox" in args and "workspace-write" in args, "codex sandbox flags missing", args)
    check("relay: -> codex" in r.stdout and "-> claude" not in r.stdout, "agent order ignored", r.stdout)


@test
def runner_fails_over_on_limit_and_missing_cli(tmp):
    home, env, b = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    agent_stub(b, "claude", 'echo "You\'ve hit your usage limit."\n')
    agent_stub(b, "codex",
               'printf "\\nSTATUS: DONE\\n" >> .relay/HANDOFF.md\n'
               'echo "edited" >> README.md\n')
    r = relay(env, "run", "Build Z", "--agents", "claude,codex", cwd=proj)
    check(r.returncode == 0, "runner failed", r.stderr)
    check("-> claude" in r.stdout and "-> codex" in r.stdout, "did not fail over on limit", r.stdout)
    check("relay: done" in r.stdout, "runner never finished", r.stdout)
    check("claude (auto, limit hit)" in read(proj / ".relay/log.md"), "limit not recorded")

    proj2 = init_project(Path(tmp) / "proj2")
    (b / "codex").unlink()
    agent_stub(b, "claude",
               'printf "\\nSTATUS: DONE\\n" >> .relay/HANDOFF.md\n'
               'echo "edited" >> README.md\n')
    r = relay(env, "run", "Build W", "--agents", "codex,claude", cwd=proj2)
    check(r.returncode == 0, "runner failed with missing CLI", r.stderr)
    check("codex is not installed, skipping" in r.stdout, "missing CLI not skipped", r.stdout)
    check("relay: done" in r.stdout, "did not finish after skipping", r.stdout)


@test
def runner_rejects_unknown_agent_and_missing_task(tmp):
    home, env, b = sandbox(tmp)
    proj = init_project(Path(tmp) / "proj")
    r = relay(env, "run", "x", "--agents", "bogus", cwd=proj)
    check(r.returncode != 0 and "unknown agent 'bogus'" in r.stderr, "unknown agent not rejected", r.stderr)
    empty = Path(tmp) / "empty"
    empty.mkdir()
    r = relay(env, "run", cwd=empty)
    check(r.returncode != 0 and "no task yet" in r.stderr, "missing task not rejected", r.stderr)
    check(not (empty / ".relay").exists(), "created .relay without a task")


def main():
    failures = []
    t0 = time.time()
    for fn in TESTS:
        name = fn.__name__
        with tempfile.TemporaryDirectory(prefix=f"relay-{name[:20]}-") as tmp:
            try:
                fn(Path(tmp))
                print(f"PASS  {name}")
            except Exception as e:
                failures.append((name, e))
                print(f"FAIL  {name}: {e}")
                if os.environ.get("VERBOSE"):
                    traceback.print_exc()
    dt = time.time() - t0
    print(f"\n{len(TESTS) - len(failures)}/{len(TESTS)} passed in {dt:.1f}s")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
