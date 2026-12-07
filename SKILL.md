---
name: relay
description: Resume a coding project that another AI agent or model (Claude Code, Codex, OpenCode) was working on, for example after it hit a usage or context limit. Also saves a full handoff before a planned switch. Use when the user invokes relay, says another agent or model stopped or hit its limit, or wants to switch tools or models.
license: MIT
---

# Relay

| User wrote after the skill name | Mode |
|---|---|
| A folder path, or nothing (use the current folder) | **Resume**: in that folder, follow the Relay rules in your instructions, then continue from "Next step" |
| `save`, or says they're about to switch | **Save** |
| `auto` | **Auto** |

## Save (a planned switch)

1. Update HANDOFF.md as if you will disappear right now. Put half-formed plans and suspicions under Gotchas.
2. Tell the user they can switch now: `/relay <path>` in Claude Code or OpenCode, `$relay <path>` in Codex.

## Auto

Tell the user each agent will run without supervision, then in the project folder run `python3 <this skill's folder>/scripts/relay.py run "<task>" --agents claude:opus,codex,opencode` (`py` instead of `python3` on Windows; order = preference, text after `:` = model).
