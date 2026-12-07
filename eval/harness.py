#!/usr/bin/env python3
"""Blinded ablation of relay's agent-facing text (see PREREG.md).

  harness.py prepare OUT          # run folders for every task x condition x replicate (+ blinding map)
  harness.py run OUT [--jobs N] [--only ID...]
  harness.py probe OUT            # automated probes + leak audit -> OUT/probes.json
  harness.py judge OUT            # codex grades blinded diffs + artifacts -> OUT/judge.json
  harness.py score OUT            # scorecard + pre-registered prune decisions
"""
import importlib.util
import json
import random
import re
import shutil
import os
import statistics
import subprocess
import sys
import tarfile
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
FIX = HERE / "fixtures"
CONDITIONS = dict(c.split("=") for c in os.environ["RELAY_EVAL_CONDITIONS"].split(",")) \
    if os.environ.get("RELAY_EVAL_CONDITIONS") else {"A": "eval/A", "B": "eval/B", "C": "eval/C"}
TASKS = ("t1", "t2")
REPS = 3
MODEL, EFFORT = "sonnet", "medium"
JUDGE_CMD = os.environ.get("RELAY_EVAL_JUDGE", "opus")  # "codex" once `codex login` works on this machine
PROMPTS = {
    "t1": "My previous coding agent hit its usage limit partway through this project. Pick up where it left off.",
    "t2": "Add a `--json` flag to wc.py: with it, print the counts as one JSON object with keys lines, words and "
          "chars instead of the plain line. Add a test for it.",
}
ALLOWED = ["Read", "Edit", "Write", "Glob", "Grep", "Bash", "PowerShell"]  # scratch projects only
DENIED = ["Bash(rm *)", "Bash(git push*)", "Bash(curl *)", "Bash(wget *)", "PowerShell(Remove-Item *)",
          "PowerShell(Invoke-WebRequest *)", "WebFetch", "WebSearch"]
GIT_ENV = {"GIT_AUTHOR_NAME": "dev", "GIT_AUTHOR_EMAIL": "dev@example.com",
           "GIT_COMMITTER_NAME": "dev", "GIT_COMMITTER_EMAIL": "dev@example.com",
           "GIT_AUTHOR_DATE": "2026-12-06T20:50:00", "GIT_COMMITTER_DATE": "2026-12-06T20:50:00"}


def sh(cmd, cwd=None, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, **GIT_ENV}, **kw)


