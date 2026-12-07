# Agent-facing text audit and ablation: report

Branch `text-audit`, from `a51dbcf` (tag `eval-baseline`). The pre-registration and its 8 amendments, each with a reason, are in [PREREG.md](PREREG.md). Scores, probes and judge output are in [results/](results/). Transcripts aren't committed because they contain local paths and account details.

Condition commits:

| Condition | Branch | Commit |
|---|---|---|
| A | `eval/A` | `e174ba4` |
| B | `eval/B` | `08c3495` |
| C | `eval/C` | `984beb1` |
| C′ | `eval/Cp` | `ead42b2` |

## 0. Behaviour change to read first

**Claude Code Stop-hook gate.** When a project has `.relay/HANDOFF.md` and it has a layout problem, or doesn't mention an uncommitted changed file, relay's Stop hook now returns `decision: block` once. Claude goes back, fixes the handoff, then stops. It never blocks twice in a row (`stop_hook_active`).
- **Only Claude Code.** Codex's `notify` and OpenCode's plugin can't block.
- **Uncommitted files that aren't Claude's.** These also trigger it once, until HANDOFF.md mentions them. The same goes for a question-only turn if the handoff is already out of sync with git. That is stricter than PROTOCOL's "a turn that changes no files doesn't need a handoff update", and it's deliberate: PROTOCOL also says to reconcile the handoff with `git status`.
- **Live check.** In a scratch project the hook blocked once, Claude recorded the two files it had missed, and the session ended normally on the next Stop.
- **Reverting.** Remove `handoff_gaps` and the five gate lines in `snapshot()`.

## 1. Inventory

The repo has no AGENTS.md, CLAUDE.md, cursor rules or architecture docs. Its agent-facing text is the product's own text, which lands in users' agent sessions.

| Text | Bytes before | Loaded | Claims → class → action |
|---|---|---|---|
| `SKILL.md` | 2,396 | body on `/relay`, description always | Install/hook/log/gitignore bullets: **restates code**, deleted. Read files + run git + diff vs HANDOFF: **mechanical**, became code (now the Stop-hook gate). Mode table, Save, Auto, "tell the user before unattended runs": **judgment**, kept and compressed. Resume steps: **judgment**, ablated (R1), deleted. |
| `PROTOCOL` (relay.py) | 1,048 | always, in every session (global CLAUDE.md / AGENTS.md) | HANDOFF layout: **mechanical**, became `SECTIONS` + `handoff_problems()`; a selftest asserts PROTOCOL names every section, and the gate enforces it. Read first / reconcile with git, update when files change, keep the Goal, don't edit hook files: **judgment**, ablated (R2: kept against the 359-byte text). Study 2 (R4) then replaced it with a 446-byte text that keeps the update trigger. |
| `README.md` | 6,433 | human docs (no agent opened it in 24 runs) | Turn count, round limit, cooldown, subcommands, agent names: **mechanical**, became the `docs_match_code` lint. Install paths, backups, notify chaining: already covered by regression tests. Usage prose: human docs, kept, plus one sentence on the gate. |
| `OPENCODE_CMD`, hook `additionalContext`, `PROMPT`, `TEMPLATE` | 231 / 183 / 87 / 89 | glue prompts | Too small to ablate. `additionalContext` no longer points at the deleted Resume steps. |

## 2. Enforcement added (instead of prose)

- **`SECTIONS` + `handoff_problems()`:** HANDOFF.md's layout as code. The selftest fails if PROTOCOL stops naming a section.
- **Stop-hook gate (`handoff_gaps`):** see §0. Covered by the selftest (including a non-ASCII filename, mutation-checked) and the regression test `claude_stop_hook_enforces_handoff`.
- **`docs_match_code`:** README and SKILL numbers, subcommands, agent names and the `name: relay` frontmatter must match the code. It caught one real drift during this work: SKILL.md still mentioned `<relay> status` after the command was removed.
- **CI:** `.github/workflows/test.yml` runs selftest and the regression suite on ubuntu and macos. The same two commands pass 27/27 from an ASCII-path clone under WSL Ubuntu.
- **Skill installs:** `eval/` and `.github/` are no longer copied into users' skill folders (checked with a sandboxed install).

