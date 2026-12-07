# Agent-facing text audit and ablation: report

Branch `text-audit`. Pre-registration is in [PREREG.md](PREREG.md), including 7 amendments, each with its reason. Run artifacts (transcripts, judge bundles, scores) are in the session scratchpad, `scratchpad/scored/`. They are not committed.

## 1. Inventory

The repo has no AGENTS.md, CLAUDE.md, cursor rules or architecture docs. Its agent-facing text is the product's own text, which lands in users' agent sessions.

| Text | Bytes before | Loaded | Claims → class → action |
|---|---|---|---|
| `SKILL.md` | 2,396 | body on `/relay`, description always | Install/hook/log/gitignore bullets: **restates code**, deleted. Read files + run git + diff vs HANDOFF: **mechanical**, became code (then the Stop-hook gate). Mode table, Save, Auto, "tell the user before unattended runs": **judgment**, kept and compressed. Resume steps: **judgment**, ablated (R1), deleted. |
| `PROTOCOL` (relay.py) | 1,048 | always, in every session (global CLAUDE.md / AGENTS.md) | HANDOFF layout: **mechanical**, became `SECTIONS` + `handoff_problems()`; a selftest asserts PROTOCOL names every section, and the Stop hook enforces it. Read first / reconcile with git, keep Goal, don't edit hook files: **judgment**, ablated (R2), kept. |
| `README.md` | 6,433 | human docs (no agent opened it in 18 runs) | Turn count, round limit, cooldown, subcommands, agent names: **mechanical**, became the `docs_match_code` lint. Install paths, backups, notify chaining: already covered by regression tests. Usage prose: human docs, kept. |
| `OPENCODE_CMD`, hook `additionalContext`, `PROMPT`, `TEMPLATE` | 231 / 183 / 87 / 89 | glue prompts | Too small to ablate. `additionalContext` no longer points at the deleted Resume steps. |

## 2. Enforcement added (instead of prose)

- **`handoff_problems()` + `SECTIONS`:** HANDOFF.md's layout as code. The selftest fails if PROTOCOL stops naming a section.
- **Claude Code Stop-hook gate (`handoff_gaps`):** if `.relay/HANDOFF.md` exists and has a layout problem or doesn't mention an uncommitted changed file, the hook returns `decision: block` once. It never blocks again while `stop_hook_active` is set. Regression test: `claude_stop_hook_enforces_handoff`.
- **`docs_match_code`:** README and SKILL numbers, subcommands, agent names and the `name: relay` frontmatter must match the code. It already caught one drift in this branch (`<relay> status` after the command was removed).
- **CI:** `.github/workflows/test.yml` runs selftest and the regression suite on ubuntu and macos.
- **Skill installs:** `eval/` and `.github/` are no longer copied into users' skill folders.

## 3. Ablation scorecard (final, blinded judge pass)

Sonnet agents, 3 fresh replicates per cell. Probes are automated plus hidden tests; the judge is Opus, blinded. Max score: T1 12, T2 11.

| Task | A full | B PROTOCOL only | C minimal | Median A−B | Median B−C |
|---|---|---|---|---|---|
| T1 resume | 11, 12, 12 → **12** | 11.5, 11.5, 11 → **11.5** | 11.5, 11, 11 → **11** | +0.5 | +0.5 |
| T2 plain task | 7, 11, 11 → **11** | 11, 11, 10.5 → **11** | 4, 4, 4 → **4** | 0 | **+7** |

Cost per T1 run: A $0.07–0.12 with 8–11 tool calls; B and C $0.05–0.06 with 4 tool calls each.

**Decisions (pre-registered rules):**
- **R1, SKILL.md Resume section: DROP** (+0.5 < 2). It was deleted. The mode table now points Resume at the always-on rules.
- **R2, full PROTOCOL: KEEP** (+7 on T2). With the minimal text, 0 of 3 agents wrote a handoff on a task that didn't mention relay. With the full text, 6 of 6 did.
- **R3, recurring failures:** HANDOFF probes failed in ≥ 3 of 9 T2 runs. In the 6 runs with the full PROTOCOL, one handoff used `Goal:` lines instead of `## Goal` headings. The judge's most common T1 complaint about B and C was "status says the CLI is not started though `cli.py` exists": an unrecorded change. Both now go through the Stop-hook gate, not new prose.

**Robustness.** Three judge passes gave the same decisions:
- Pass 1 and pass 2 used buggy bundles. Pass 2 re-ran the same inputs, so it measures judge noise: per-run judge scores moved by up to 0.5 points.
- The final pass used fixed bundles.
- On T1 the probes alone hit the 10/10 ceiling in every run. Every difference between conditions came from the judge, so it is within noise.

## 4. Where text helped, hurt, or did nothing

- **Helped:** the full PROTOCOL's always-on rules (T2: +7). Its extra length over the minimal version earns its keep. The likely reason is the explicit "Whenever you change files, update HANDOFF.md before your turn ends", which the minimal text doesn't have.
- **Mildly helped, below threshold:** the skill plus `relay.py status`. A's handoffs got the judge's full mark in 2 of 3 runs, and no B or C handoff did. The gain came from the unrecorded-file list, and that list now lives in the Stop hook, so every condition gets it without context cost.
- **Hurt:**
  - Over-reach. In 3 of 9 T1 runs (A1, C2, C3) the agent finished the whole goal instead of the next step and rewrote the user's half-done `cli.py`. The judge marked all three down. Text didn't cause or prevent it: it happened under both A and C.
  - Cost. The skill made A runs about 2× more expensive in tool calls.
- **Never opened:**
  - In 18 runs no agent opened `README.md` or any `SKILL.md` file.
  - `.relay/log.md` was never read directly. A saw it only through `relay.py status`.
  - `recent.md` was read in 3 of 3 B runs and 0 of 3 C runs.

## 5. Leak audit

Every run's init event showed no skills, no MCP servers and only built-in plugins, with the same model: `claude-sonnet-5-5`. No tool call touched a path outside the run's own project, or the skill folder for condition A. The judge bundles contained no run IDs, folder paths or branch names (checked by grep).

## 6. Caveats

- n = 3 per cell, one model, two small fixtures.
- The judge is Opus, a different model but the same family. Codex wasn't signed in on this machine; run `RELAY_EVAL_JUDGE=codex py eval/harness.py judge <out>` once it is.
- The new Stop-hook gate and the one-line Resume pointer in SKILL.md came after the eval and weren't themselves ablated. The pointer stands in for B's "no skill", which scored the same as A.
- Pre-existing problems this branch didn't cause:
  - `tests/regression.py` can't run natively on Windows: it stubs CLIs as `/bin/sh` scripts.
  - `fresh_install_writes_everything` fails when the repo path is non-ASCII, because the JSON-escaped path doesn't match the raw string.

## Sizes after

- `SKILL.md`: 2,396 → 1,198 bytes.
- `PROTOCOL`: 1,048 bytes, unchanged; it earned its size.
- README: +1 sentence, documenting the new gate.
