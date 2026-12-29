# iTerm2 Agent Mods

![Agent Fleet Toolbelt — Status and Repo views](docs/toolbelt-preview.png)

Visual icons, live status metadata, custom Status Bar widgets, clickable HTML dashboard popovers, dynamic tab titles, and iTerm2 3.7 **OSC 21337** Session Status integration for terminal coding agents.

Zero external dependencies — pure Python 3 stdlib + iTerm2's built-in Python API.

## Supported Agents

| Icon | Agent | Unicode | Nerd | ASCII | Brand Color |
| --- | --- | :---: | :---: | :---: | --- |
| Starburst | **Claude Code** | `✦` | `` | `[C]` | `#D97757` |
| Hex ring | **Codex** | `⬡` | `` | `[X]` | `#10A37F` |
| Ascending delta | **Antigravity (`agy`)** | `▲` | `` | `[A]` | `#60A5FA` |
| 4-point star | **Gemini CLI** | `◆` | `` | `[G]` | `#8B5CF6` |
| Pointer chevron | **Cursor Agent** | `▸` | `` | `[U]` | `#38BDF8` |
| Diamond-Q | **Qwen Code** | `◈` | `` | `[Q]` | `#7C3AED` |
| Prompt chevron | **OpenCode** | `⟩` | `` | `[O]` | `#22D3EE` |
| Bolt | **Aider** | `⚡` | `` | `[I]` | `#84CC16` |
| Terminal dot | **Custom / Generic** | `●` | `` | `[*]` | `#94A3B8` |

## Status Vocabulary (aligned with iTerm2 3.7)

| Dot | Icon | State | Meaning | Tab Color |
| :---: | :---: | --- | --- | --- |
| Red | `✖` | **Error** | Tool or turn failed; needs attention | Crimson |
| Blue | `◉` | **Waiting** | Blocked on approval or user input | Bright Blue |
| Amber | `◐` | **Working** | Actively executing / thinking | Amber |
| Purple | `◎` | **Background** | Main turn done; subagents still running | Purple |
| Emerald | `✓` | **Done** | Finished turn | Emerald |
| Muted green | `○` | **Idle** | Waiting at prompt | Slate |

## What's Included

- **AutoLaunch Plugin** (`iterm2/AutoLaunch/agent_mods.py`):
  - **Agent Fleet Toolbelt** (`View > Toolbelt > Agent Fleet`) — live, persistent HTML/SVG sidebar with brand icons, status accent bars, filter pills (`All` / `Attention` / `Working` / `Done`), a **Next ◉** button, hover dismiss, and **click-any-card to jump straight to that window, tab, and split pane**.
  - **Agent Fleet** Status Bar component with custom Retina icon, compact multi-tab counts (`icons` / `agents` / `full` styles), and clickable dark HTML **Fleet Dashboard** popover (cards jump to tabs too!).
  - **Active Agent** Status Bar component showing the current tab's agent, status, tool/detail, and elapsed timer + clickable **Session Card** popover with activity timeline.
  - **Agent Status Title** dynamic Title Provider (`✦ ◉ backend · Run pytest?`).
  - Automatic **OSC 21337 injection** (`session.async_inject`) so native iTerm2 3.7 tabs show colored dots, colored status subtitles, and Session Status toolbelt entries **even for process-detected agents without hooks**.
  - Automatic **Tab Colorizer** (color by status or agent brand) + optional corner badge.
  - Syncs `user.agent_*` session variables for **Rich Tab Content**.
  - Single-`ps` **process-tree fallback detector** so agents without hooks still get icons automatically.
- **Click-to-Jump Loopback Server** (`agent_mods/server.py`) — zero-dependency `asyncio` server bound strictly to `127.0.0.1:0`, protected with a per-launch CSPRNG token and `Host` header validation.
- **Native OSC 21337 + 7501 + 1337 Emitter** (`agent_mods/osc.py`) with automatic **tmux DCS passthrough** and control-char injection protection.
- **Lifecycle Hooks** (`hooks/claude_hook.py`, `hooks/codex_hook.py`, `hooks/gemini_hook.py`) — never write to stdout, always exit 0, redact obvious secrets.
- **Universal CLI** (`bin/agent-status`) — set, clear, list, get, emit-osc, or `run <agent> -- <cmd>` wrapper.
- **Retina Icon Generator** (`assets/generate_icons.py`) — 4× supersampled pure-Python PNG rasterizer producing `16×17` (1×) and `32×34` (2×) icons plus inline SVGs.
- **Preview Tool** (`bin/agent-mods-preview`) — ANSI terminal preview + standalone HTML visual gallery.

## Quick Start

```bash
# 1. Preview the visual style in terminal or HTML
./bin/agent-mods-preview --html preview.html

# 2. Dry-run installer first
./install.sh --dry-run

# 3. Install AutoLaunch plugin + CLI + default config
./install.sh

# (Optional) Also merge Claude Code & Gemini CLI hooks (creates timestamped .bak backups)
./install.sh --with-hooks
```

Then in **iTerm2 3.7+**:
1. **Settings > General > Magic > Enable Python API**
2. **Scripts > AutoLaunch > agent_mods.py** (or restart iTerm2)
3. **Settings > Profiles > Session > Configure Status Bar** → add **Agent Fleet** and/or **Active Agent**
4. **Settings > Profiles > General > Title** → select **Agent Status Title**
5. *(Optional)* See [configs/rich-tab-content.md](configs/rich-tab-content.md) for Rich Tab Content & Badge formulas.

## CLI Examples

```bash
# Manually report status (updates state store + emits OSC 21337)
agent-status set claude waiting --detail "Approve DB migration?" --tool Bash
agent-status set codex working --tool Edit --detail "StatusBanner.tsx" --model gpt-5-codex
agent-status set antigravity done --detail "All tests green"

# Wrap any agent CLI without hooks
agent-status run aider -- --model sonnet

# Inspect active fleet or clear current tab
agent-status list
agent-status clear
```

## Configuration

Edit `~/.config/iterm2-agent-mods/config.json` (hot-reloaded automatically by the plugin):

- `glyph_mode`: `"unicode"` (default, zero font deps), `"nerd"`, or `"ascii"`
- `tab_color_mode`: `"status"` (default), `"agent"`, or `"off"`
- `fleet_bar_style`: `"icons"` (default), `"agents"`, or `"full"`
- `enable_badge`: `false` (set `true` for corner badge text)
- `emit_osc_7501`: `false` (set `true` to also emit Program Status Protocol)
- `inject_osc_21337`: `true` (push colored tab dots & subtitles directly into sessions even without hooks)
- `enable_toolbelt`: `true` (register the interactive click-to-jump **Agent Fleet** Toolbelt sidebar)
- `enable_process_detection`: `true` (auto-detect agents without hooks)
- `done_expire_seconds`: `0` (auto-fade `done` → `idle` after N seconds)

## Optional Zsh Helpers

```zsh
source "/path/to/iterm2-agent-mods/shell/agent-mods.zsh"
```

Provides `agent-ls`, `agent-me`, `agent-clear`, `agent-wrap`, and `agent-mark`.
Set `AGENT_MODS_WRAP_CLI=1` before sourcing to automatically wrap agent CLIs.

## Uninstall

```bash
./install.sh --uninstall
```

## Disclaimer

Agent icon silhouettes and brand colors are included solely to identify locally running CLI tools; this project is not affiliated with Anthropic, OpenAI, Google, Cursor, Alibaba/Qwen, or iTerm2.

## License

MIT — see [LICENSE](LICENSE).