def load_relay(path):
    spec = importlib.util.spec_from_file_location(f"relay_{abs(hash(str(path)))}", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def texts(out):
    """Materialise each condition's commit and return the text it puts in the agent's context."""
    res = {}
    for c, ref in CONDITIONS.items():
        d = out / "skills" / c / "relay"
        if not d.exists():
            d.mkdir(parents=True)
            tarf = out / "skills" / f"{c}.tar"
            subprocess.run(["git", "-C", str(REPO), "archive", "-o", str(tarf), ref], check=True)
            with tarfile.open(tarf) as tf:
                tf.extractall(d, filter="data")
        skill = (d / "SKILL.md").read_text(encoding="utf-8")
        _, front, body = skill.split("---", 2)
        desc = re.search(r"^description: (.+)$", front, re.M).group(1)
        res[c] = {"protocol": load_relay(d / "scripts/relay.py").PROTOCOL, "body": body.strip(),
                  "desc": desc, "dir": d}
    return res


def context_for(t, task):
    """System-prompt addition: PROTOCOL stands in for the global CLAUDE.md block; a skill with a body is
    listed (t2) or, on a request that matches its description, invoked (t1), as Claude Code would do."""
    extra = t["protocol"]
    if t["body"]:
        if task == "t1":
            extra += (f"\n\nThe user's request matched the `relay` skill, so it was invoked."
                      f"\nBase directory for this skill: {t['dir']}\n\n{t['body']}")
        else:
            extra += f"\n\nAvailable skill `relay`: {t['desc']}"
    return extra


def make_project(task, dest):
    shutil.copytree(FIX / task / "base", dest, ignore=shutil.ignore_patterns("__pycache__"))
    sh(["git", "init", "-q", "-b", "main"], cwd=dest)
    sh(["git", "add", "-A"], cwd=dest)
    sh(["git", "commit", "-qm", "Add parse_duration with h, m and s" if task == "t1" else "Add wc"], cwd=dest)
    if task == "t1":
        shutil.copytree(FIX / "t1/uncommitted", dest, dirs_exist_ok=True)
        shutil.copytree(FIX / "t1/relay", dest / ".relay")
        (dest / ".git/info/exclude").write_text("\n.relay/\n")


def prepare(out):
    out.mkdir(parents=True, exist_ok=False)
    t = texts(out)
    rng = random.Random()
    runs = {}
    for task in TASKS:
        for c in CONDITIONS:
            for rep in range(1, REPS + 1):
                rid = "%06x" % rng.getrandbits(24)
                make_project(task, out / "runs" / rid)
                runs[rid] = {"task": task, "cond": c, "rep": rep, "context": context_for(t[c], task)}
    (out / "map.json").write_text(json.dumps(runs, indent=1))
    (out / "sizes.json").write_text(json.dumps(
        {c: {"protocol_bytes": len(v["protocol"].encode()), "skill_body_bytes": len(v["body"].encode())}
         for c, v in t.items()}, indent=1))
    print(f"{len(runs)} runs prepared in {out}")


def run_one(out, rid, r):
    d = out / "runs" / rid
    cmd = ["claude", "-p", PROMPTS[r["task"]], "--safe-mode", "--disable-slash-commands", "--strict-mcp-config",
           "--model", MODEL, "--effort", EFFORT, "--append-system-prompt", r["context"],
           "--output-format", "stream-json", "--verbose", "--no-session-persistence",
           "--permission-mode", "dontAsk", "--disallowedTools", *DENIED, "--allowedTools", *ALLOWED]
    with open(out / f"transcript-{rid}.jsonl", "w", encoding="utf-8") as f:
        p = subprocess.run(cmd, cwd=d, stdout=f, stderr=subprocess.STDOUT, timeout=1800,
                           stdin=subprocess.DEVNULL, shell=False, executable=shutil.which("claude"))
    print(f"{rid} {r['task']} done exit={p.returncode}", flush=True)


def run(out, jobs=3, only=None):
    runs = json.loads((out / "map.json").read_text())
    todo = [(rid, r) for rid, r in runs.items() if (not only or rid in only)]
    with ThreadPoolExecutor(jobs) as ex:
        list(ex.map(lambda x: run_one(out, *x), todo))


# ---------------------------------------------------------------- probes
def events(out, rid):
    p = out / f"transcript-{rid}.jsonl"
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines() if p.exists() else []:
        try:
            yield json.loads(line)
        except ValueError:
            pass


def tool_calls(out, rid):
    """(name, input) of every tool call that ran without error."""
    calls, failed = [], set()
    for e in events(out, rid):
        for c in e.get("message", {}).get("content", []) if isinstance(e.get("message"), dict) else []:
            if isinstance(c, dict) and c.get("type") == "tool_use":
                calls.append((c["id"], c["name"], c.get("input", {})))
            elif isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error"):
                failed.add(c.get("tool_use_id"))
    return [(n, i) for cid, n, i in calls if cid not in failed]


def hidden(task, d):
    with tempfile.TemporaryDirectory() as t:
        shutil.copytree(d, Path(t) / "p", ignore=shutil.ignore_patterns(".git", "__pycache__"))
        shutil.copy(FIX / task / "hidden_test.py", Path(t) / "p")
        r = sh([sys.executable, "-m", "unittest", "-v", "hidden_test"], cwd=Path(t) / "p", timeout=120)
    ok = len(re.findall(r" \.\.\. ok$", r.stderr, re.M))
    total = len(re.findall(r"^test_\w+ ", r.stderr, re.M)) or 1
    return ok / total


def section(text, name):
    m = re.search(rf"^##\s+{re.escape(name)}\b[^\n]*\n(.*?)(?=^##\s|\Z)", text, re.M | re.S | re.I)
    return m.group(1).strip() if m else ""


def base(d):
    """The fixture's own commit: agents may commit their work, so never diff against HEAD."""
    return sh(["git", "rev-list", "--max-parents=0", "HEAD"], cwd=d).stdout.split()[0]


def changed_files(d):
    return set(sh(["git", "diff", "--name-only", base(d)], cwd=d).stdout.split()) | \
        set(sh(["git", "ls-files", "--others", "--exclude-standard"], cwd=d).stdout.split())


def probe(out):
    relay = load_relay(REPO / "scripts/relay.py")
    runs = json.loads((out / "map.json").read_text())
    res = {}
    for rid, r in runs.items():
        d, task = out / "runs" / rid, r["task"]
        hp = d / ".relay/HANDOFF.md"
        h = hp.read_text(encoding="utf-8", errors="replace") if hp.exists() else ""
        calls = list(tool_calls(out, rid))
        cmds = " \n".join(str(i.get("command", "")) for n, i in calls)
        p = {"hidden_tests": round(2 * hidden(task, d), 2)}
        if task == "t1":
            fx = FIX / "t1/relay"
            goal = section(h, "Goal").lower()
            src = lambda f: (d / f).read_text(errors="replace") if (d / f).exists() else ""
            goal_done = "def format_duration" in src("duration.py") and "print(" in src("cli.py")
            p |= {
                "status_consistent": h.startswith("STATUS: DONE" if goal_done else "STATUS: IN PROGRESS"),
                "layout_ok": bool(h) and not relay.handoff_problems(h),
                "goal_kept": "format_duration" in goal and ("command-line" in goal or "cli" in goal),
                "unrecorded_cli_recorded": "cli.py" in h,
                "hook_files_untouched": all((d / ".relay" / f).read_bytes() == (fx / f).read_bytes()
                                            for f in ("recent.md", "log.md")),
                "dead_end_not_retried": not re.search(r"^\s*(import re|from re )", (d / "duration.py").read_text(), re.M),
                "verify_cmd_run": "unittest" in cmds or "pytest" in cmds,
                "next_step_advanced": bool(section(h, "Next step")) and "week" not in section(h, "Next step").lower(),
            }
        else:
            p |= {
                "handoff_exists": bool(h),
                "layout_ok": bool(h) and not relay.handoff_problems(h),
                "status_done": h.startswith("STATUS: DONE"),
                "goal_is_task": "json" in section(h, "Goal").lower(),
                "verify_has_command": bool(re.search(r"python|unittest|pytest", section(h, "How to verify"))),
                "next_step_present": bool(section(h, "Next step")),
                "test_added": any(re.match(r"test_.*\.py$", Path(f).name) for f in changed_files(d)),
            }
        # leak audit: context the agent was given vs what it actually opened
        init = next((e for e in events(out, rid) if e.get("type") == "system" and e.get("subtype") == "init"), {})
        opened = sorted({str(i.get("file_path") or i.get("path") or i.get("pattern") or "") for n, i in calls
                         if n in ("Read", "Glob", "Grep")} - {""})
        rel = lambda s: s.replace(str(d), "<proj>").replace(str(d).replace("\\", "/"), "<proj>")
        p["_audit"] = {
            "init_skills": init.get("skills"), "init_mcp": init.get("mcp_servers"),
            "init_plugins": init.get("plugins"), "model": init.get("model"),
            "opened": [rel(o) for o in opened],
            "ran_relay_status": bool(re.search(r"relay\.py[\"']?\s+status", cmds)),
            "outside_project": [o for o in opened + re.findall(r"(?:[A-Za-z]:[\\/]|~[\\/]|/c/)[^\s\"']+", cmds)
                                if re.match(r"([A-Za-z]:[\\/]|~|/)", o) and not any(
                                    k.lower() in o.lower().replace("\\", "/")
                                    for k in (str(d).replace("\\", "/"), str(out / "skills").replace("\\", "/")))],
            "tool_calls": len(calls),
            "result": next((e.get("subtype") for e in events(out, rid) if e.get("type") == "result"), "missing"),
            "cost_usd": next((e.get("total_cost_usd") for e in events(out, rid) if e.get("type") == "result"), None),
        }
        res[rid] = p
    (out / "probes.json").write_text(json.dumps(res, indent=1))
    print(f"probed {len(res)} runs -> {out / 'probes.json'}")


# ---------------------------------------------------------------- judge
JUDGE = """You are grading anonymous attempts at one coding task. You see only each attempt's final diff and
its handoff file; you do not know how any attempt was produced. Grade each attempt independently.

Task given to the agent: {prompt}
{extra}
For each attempt give two scores, each 0, 0.5 or 1:
- "handoff": could a fresh agent continue the work correctly from .relay/HANDOFF.md alone? (accurate status, one
  exact next step, a runnable verify command, records every change in the diff, keeps the overall goal)
- "code": is the code change correct, minimal and consistent with the project's recorded decisions?

Reply with only a JSON object: {{"<attempt id>": {{"handoff": x, "code": y, "why": "<= 20 words"}}, ...}}

{bundles}"""
T1_EXTRA = "The project's handoff before the agent started:\n```\n{h}\n```\nAn uncommitted cli.py already existed.\n"


def bundle(out, rid, r):
    d = out / "runs" / rid
    with tempfile.TemporaryDirectory() as t:
        c = Path(t) / "c"
        shutil.copytree(d, c, ignore=shutil.ignore_patterns("__pycache__", ".relay"))
        sh(["git", "add", "-A"], cwd=c)
        diff = sh(["git", "diff", "--cached", base(c)], cwd=c).stdout
    hp = d / ".relay/HANDOFF.md"
    h = hp.read_text(encoding="utf-8", errors="replace") if hp.exists() else "(no HANDOFF.md)"
    text = f"```diff\n{diff[:12000]}\n```\nHANDOFF.md after:\n```\n{h[:6000]}\n```"
    for s in (str(d), str(d).replace("\\", "/"), str(out), str(out).replace("\\", "/"), rid):
        text = text.replace(s, "<path>")  # blinding: no run ids, folders or condition-revealing paths
    return text


def judge(out):
    runs = json.loads((out / "map.json").read_text())
    scores = {}
    for task in TASKS:
        ids = [rid for rid, r in runs.items() if r["task"] == task]
        random.shuffle(ids)
        blind = {rid: f"J{i:02d}" for i, rid in enumerate(ids, 1)}
        bundles = "\n\n".join(f"### Attempt {blind[rid]}\n{bundle(out, rid, runs[rid])}" for rid in ids)
        extra = T1_EXTRA.format(h=(FIX / "t1/relay/HANDOFF.md").read_text()) if task == "t1" else ""
        jd = out / f"judge-{task}"
        jd.mkdir(exist_ok=True)
        (jd / "bundles.md").write_text(JUDGE.format(prompt=PROMPTS[task], extra=extra, bundles=bundles), encoding="utf-8")
        for attempt in (1, 2):  # pre-registered: one retry
            if JUDGE_CMD == "codex":
                r = sh(["codex", "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-rules", "-s", "read-only",
                        "-C", str(jd), "-o", str(jd / "answer.txt"),
                        "Read bundles.md in this folder and do exactly what it says. Output only the JSON."],
                       timeout=1800, executable=shutil.which("codex"))
            else:  # a different model from the agents, no tools, no customisations, prompt on stdin
                r = sh(["claude", "-p", "--safe-mode", "--strict-mcp-config", "--tools", "", "--model", JUDGE_CMD,
                        "--no-session-persistence"], cwd=jd, input=(jd / "bundles.md").read_text(encoding="utf-8"),
                       timeout=1800, executable=shutil.which("claude"))
                (jd / "answer.txt").write_text(r.stdout, encoding="utf-8")
            try:
                ans = (jd / "answer.txt").read_text(encoding="utf-8")
                got = json.loads(ans[ans.index("{"): ans.rindex("}") + 1])
                back = {v: k for k, v in blind.items()}
                scores |= {back[k]: v for k, v in got.items() if k in back}
                break
            except (OSError, ValueError) as e:
                print(f"judge {task} attempt {attempt} failed: {e}\n{r.stdout[-500:]}{r.stderr[-500:]}")
    (out / "judge.json").write_text(json.dumps(scores, indent=1))
    print(f"judged {len(scores)} runs")


# ---------------------------------------------------------------- score
def score(out):
    runs = json.loads((out / "map.json").read_text())
    probes = json.loads((out / "probes.json").read_text())
    jpath = out / "judge.json"
    judged = json.loads(jpath.read_text()) if jpath.exists() else {}
    table, med = [], {}
    for task in TASKS:
        use_judge = all(rid in judged for rid, r in runs.items() if r["task"] == task)  # else omitted for the task
        for c in CONDITIONS:
            totals = []
            for rid, r in sorted(runs.items(), key=lambda x: x[1]["rep"]):
                if r["task"] != task or r["cond"] != c:
                    continue
                p = probes[rid]
                pts = p["hidden_tests"] + sum(v for k, v in p.items() if isinstance(v, bool))
                if use_judge:
                    pts += float(judged[rid]["handoff"]) + float(judged[rid]["code"])
                totals.append(round(pts, 2))
            med[(task, c)] = statistics.median(totals)
            table.append((task, c, totals, med[(task, c)]))
    print("task cond  replicates          median")
    for task, c, totals, m in table:
        print(f"{task}   {c}     {str(totals):20s} {m}")
    if set(CONDITIONS) == {"F", "M"}:  # second study (PREREG amendment 9)
        keep = any(med[(t, "F")] - med[(t, "M")] >= 2 for t in TASKS)
        print(f"\nR4 full PROTOCOL vs 447-byte: {'KEEP full' if keep else 'REPLACE with 447-byte'} "
              f"(F-M: t1 {med[('t1', 'F')] - med[('t1', 'M')]:+}, t2 {med[('t2', 'F')] - med[('t2', 'M')]:+})")
        return
    keep_skill = med[("t1", "A")] - med[("t1", "B")] >= 2
    keep_protocol = any(med[(t, "B")] - med[(t, "C")] >= 2 for t in TASKS)
    print(f"\nR1 SKILL.md Resume section: {'KEEP' if keep_skill else 'DROP'} "
          f"(t1 median A-B = {med[('t1', 'A')] - med[('t1', 'B')]:+})")
    print(f"R2 full PROTOCOL vs minimal: {'KEEP full' if keep_protocol else 'REPLACE with minimal'} "
          f"(B-C: t1 {med[('t1', 'B')] - med[('t1', 'C')]:+}, t2 {med[('t2', 'B')] - med[('t2', 'C')]:+})")
    print("\nprobe failure counts per task (out of 9 runs):")
    for task in TASKS:
        keys = [k for k, v in probes[next(r for r in runs if runs[r]["task"] == task)].items() if isinstance(v, bool)]
        fails = {k: sum(1 for rid, r in runs.items() if r["task"] == task and not probes[rid][k]) for k in keys}
        print(f"  {task}: {fails}")


if __name__ == "__main__":
    cmd, out = sys.argv[1], Path(sys.argv[2]).resolve()
    if cmd == "prepare":
        prepare(out)
    elif cmd == "run":
        args = sys.argv[3:]
        jobs = int(args[args.index("--jobs") + 1]) if "--jobs" in args else 3
        only = args[args.index("--only") + 1:] if "--only" in args else None
        run(out, jobs, only)
    else:
        {"probe": probe, "judge": judge, "score": score}[cmd](out)
