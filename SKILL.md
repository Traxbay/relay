---
name: relay
description: Resume a coding project that another AI agent or model (Claude Code, Codex, OpenCode) was working on, for example after it hit a usage or context limit. Also saves a full handoff before a planned switch. Use when the user invokes relay, says another agent or model stopped or hit its limit, or wants to switch tools or models.
license: MIT
---

# Relay

`relay.py` below is `<this skill's folder>/scripts/relay.py`; run it with `python3` (`py` on Windows).

| User wrote after the skill name | Mode |
|---|---|
| A folder path, or nothing (use the current folder) | **Resume** |
| `save`, or says they're about to switch | **Save** |
| `auto` | **Auto** |

## Resume

1. In the project folder, run `relay.py status`. It prints the handoff, the last turns, git state, layout problems and changed files HANDOFF.md doesn't mention.
2. Inspect each unrecorded change and record it in HANDOFF.md; fix any layout problem. If HANDOFF.md is missing, rebuild it from recent.md, git and the code.
3. Run the checks under "How to verify".
4. Tell the user, in five lines or fewer: where things stand, what you'll do next, and anything that conflicts. Then continue from "Next step", unless they asked only for a status check.

## Save (a planned switch)

1. Update HANDOFF.md as if you will disappear right now. Put half-formed plans and suspicions under Gotchas.
2. Tell the user they can switch now: `/relay <path>` in Claude Code or OpenCode, `$relay <path>` in Codex.

## Auto

Tell the user each agent will run without supervision, then in the project folder run `relay.py run "<task>" --agents claude:opus,codex,opencode` (order = preference, text after `:` = model).
