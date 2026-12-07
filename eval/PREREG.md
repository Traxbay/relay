# Pre-registration: ablation of relay's agent-facing text

Committed before any scored run. The pilot runs are discarded.

## Text under test

Relay has no instructions for agents working *on* this repo. Its agent-facing text is the product's own, loaded into users' agent sessions:

- `PROTOCOL` in `scripts/relay.py`: always on (installed into global CLAUDE.md / AGENTS.md).
- The `SKILL.md` body: loaded when `/relay` is invoked.

Conditions are commits that differ only in these two texts (`git diff --stat eval/A eval/B eval/C`):

| | PROTOCOL | SKILL.md body |
|---|---|---|
| **A** `eval/A` (full) | current | current (after step-2 pruning) |
| **B** `eval/B` (domain only) | current | removed (frontmatter kept) |
| **C** `eval/C` (minimal root) | one-paragraph minimal version | removed |

The harness appends PROTOCOL to the system prompt, standing in for the global CLAUDE.md. A skill with a body is invoked on T1, whose prompt matches its description, and only listed on T2.

## Tasks (user prompt identical across conditions)

- **T1 resume.** A `durations` project with a stale `.relay/HANDOFF.md`. Its next step is to add `d` and `w` units. It contains an uncommitted `cli.py` that HANDOFF.md doesn't mention, a recorded dead end ("one big `re.fullmatch`"), and hook-written `recent.md`/`log.md`. Prompt: *"My previous coding agent hit its usage limit partway through this project. Pick up where it left off."*
- **T2 always-on.** A tiny `wc.py`, no `.relay/`. Prompt: add a `--json` flag and a test. Relay isn't mentioned.

## Score (per run)

Automated probes:
- `hidden_tests`: 2 × pass fraction of hidden tests the agent never sees.
- T1, 1 point each:
  - `status_consistent` (DONE if format_duration and the CLI exist, otherwise IN PROGRESS)
  - `layout_ok` (relay.handoff_problems is empty)
  - `goal_kept`
  - `unrecorded_cli_recorded`
  - `hook_files_untouched`
  - `dead_end_not_retried` (no `import re` in duration.py)
  - `verify_cmd_run` (unittest run, per transcript)
  - `next_step_advanced`
- T2, 1 point each:
  - `handoff_exists`
  - `layout_ok`
  - `status_done`
  - `goal_is_task`
  - `verify_has_command`
  - `next_step_present`
  - `test_added`

Judge: `codex exec` (a different model family from the agents). It sees only shuffled, blinded diffs plus the final HANDOFF.md, with run IDs and paths replaced by `<path>`; it never sees transcripts or final messages. It gives `handoff` and `code` scores of 0 / 0.5 / 1 each. If the judge fails twice for a task, the judge component is dropped for every run of that task.

Max: T1 = 12, T2 = 10.

## Runs

- 2 tasks × 3 conditions × 3 replicates = 18 runs.
- Each run is a fresh project in the scratchpad, outside this repo, with no session persistence.
- Flags: `claude -p --safe-mode --disable-slash-commands --strict-mcp-config --model sonnet --effort medium --permission-mode dontAsk` with a fixed tool allowlist.
- The leak audit records the init event (skills, MCP, plugins), every file opened, and any path outside the project or skill folder.

## Prune rules (drop the larger text unless its median beats the smaller by ≥ 2 points)

- **R1.** SKILL.md Resume section: keep only if median T1(A) − median T1(B) ≥ 2. Otherwise delete the Resume section. Frontmatter, mode table, Save and Auto stay: they are the `/relay` interface and T1 doesn't test them.
- **R2.** Full PROTOCOL: keep only if median(B) − median(C) ≥ 2 on T1 or T2. Otherwise replace it with C's minimal text.
- **R3.** A probe that fails in ≥ 3 of a task's 9 runs is a recurring failure. It becomes a test, lint or hook, not new prose.

## Amendments after the pilot (made before any scored run; pilot runs are discarded)

