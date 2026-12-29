#!/usr/bin/env bash
set -euo pipefail

# Safe installer for iterm2-agent-mods.
#
# Usage:
#   ./install.sh                    # Install AutoLaunch plugin + CLI + default config
#   ./install.sh --dry-run          # Show actions without modifying anything
#   ./install.sh --with-hooks       # Also merge hooks into ~/.claude/settings.json & ~/.gemini/settings.json (creates .bak backups)
#   ./install.sh --uninstall        # Remove installed AutoLaunch script, bundle, and CLI symlinks

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DRY_RUN=0
WITH_HOOKS=0
UNINSTALL=0

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --with-hooks) WITH_HOOKS=1 ;;
    --uninstall) UNINSTALL=1 ;;
    -h|--help)
      sed -n '3,10p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

# Detect iTerm2 Scripts directory (supports both XDG ~/.config/iterm2 and legacy ~/Library/Application Support/iTerm2)
if [[ -d "$HOME/.config/iterm2/AppSupport/Scripts" ]]; then
  ITERM_SCRIPTS_DIR="$HOME/.config/iterm2/AppSupport/Scripts"
else
  ITERM_SCRIPTS_DIR="$HOME/Library/Application Support/iTerm2/Scripts"
fi
AUTOLAUNCH_DIR="$ITERM_SCRIPTS_DIR/AutoLaunch"
BUNDLE_DIR="$AUTOLAUNCH_DIR/agent_mods_bundle"
LOCAL_BIN="$HOME/.local/bin"
CONFIG_DIR="$HOME/.config/iterm2-agent-mods"
CONFIG_FILE="$CONFIG_DIR/config.json"

run() {
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

if [[ "$UNINSTALL" -eq 1 ]]; then
  echo "Uninstalling iterm2-agent-mods..."
  run rm -rf "$AUTOLAUNCH_DIR/agent_mods.py" "$BUNDLE_DIR"
  run rm -f "$LOCAL_BIN/agent-status" "$LOCAL_BIN/agent-mods-preview"
  echo "Removed AutoLaunch plugin and CLI symlinks."
  echo "Note: $CONFIG_FILE and hook configs were left untouched."
  exit 0
fi

echo "Installing iterm2-agent-mods from: $REPO_DIR"
echo "  AutoLaunch target : $AUTOLAUNCH_DIR"
echo "  CLI target        : $LOCAL_BIN"
echo "  Config target     : $CONFIG_FILE"

run mkdir -p "$AUTOLAUNCH_DIR" "$BUNDLE_DIR" "$LOCAL_BIN" "$CONFIG_DIR"

# Copy AutoLaunch plugin + self-contained library bundle
run cp "$REPO_DIR/iterm2/AutoLaunch/agent_mods.py" "$AUTOLAUNCH_DIR/agent_mods.py"
run chmod +x "$AUTOLAUNCH_DIR/agent_mods.py"
run rm -rf "$BUNDLE_DIR/agent_mods" "$BUNDLE_DIR/assets"
run cp -R "$REPO_DIR/agent_mods" "$BUNDLE_DIR/agent_mods"
run cp -R "$REPO_DIR/assets" "$BUNDLE_DIR/assets"

# Link CLIs into ~/.local/bin
run chmod +x "$REPO_DIR/bin/agent-status" "$REPO_DIR/bin/agent-mods-preview" \
              "$REPO_DIR/hooks/claude_hook.py" "$REPO_DIR/hooks/codex_hook.py" "$REPO_DIR/hooks/gemini_hook.py"
run ln -sfn "$REPO_DIR/bin/agent-status" "$LOCAL_BIN/agent-status"
run ln -sfn "$REPO_DIR/bin/agent-mods-preview" "$LOCAL_BIN/agent-mods-preview"

# Copy default config only if user doesn't have one yet
if [[ ! -f "$CONFIG_FILE" ]]; then
  run cp "$REPO_DIR/configs/default-config.json" "$CONFIG_FILE"
fi

if [[ "$WITH_HOOKS" -eq 1 ]]; then
  echo "Merging agent hooks (with timestamped backups)..."
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] Would merge Claude Code hooks into $HOME/.claude/settings.json"
    echo "[dry-run] Would merge Gemini CLI hooks into $HOME/.gemini/settings.json"
    echo "[dry-run] Codex notify snippet printed (manual TOML merge recommended): $REPO_DIR/configs/codex-config.snippet.toml"
  else
    python3 - "$REPO_DIR" <<'PY'
import json
import shutil
import sys
import time
from pathlib import Path

repo = Path(sys.argv[1])
ts = time.strftime("%Y%m%d-%H%M%S")

def merge_hooks(settings_path: Path, snippet_path: Path) -> None:
    if not settings_path.parent.exists():
        return
    data = {}
    if settings_path.is_file():
        backup = settings_path.with_suffix(settings_path.suffix + f".bak-{ts}")
        shutil.copy2(settings_path, backup)
        print(f"  Backed up {settings_path} -> {backup}")
        try:
            data = json.loads(settings_path.read_text(encoding="utf-8"))
        except ValueError:
            print(f"  Skipped {settings_path}: invalid JSON")
            return
    raw_snippet = snippet_path.read_text(encoding="utf-8").replace("__REPO_DIR__", str(repo))
    snippet = json.loads(raw_snippet)
    hooks = data.setdefault("hooks", {})
    for event_name, entries in snippet.get("hooks", {}).items():
        existing = hooks.setdefault(event_name, [])
        existing_text = json.dumps(existing)
        for entry in entries:
            if json.dumps(entry) not in existing_text and "iterm2-agent-mods" not in existing_text:
                existing.append(entry)
    settings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"  Merged hooks into {settings_path}")

merge_hooks(Path.home() / ".claude" / "settings.json", repo / "configs" / "claude-settings.snippet.json")
merge_hooks(Path.home() / ".gemini" / "settings.json", repo / "configs" / "gemini-settings.snippet.json")
print(f"  For Codex CLI, add the notify line from: {repo / 'configs' / 'codex-config.snippet.toml'}")
PY
  fi
fi

cat <<EOF

Done! Next steps in iTerm2 3.7+:
  1. Enable Python API:   Settings > General > Magic > Enable Python API
  2. Launch the script:   Scripts > AutoLaunch > agent_mods.py (or restart iTerm2)
  3. Add Status Bar UI:   Settings > Profiles > Session > Configure Status Bar
                          Drag "Agent Fleet" and/or "Active Agent" into your bar
  4. Dynamic Tab Title:   Settings > Profiles > General > Title > "Agent Status Title"
  5. Rich Tab Content:    See $REPO_DIR/configs/rich-tab-content.md
EOF