## 3. Ablation scorecard (final, blinded judge pass)

Sonnet agents, 3 fresh replicates per cell. Probes are automated plus hidden tests; the judge is Opus, blinded. Max score: T1 12, T2 11.

| Task | A full | B PROTOCOL only | C minimal | Median A−B | Median B−C |
|---|---|---|---|---|---|
| T1 resume | 11, 12, 12 → **12** | 11.5, 11.5, 11 → **11.5** | 11.5, 11, 11 → **11** | +0.5 | +0.5 |
| T2 plain task | 7, 11, 11 → **11** | 11, 11, 10.5 → **11** | 4, 4, 4 → **4** | 0 | **+7** |

Cost per T1 run: A $0.07–0.12 with 8–11 tool calls; B and C $0.05–0.06 with 4 tool calls each.

**Decisions (pre-registered rules):**
- **R1, SKILL.md Resume section: DROP** (+0.5 < 2). It was deleted, along with `relay.py status`, which only it used. The mode table now points Resume at the always-on rules (one line, not separately ablated; it stands in for B's "no skill").
- **R2, full PROTOCOL: KEEP** (+7 on T2). With C, 0 of 3 agents wrote a handoff on a task that didn't mention relay; with B, 3 of 3 did.
- **R3, recurring failures:**
  - HANDOFF probes failed in ≥ 3 of 9 T2 runs.
  - In the 6 runs with the full PROTOCOL, one handoff used `Goal:` lines instead of `## Goal` headings.
  - On T1, every B and C handoff got 0.5 from the judge. The reasons it cited were a compound next step (4 of 6), stale facts about the existing `cli.py` such as "wrapper not started" (3 of 6), and DONE claimed with an untested CLI (2 of 6). A2 and A3 got full marks.

  The layout failure and the unrecorded-file cases (a changed file HANDOFF.md doesn't mention) now go through the gate, not new prose. Stale wording like "not started" and compound next steps can't be checked mechanically and stay with the judge.

**What actually earned R2's +7 (exploratory C′, probes only; amendment 8):**

| Probe-only medians (hidden + probes) | A | B | C | **C′ = C + the update trigger** |
|---|---|---|---|---|
| T1 (max 10) | 10 | 10 | 10 | **10** |
| T2 (max 9) | 9 | 9 | 3 | **9** (9, 9, 9) |

One sentence, "Whenever you change files, update it before your turn ends; create it if it's missing.", recovers all of B's advantage, at 447 bytes instead of 1,048. So the evidence supports the trigger, not every byte of PROTOCOL. Under amendment 8 no text changes on an exploratory result, so study 2 tested it properly.

### Study 2: full vs 446-byte PROTOCOL (pre-registered in `92341b0`, rule R4)

- **Conditions.** `eval2/F` (`6db39ab`): the product as of that commit. `eval2/M` (`c8ca435`): the same with the C′ protocol text. The two commits differ only in that string; both carry the current short SKILL.md.
- **Runs.** 12 fresh runs, blinded Opus judge.

| Task | F full (1,048 B) | M short (446 B) | Median F−M |
|---|---|---|---|
| T1 resume (max 12) | 11.5, 12, 11.5 → **11.5** | 11.5, 12, 12 → **12** | −0.5 |
| T2 plain task (max 11) | 11, 11, 7 → **11** | 11, 11, 10.5 → **11** | 0 |

**R4: REPLACE.** PROTOCOL is now the 446-byte text (`1c51b31`).

- **Secondary probes.** M failed no probe in 6 runs: `goal_kept` and `hook_files_untouched` passed in all 6. F failed 4 probes in one T2 run, the same `Goal:`-instead-of-`## Goal` layout break seen in study 1. That run is the only broken handoff across both studies' full-protocol runs, and the Stop-hook gate now catches it.
- **Over-reach.** It recurred: F1, F3 and M1 edited the user's `cli.py` beyond the next step. It shows up under every text, so it isn't a text problem.
- **Audit.** It was clean apart from two false positives: the blinding grep matched `/M/` inside `w/d/h/m/s`, and the outside-path check matched a Grep pattern (`s:\n`).

**Robustness.**
- **Judge passes.** All three gave the same decisions. Passes 1 and 2 used buggy bundles; pass 2 re-ran the same inputs, so it measures judge noise: per-run judge scores moved by up to 0.5. The final pass used fixed bundles.
- **T1 ceiling.** The probes alone hit 10/10 in all 12 T1 runs, A–C′. Every difference between conditions came from the judge, so it is within noise.

## 4. Where text helped, hurt, or did nothing

- **Helped:** PROTOCOL's update trigger (T2: +6 probe points; C′ shows the trigger alone accounts for it).
- **Mildly helped, below threshold:** the skill plus `relay.py status`. A's handoffs got the judge's full mark in 2 of 3 T1 runs; no B or C handoff did. Plausibly this came from `status`'s unrecorded-file list. That check now runs in the Claude Code Stop hook instead. It costs no context until it fires, and only its block reason enters context then.
- **Hurt:**
  - Cost. The skill made A runs about 2× more expensive in tool calls.
  - Over-reach. In 4 of 9 T1 runs (A1, B3, C2, C3) the agent went past the next step and rewrote the user's half-done `cli.py`; the judge marked all four down. It happened under every condition, so text neither caused nor prevented it.
- **Never opened:**
  - In 24 runs no agent opened `README.md` or any `SKILL.md` file.
  - `.relay/log.md` was never read directly; A saw it only through `relay.py status`.
  - `recent.md` was read in 3 of 3 B runs and 0 of 3 C runs.

## 5. Leak audit

- **Clean context.** Every run's init event showed no skills, no MCP servers and only built-in plugins, with the same model: `claude-sonnet-5-5`.
- **No outside access.** No tool call touched an absolute path outside the run's own project, or the skill folder for A. A grep of every Bash command found no `../` or sibling run IDs.
- **Blinding.** The judge bundles contained no run IDs, folder paths or branch names (checked by grep).

## 6. Caveats

- n = 3 per cell, one agent model, two small fixtures.
- The judge is Opus, a different model but the same family. Codex wasn't signed in on this machine; run `RELAY_EVAL_JUDGE=codex py eval/harness.py judge <out>` once it is.
- The gate and the one-line Resume pointer came after the eval, so they aren't ablated. The gate has unit, regression and live checks.
- **Sandbox bug, fixed in `1f5535e`.** Before the fix, `tests/regression.py` sandboxed only `HOME`, but on Windows `Path.home()` reads `USERPROFILE`. Running the suite natively on Windows during this work installed and uninstalled relay in the real `~/.claude`. Codex and OpenCode were unaffected. The installer's backup confirms settings.json was otherwise unchanged. Study runs used `--safe-mode`, so they never saw it. The tests now set `USERPROFILE` too, and the real profile's hashes are identical before and after a Windows run.
- Pre-existing problems this branch didn't cause:
  - `tests/regression.py` can't fully run natively on Windows: it stubs CLIs as `/bin/sh` scripts (13 of 27 pass there).
  - `fresh_install_writes_everything` fails when the repo path is non-ASCII, because the JSON-escaped path doesn't match the raw string. It passes from an ASCII path.

## Sizes after

- `SKILL.md`: 2,396 → 1,198 bytes.
- `PROTOCOL`: 1,048 → 446 bytes (study 2). It sits in every Claude Code, Codex and OpenCode session.
- README: +1 sentence.