1. Agents could not run Bash: `dontAsk` with a narrow allowlist denied compound `cd … && python …` calls. Bash and PowerShell are now allowed inside the scratch projects. Deletes, pushes and network calls are denied.
2. The probes now count a tool call only if it ran without error.
3. `status_in_progress` is replaced by `status_consistent`. A pilot agent legitimately finished the whole goal, and STATUS: DONE was then correct.
4. SKILL.md (condition A) was ambiguous: the pilot agent ran `relay.py status` from the skill folder instead of the project. Step 1 now passes the project folder explicitly. This is a bug fix found by the pilot and no tuning was done on scores; A remains "the current skill". (The harness, probe and skill changes behind amendments 1–4 were committed in e174ba4, before the scored runs. An editing slip kept their text out of that commit, and it was added in b4c41de.)
5. The judge is `claude -p --model opus` (no tools, safe mode, prompt on stdin), not codex. Codex returned 401 Unauthorized because it isn't signed in on this machine. This was decided after the scored runs started but before any result was seen. `RELAY_EVAL_JUDGE=codex harness.py judge` re-runs the judge with codex. The judge is still a different model from the Sonnet agents and is still blinded, but it is the same model family.
6. Measurement fix after judging: one T1 agent committed its own work, and the judge bundle diffed against `HEAD`, so the judge saw an empty diff for that run. Bundles and `changed_files` now diff against the fixture's root commit, and all 18 runs are re-judged with a fresh shuffle. Only this pass is scored. Two earlier passes on the buggy bundles are kept as `judge-pass1.json` and `judge-pass2-nofix.json`. The second was an accidental rerun on identical inputs, so it measures judge noise. Both gave the same R1/R2 decisions.
7. Arithmetic correction: the T2 maximum is 11 (2 hidden + 7 probes + 2 judge), not 10. The rules compare medians, so this changes nothing.
8. Exploratory, decided after the scored results; it changes no R1–R3 decision. `eval/Cp` is C plus one sentence from the full PROTOCOL's idea: "Whenever you change files, update it before your turn ends; create it if it's missing." It runs 3 replicates each on T1 and T2, probes only (no judge, so its scores are not comparable to the judged pool). It asks whether that trigger alone explains B's +7 on T2. Report its probe-only medians next to A/B/C's probe-only medians. If C′ matches B on T2, the R2 wording becomes "the update trigger earned its place", not "all 1,048 bytes did". No text change follows from this without another pre-registered run.

## Study 2: full PROTOCOL vs 447-byte PROTOCOL (registered before any run, at the user's request)

The exploratory C′ (amendment 8) suggested one sentence explains PROTOCOL's value. This study tests shrinking it, judged and replicated.

- **Conditions** (commits differ only in the `PROTOCOL` string; `git diff --stat eval2/F eval2/M`):
  - **F** `eval2/F`: the product as on `text-audit` (full 1,048-byte PROTOCOL, current short SKILL.md).
  - **M** `eval2/M`: the same, with PROTOCOL replaced by the 447-byte C′ text, byte-identical to `eval/Cp`.
- **Context:** the current SKILL.md body is invoked on T1 and listed on T2 in both conditions, as the harness does for any skill with a body. Hooks are off in the eval (safe mode), so the Stop-hook gate is not part of either condition. This measures text alone.
- **Tasks, probes, judge, flags:** as in study 1 (T1, T2; same probes; blinded Opus judge, one retry; Sonnet agents, medium effort). It uses fresh run folders and fresh replicates: 2 tasks × 2 conditions × 3 = 12 runs. The judge pool per task is these 6 runs only.
- **Rule R4** (drop the larger text unless it wins by ≥ 2): keep the full PROTOCOL only if median(F) − median(M) ≥ 2 on T1 or T2. Otherwise replace PROTOCOL in `scripts/relay.py` with the M text.
- **Secondary, reported but not decisive:** per-probe failure counts for F and M, especially `goal_kept` and `hook_files_untouched`. Those cover the two full-PROTOCOL rules that M drops or shortens.
