# Optional zsh helpers for iterm2-agent-mods.
# Source from ~/.zshrc:
#   source "/path/to/iterm2-agent-mods/shell/agent-mods.zsh"
#
# Set AGENT_MODS_WRAP_CLI=1 before sourcing if you want known agent commands
# wrapped automatically with live start/exit status reporting.

_AGENT_MODS_BIN="${AGENT_MODS_BIN:-$(command -v agent-status 2>/dev/null)}"

if [[ -n "$_AGENT_MODS_BIN" ]]; then
  alias agent-ls='"$_AGENT_MODS_BIN" list'
  alias agent-clear='"$_AGENT_MODS_BIN" clear'
  alias agent-me='"$_AGENT_MODS_BIN" get'

  # Manually wrap any agent command:
  #   agent-wrap aider --model sonnet
  agent-wrap() {
    local agent="$1"
    shift
    "$_AGENT_MODS_BIN" run "$agent" -- "$@"
  }

  # Quickly emit a status from any script or shell workflow:
  #   agent-mark claude waiting "Approve deploy?"
  agent-mark() {
    local agent="$1"
    local state="$2"
    shift 2
    local detail="$*"
    if [[ -n "$detail" ]]; then
      "$_AGENT_MODS_BIN" set "$agent" "$state" --detail "$detail"
    else
      "$_AGENT_MODS_BIN" set "$agent" "$state"
    fi
  }

  if [[ "${AGENT_MODS_WRAP_CLI:-0}" == "1" ]]; then
    for _am_cli in claude codex agy gemini cursor-agent qwen opencode aider; do
      if command -v "$_am_cli" >/dev/null 2>&1; then
        eval "
          ${_am_cli}() {
            \"$_AGENT_MODS_BIN\" run \"$_am_cli\" -- \"$_am_cli\" \"\$@\"
          }
        "
      fi
    done
    unset _am_cli
  fi
fi
