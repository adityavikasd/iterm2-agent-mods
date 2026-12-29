# iTerm2 3.7 Rich Tab Content & Badge Variables

`iterm2-agent-mods` automatically keeps these session user variables up to date
(via the Python API daemon **and** via OSC 1337 `SetUserVar` over SSH):

| Variable | Example | Description |
| --- | --- | --- |
| `\(user.agent_icon)` | `✦` | Agent glyph (unicode, nerd, or ascii mode) |
| `\(user.agent_short)` | `Claude` | Short display name |
| `\(user.agent_name)` | `Claude Code` | Full display name |
| `\(user.agent_color)` | `#D97757` | Brand hex color |
| `\(user.agent_state)` | `waiting` | Canonical state (`error`, `waiting`, `working`, `background`, `done`, `idle`) |
| `\(user.agent_state_icon)` | `◉` | Status indicator glyph |
| `\(user.agent_state_label)` | `Waiting` | Human-readable status label |
| `\(user.agent_detail)` | `Approve pytest run` | Current tool, command, or summary |
| `\(user.agent_model)` | `claude-opus-4` | Model name when reported |
| `\(user.agent_branch)` | `feat/webhook-retries` | Active git branch |
| `\(user.agent_elapsed)` | `1m12s` | Time spent in current state |
| `\(user.agent_subagents)` | `2` | Active subagent count (blank when 0) |

## Recommended Rich Tab Content Setup

1. Open **Settings > Profiles > Window**.
2. Enable **Show rich tab content** and click **Rich Tab Content…**.
3. Configure your rows using interpolated expressions:
   - **Title**: Select `Agent Status Title` under **Settings > Profiles > General > Title**.
   - **Subtitle / Detail**: `\(user.agent_icon) \(user.agent_short) \(user.agent_state_icon) \(user.agent_state_label) · \(user.agent_detail)`
   - **Metadata**: `\(user.agent_branch)  \(user.agent_model)  \(user.agent_elapsed)`

## Optional Corner Badge Format

Enable `Settings > Profiles > General > Badge` (or set `"enable_badge": true` in
`~/.config/iterm2-agent-mods/config.json`) with:

```text
\(user.agent_icon) \(user.agent_short) \(user.agent_state_icon) \(user.agent_state_label)
```

## Session Status Toolbelt

Open **View > Toolbelt > Session Status** in iTerm2 3.7 to see every session updated by
OSC 21337 grouped by urgency (`Error`, `Waiting`, `Working`, `Background`, `Done`, `Idle`).
