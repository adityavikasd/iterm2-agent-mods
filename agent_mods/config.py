"""User configuration loader with safe defaults for iterm2-agent-mods."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict


DEFAULT_CONFIG_PATH = Path(
    os.environ.get("ITERM2_AGENT_MODS_CONFIG")
    or (Path.home() / ".config" / "iterm2-agent-mods" / "config.json")
)

DEFAULT_STATE_DIR = Path(
    os.environ.get("ITERM2_AGENT_MODS_STATE_DIR")
    or (Path.home() / ".cache" / "iterm2-agent-mods" / "sessions")
)


@dataclass
class Config:
    # Visual glyph style: "unicode" (zero font deps), "nerd" (Nerd Font), or "ascii"
    glyph_mode: str = "unicode"
    # Animate spinner frames in status bar for working/waiting states
    animate_spinners: bool = True
    # Tab tint mode: "status" (color by state), "agent" (color by agent brand), or "off"
    tab_color_mode: str = "status"
    # Reset tab color back to profile default when no agent is active in the session
    reset_tab_color_when_inactive: bool = True
    # Write iTerm2 session badge text (uses agent + state)
    enable_badge: bool = False
    # Format for tab title provider
    title_show_project: bool = True
    title_show_detail: bool = True
    title_max_detail_len: int = 28
    # Emit OSC 7501 Program Status Protocol alongside OSC 21337
    emit_osc_7501: bool = False
    # Emit OSC 1337 SetUserVar alongside OSC 21337 (great over SSH!)
    emit_osc_1337_user_vars: bool = True
    # Inject native OSC 21337 from the daemon into sessions (colors native tab dots & subtitles even without hooks)
    inject_osc_21337: bool = True
    # Register the interactive click-to-jump Agent Fleet Toolbelt WebView sidebar
    enable_toolbelt: bool = True
    # Fleet status bar display: "icons" (compact per-state counts), "agents" (per-agent dots), or "full"
    fleet_bar_style: str = "icons"
    # Poll interval in seconds for the iTerm2 AutoLaunch daemon
    poll_interval: float = 1.0
    # Process tree fallback detection for agents without hooks
    enable_process_detection: bool = True
    # TTL (seconds) for hook records before marking stale/pruning
    stale_ttl_seconds: int = 6 * 3600
    # Auto-expire "done" highlight into "idle" after N seconds (0 = keep until cleared)
    done_expire_seconds: int = 0
    # Custom per-agent overrides: {"claude": {"unicode_glyph": "..."}}
    agent_overrides: Dict[str, Dict[str, Any]] = field(default_factory=dict)


def load_config(path: Path | str | None = None) -> Config:
    cfg = Config()
    cfg_path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not cfg_path.is_file():
        return cfg
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return cfg
    if not isinstance(raw, dict):
        return cfg
    for key in cfg.__dataclass_fields__:
        if key in raw:
            expected_type = type(getattr(cfg, key))
            val = raw[key]
            if expected_type is bool:
                setattr(cfg, key, bool(val))
            elif expected_type is int and isinstance(val, (int, float)):
                setattr(cfg, key, int(val))
            elif expected_type is float and isinstance(val, (int, float)):
                setattr(cfg, key, float(val))
            elif expected_type is str and isinstance(val, str):
                setattr(cfg, key, val)
            elif expected_type is dict and isinstance(val, dict):
                setattr(cfg, key, val)
    if cfg.glyph_mode not in ("unicode", "nerd", "ascii"):
        cfg.glyph_mode = "unicode"
    if cfg.tab_color_mode not in ("status", "agent", "off"):
        cfg.tab_color_mode = "status"
    if cfg.fleet_bar_style not in ("icons", "agents", "full"):
        cfg.fleet_bar_style = "icons"
    cfg.poll_interval = max(0.5, min(10.0, cfg.poll_interval))
    return cfg
