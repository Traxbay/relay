# relay

Keep one coding project going across **Claude Code**, **Codex** and **OpenCode**, on any model. When one hits its usage or context limit, open another and type `/relay`. It picks up from where the last one stopped, with nothing to set up beforehand.

## How it works

AI coding tools don't share memory, so relay keeps the project's memory in the project itself. Every tool reads it and adds to it.

```mermaid
flowchart LR
    subgraph tools["Your AI coding tools (any model)"]
        CC["Claude Code"]
        CX["Codex"]
        OC["OpenCode"]
    end

    subgraph project["Your project folder"]
        H[".relay/HANDOFF.md<br/>goal, next step,<br/>decisions, dead ends"]
        R[".relay/recent.md<br/>last 5 turns"]
        G["git history<br/>+ your code"]
    end

    CC -- "writes as it works" --> H
    CX -- "writes as it works" --> H
    OC -- "writes as it works" --> H
    tools -. "hook after every turn" .-> R
    H -- "/relay reads it all" --> NEXT["Next tool<br/>continues the work"]
    R --> NEXT
    G --> NEXT
```

Two things keep the memory up to date, so you never have to remember to save:

1. **Rules.** Each tool's global instructions tell the agent to keep `HANDOFF.md` current.
2. **A hook.** After every turn, a hook saves the last messages and the changed files to `recent.md`. It works even if the agent forgot the rules or was cut off mid-step. In Claude Code the same hook also checks an existing `HANDOFF.md`: if a section is missing or a changed file isn't mentioned, it sends Claude back once to fix it.

Here's what a switch looks like:

```mermaid
sequenceDiagram
    actor You
    participant A as Claude Code
    participant F as .relay/ folder
    participant B as Codex

    You->>A: build the login page
    loop every turn
        A->>F: update HANDOFF.md
        A-->>F: hook saves recent.md
    end
    A--xYou: usage limit reached
    You->>B: $relay ~/projects/my-app
    B->>F: read HANDOFF.md, recent.md, git
    B->>You: status in five lines, then continues
```

## Install (once)

The tools must already be installed and signed in. Python 3 and git are required.

```bash
git clone https://github.com/Traxbay/relay ~/.relay-tool
python3 ~/.relay-tool/scripts/relay.py install
```

Then restart your tools. On Windows, use `py` instead of `python3`.

- **Update:** `git pull`, then run `install` again. The skill is copied into each tool, so reinstalling refreshes those copies.
- **Remove:** `python3 ~/.relay-tool/scripts/relay.py uninstall`

## What gets installed

| | Claude Code | Codex | OpenCode |
|---|---|---|---|
| Rules telling the agent to keep `.relay/HANDOFF.md` up to date | `~/.claude/CLAUDE.md` | `~/.codex/AGENTS.md` | `~/.config/opencode/AGENTS.md` |
| Snapshot after every turn | `Stop` hook | `notify` | `plugins/relay.js` |
| The `relay` skill (copied) | `~/.claude/skills` | `~/.agents/skills`, `~/.codex/skills` | `~/.agents/skills`, plus the `/relay` command in `commands/relay.md` |

Each project gets a `.relay/` folder with three files:
- `HANDOFF.md`: written by the agent
- `recent.md`: the last 5 turns, written by the hook
- `log.md`: which tool worked when

The folder is ignored through `.git/info/exclude`, so it never shows up in your commits or `.gitignore`.

Before changing `settings.json` or `config.toml`, the installer backs them up as `*.relay-bak`. If Codex already has a `notify` command, relay chains it: your command still runs, then relay saves its snapshot, and uninstall restores your command. Running the installer again, or uninstalling, only touches what relay added.

## Switching tools

Open any tool, pick a model with its own model switcher, and type:

| Tool | Command |
|---|---|
| Claude Code | `/relay ~/projects/my-app` |
| Codex | `$relay ~/projects/my-app` |
| OpenCode | `/relay ~/projects/my-app` |

Planning a switch while the old tool still works? Type `/relay save` there first for a more complete handoff. You don't need to.

## Recent projects when Claude Code starts

Work on two machines, like a PC at home and a Mac on the road? Keep your projects in a synced folder (Dropbox, OneDrive, iCloud) and tell relay where it is, once on each machine:

```bash
python3 ~/.relay-tool/scripts/relay.py roots ~/Dropbox/Projects
```

From then on, every new Claude Code session opens with your recent relay projects, newest first. Each one shows where and when you last worked on it, and its next step:

```
Recent relay projects, newest first:
1. shop-api: 2h ago, by claude @ gaming-pc
   Next: Add the refresh-token test in tests/auth_test.py
   /Users/you/Dropbox/Projects/shop-api
```

Say "resume 1" and Claude picks it up through relay. Finished projects (`STATUS: DONE`) are left out. To see the list yourself at any time, run `relay.py projects`.

Paths differ between machines, so each machine keeps its own list of folders, saved in `~/.relay-roots`.

## Unattended mode

For long tasks you want finished while you're away. Relay itself drives the tools, one after another, with nobody typing:

```bash
cd ~/projects/my-app
python3 ~/.relay-tool/scripts/relay.py run "Add OAuth login with tests" --agents claude:opus,codex:gpt-5.2-codex,opencode
```

```mermaid
flowchart TD
    S([Start]) --> P{"Pick the first tool<br/>that isn't resting"}
    P --> RUN["Run it on HANDOFF.md's next step"]
    RUN --> SAVE["Save snapshot + git commit"]
    SAVE --> D{"STATUS: DONE?"}
    D -- yes --> E([Finished])
    D -- no --> L{"Hit a usage limit?"}
    L -- yes --> REST["Rest that tool for 1 hour"] --> P
    L -- no --> P
```

- `--agents` sets which tools to use, in order of preference, and which model each one uses (the text after `:`).
- When every tool is resting, relay waits for the first one to come back.
- It stops when the agent marks `STATUS: DONE`, or after 30 rounds.

Unattended mode runs agents without supervision. The default flags allow file edits only. Loosen them in `scripts/relay.py` only inside a container or a throwaway copy of the repo.

## Tests

```bash
python3 scripts/relay.py selftest   # core logic
python3 tests/regression.py         # install/uninstall, snapshots and the runner, in throwaway HOME folders
```

The regression suite never touches your real config: every test runs against a temporary `HOME`, `CODEX_HOME` and `XDG_CONFIG_HOME`.

## Limits

- **The agent might skip the handoff.** Updating HANDOFF.md depends on the agent following its instructions. If it doesn't, `recent.md` plus git still show where it stopped.
- **OpenCode snapshots record changed files only**, not the agent's last message.

MIT license.
