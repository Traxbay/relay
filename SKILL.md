---
name: relay
description: Resume a coding project that another AI agent or model (Claude Code, Codex, OpenCode) was working on, for example after it hit a usage or context limit. Also saves a full handoff before a planned switch. Use when the user invokes relay, says another agent or model stopped or hit its limit, or wants to switch tools or models.
license: MIT
---

# Relay

The relay installer has already set every tool up to keep a handoff automatically:
- Global instructions tell every agent to keep `.relay/HANDOFF.md` up to date.
- A hook writes `.relay/recent.md` after every turn: the last few messages and the changed files, even if the agent was cut off.
- `.relay/log.md` records which tool worked when.

`.relay/` is ignored by git locally, so it never appears in commits.

## Choose the mode from what the user wrote after the skill name

| User wrote | Mode |
|---|---|
| A folder path, or nothing (use the current folder) | **Resume** |
| `save`, or says they're about to switch | **Save** |
| `auto` | **Auto** |

## Resume

1. Work inside the project folder, using its absolute path.
2. Read `.relay/HANDOFF.md` (it may be missing), `.relay/recent.md` and the last 10 lines of `.relay/log.md`.
3. Run `git log --oneline -15`, `git status` and `git diff --stat`. The newest entry in recent.md shows where the last agent stopped. Any change in git that HANDOFF.md doesn't mention is unrecorded work: inspect it and add it to HANDOFF.md. If HANDOFF.md is missing, rebuild it from recent.md, git and the code.
4. Run the checks under "How to verify", if there are any.
5. Tell the user, in five lines or fewer: where things stand, what you'll do next, and anything that conflicts. Then continue from "Next step", unless they asked only for a status check.

## Save (a planned switch)

1. Update HANDOFF.md as if you will disappear right now. Put any half-formed plans or suspicions under Gotchas.
2. Tell the user they can switch now. In the next tool:
   - Claude Code: `/relay <path>`
   - Codex: `$relay <path>`
   - OpenCode: `use the relay skill on <path>`

## Auto (unattended, rotates between tools on limits)

In the project folder, run `python3 <this skill's folder>/scripts/relay.py run "<task>" --agents claude:opus,codex,opencode`. The order sets preference, and the text after `:` sets the model. Before starting it, tell the user that each agent will run without supervision.
