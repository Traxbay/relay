# relay

Keep one coding project going across **Claude Code**, **Codex** and **OpenCode**, on any model. When one hits its usage or context limit, open another and type `/relay`. It picks up from where the last one stopped, with nothing to set up beforehand.

## Install (once)

The tools must already be installed and signed in. Python 3 and git are required.

```bash
git clone https://github.com/<you>/relay ~/.relay-tool
python3 ~/.relay-tool/scripts/relay.py install
```

Then restart your tools. To remove it all: `python3 ~/.relay-tool/scripts/relay.py uninstall`.

## What runs in the background

| | Claude Code | Codex | OpenCode |
|---|---|---|---|
| Rules telling the agent to keep `.relay/HANDOFF.md` up to date | `~/.claude/CLAUDE.md` | `~/.codex/AGENTS.md` | `~/.config/opencode/AGENTS.md` |
| Snapshot after every turn, so a sudden cutoff still leaves a trail | `Stop` hook | `notify` | `plugins/relay.js` |
| The `relay` skill | `~/.claude/skills` | `~/.agents/skills`, `~/.codex/skills` | `~/.claude/skills`, `~/.agents/skills` |

Each project gets a `.relay/` folder containing three files:
- `HANDOFF.md`: goal, next step, decisions and dead ends, written by the agent
- `recent.md`: the last 5 turns, written by the hook
- `log.md`: which tool worked when

The folder is ignored through `.git/info/exclude`, so it never shows up in your commits or `.gitignore`. Before changing `settings.json` or `config.toml`, the installer backs them up as `*.relay-bak`. It only touches the parts it added, so running it again, or uninstalling, leaves your own settings alone.

## Switching tools

Open any tool, pick a model with its own model switcher, and type:
- Claude Code: `/relay ~/projects/my-app`
- Codex: `$relay ~/projects/my-app`
- OpenCode: `use the relay skill on ~/projects/my-app`

Planning a switch while the old tool still works? Type `/relay save` there first for a more complete handoff. You don't need to.

## Unattended mode

```bash
cd ~/projects/my-app
python3 ~/.relay-tool/scripts/relay.py run "Add OAuth login" --agents claude:opus,codex:gpt-5.2-codex,opencode
```

This rotates between the tools whenever one hits a limit and goes back to your first choice once its cooldown ends. It runs agents without supervision. The default flags allow file edits only.

## Limits

- **The agent might skip the handoff.** Updating HANDOFF.md depends on the agent following its instructions. If it doesn't, the hook's `recent.md` plus git still show where it stopped.
- **Codex `notify` conflicts.** If you already use Codex's `notify` setting, the installer leaves it alone and tells you how to add relay to it.
- **OpenCode snapshots record changed files only**, not the agent's last message.
- **macOS and Linux only.**

MIT license.
