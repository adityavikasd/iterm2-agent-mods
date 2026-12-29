"""Canonical registry of coding agents and iTerm2 3.7-aligned status states."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    short: str
    color: str  # Hex brand color (primary)
    accent: str  # Hex secondary/highlight color
    bg_tint: str  # Dark badge background hex
    unicode_glyph: str
    nerd_glyph: str
    ascii_glyph: str
    executables: Tuple[str, ...]
    title_patterns: Tuple[str, ...]
    aliases: Tuple[str, ...] = ()

    def glyph(self, mode: str = "unicode") -> str:
        if mode == "nerd":
            return self.nerd_glyph
        if mode == "ascii":
            return self.ascii_glyph
        return self.unicode_glyph


@dataclass(frozen=True)
class StatusSpec:
    id: str
    label: str
    short: str
    priority: int  # Lower = higher urgency
    dot_color: str  # OSC 21337 indicator & dot color
    text_color: str  # OSC 21337 status-color
    badge_bg: str  # Popover pill background
    tab_color: Tuple[int, int, int]  # RGB for tab tint mode="status"
    unicode_icon: str
    nerd_icon: str
    ascii_icon: str
    spinner_frames: Tuple[str, ...] = ()
    attention: bool = False  # True when user should notice

    def icon(self, mode: str = "unicode", tick: int = 0, animate: bool = False) -> str:
        if animate and self.spinner_frames and mode != "ascii":
            return self.spinner_frames[tick % len(self.spinner_frames)]
        if mode == "nerd":
            return self.nerd_icon
        if mode == "ascii":
            return self.ascii_icon
        return self.unicode_icon


AGENTS: Dict[str, AgentSpec] = {
    "claude": AgentSpec(
        id="claude",
        name="Claude Code",
        short="Claude",
        color="#D97757",
        accent="#F4A261",
        bg_tint="#342019",
        unicode_glyph="✦",
        nerd_glyph="\U000f06a9",
        ascii_glyph="[C]",
        executables=("claude", "claude-code"),
        title_patterns=("claude", "claude code"),
        aliases=("claude-code", "cc", "anthropic"),
    ),
    "codex": AgentSpec(
        id="codex",
        name="Codex",
        short="Codex",
        color="#10A37F",
        accent="#34D399",
        bg_tint="#0E2922",
        unicode_glyph="⬡",
        nerd_glyph="\U000f0626",
        ascii_glyph="[X]",
        executables=("codex",),
        title_patterns=("codex",),
        aliases=("openai-codex", "cx"),
    ),
    "antigravity": AgentSpec(
        id="antigravity",
        name="Antigravity",
        short="AGY",
        color="#60A5FA",
        accent="#A78BFA",
        bg_tint="#16213B",
        unicode_glyph="▲",
        nerd_glyph="\U000f169d",
        ascii_glyph="[A]",
        executables=("agy", "antigravity"),
        title_patterns=("antigravity", "agy"),
        aliases=("agy",),
    ),
    "gemini": AgentSpec(
        id="gemini",
        name="Gemini CLI",
        short="Gemini",
        color="#8B5CF6",
        accent="#C4B5FD",
        bg_tint="#22193B",
        unicode_glyph="◆",
        nerd_glyph="\U000f0ae2",
        ascii_glyph="[G]",
        executables=("gemini", "gemini-cli"),
        title_patterns=("gemini",),
        aliases=("gemini-cli", "gm"),
    ),
    "cursor": AgentSpec(
        id="cursor",
        name="Cursor Agent",
        short="Cursor",
        color="#38BDF8",
        accent="#BAE6FD",
        bg_tint="#102536",
        unicode_glyph="▸",
        nerd_glyph="\U000f01be",
        ascii_glyph="[U]",
        executables=("cursor-agent", "cursor"),
        title_patterns=("cursor-agent", "cursor agent"),
        aliases=("cursor-agent", "cu"),
    ),
    "qwen": AgentSpec(
        id="qwen",
        name="Qwen Code",
        short="Qwen",
        color="#7C3AED",
        accent="#A855F7",
        bg_tint="#21163A",
        unicode_glyph="◈",
        nerd_glyph="\U000f09d1",
        ascii_glyph="[Q]",
        executables=("qwen", "qwen-code"),
        title_patterns=("qwen",),
        aliases=("qwen-code", "qw"),
    ),
    "opencode": AgentSpec(
        id="opencode",
        name="OpenCode",
        short="OpenCode",
        color="#22D3EE",
        accent="#67E8F9",
        bg_tint="#0E2A30",
        unicode_glyph="⟩",
        nerd_glyph="\U000f0169",
        ascii_glyph="[O]",
        executables=("opencode",),
        title_patterns=("opencode",),
        aliases=("oc",),
    ),
    "aider": AgentSpec(
        id="aider",
        name="Aider",
        short="Aider",
        color="#84CC16",
        accent="#BEF264",
        bg_tint="#1C2910",
        unicode_glyph="⚡",
        nerd_glyph="\U000f140b",
        ascii_glyph="[I]",
        executables=("aider",),
        title_patterns=("aider",),
        aliases=("ai",),
    ),
    "custom": AgentSpec(
        id="custom",
        name="Agent",
        short="Agent",
        color="#94A3B8",
        accent="#CBD5E1",
        bg_tint="#1E293B",
        unicode_glyph="●",
        nerd_glyph="\U000f0633",
        ascii_glyph="[*]",
        executables=(),
        title_patterns=(),
        aliases=("generic", "unknown", "other"),
    ),
}

AGENT_ORDER: Tuple[str, ...] = (
    "claude",
    "codex",
    "antigravity",
    "gemini",
    "cursor",
    "qwen",
    "opencode",
    "aider",
    "custom",
)

# Maps lowercase alias/name -> canonical agent id
_AGENT_ALIAS_MAP: Dict[str, str] = {}
for _agent_id, _spec in AGENTS.items():
    _AGENT_ALIAS_MAP[_agent_id] = _agent_id
    _AGENT_ALIAS_MAP[_spec.name.lower()] = _agent_id
    _AGENT_ALIAS_MAP[_spec.short.lower()] = _agent_id
    for _exe in _spec.executables:
        _AGENT_ALIAS_MAP[_exe.lower()] = _agent_id
    for _alias in _spec.aliases:
        _AGENT_ALIAS_MAP[_alias.lower()] = _agent_id


STATUSES: Dict[str, StatusSpec] = {
    "error": StatusSpec(
        id="error",
        label="Error",
        short="ERR",
        priority=1,
        dot_color="#EF4444",
        text_color="#FCA5A5",
        badge_bg="#3A1618",
        tab_color=(210, 56, 56),
        unicode_icon="✖",
        nerd_icon="\U000f0159",
        ascii_icon="!",
        attention=True,
    ),
    "waiting": StatusSpec(
        id="waiting",
        label="Waiting",
        short="WAIT",
        priority=2,
        dot_color="#3B82F6",
        text_color="#93C5FD",
        badge_bg="#142742",
        tab_color=(52, 120, 224),
        unicode_icon="◉",
        nerd_icon="\U000f0238",
        ascii_icon="?",
        spinner_frames=("◉", "◎"),
        attention=True,
    ),
    "working": StatusSpec(
        id="working",
        label="Working",
        short="RUN",
        priority=3,
        dot_color="#F59E0B",
        text_color="#FCD34D",
        badge_bg="#36260E",
        tab_color=(218, 138, 22),
        unicode_icon="◐",
        nerd_icon="\U000f051f",
        ascii_icon="*",
        spinner_frames=("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"),
    ),
    "background": StatusSpec(
        id="background",
        label="Background",
        short="BG",
        priority=4,
        dot_color="#A855F7",
        text_color="#D8B4FE",
        badge_bg="#2B1640",
        tab_color=(148, 76, 214),
        unicode_icon="◎",
        nerd_icon="\U000f0493",
        ascii_icon="&",
        spinner_frames=("◎", "○"),
    ),
    "done": StatusSpec(
        id="done",
        label="Done",
        short="DONE",
        priority=5,
        dot_color="#10B981",
        text_color="#6EE7B7",
        badge_bg="#0F2E24",
        tab_color=(24, 168, 118),
        unicode_icon="✓",
        nerd_icon="\U000f012c",
        ascii_icon="+",
        attention=True,
    ),
    "idle": StatusSpec(
        id="idle",
        label="Idle",
        short="IDLE",
        priority=6,
        dot_color="#22C55E",
        text_color="#94A3B8",
        badge_bg="#1E293B",
        tab_color=(72, 85, 105),
        unicode_icon="○",
        nerd_icon="\U000f03e4",
        ascii_icon="-",
    ),
}

STATUS_ORDER: Tuple[str, ...] = (
    "error",
    "waiting",
    "working",
    "background",
    "done",
    "idle",
)

_STATUS_ALIAS_MAP: Dict[str, str] = {
    "error": "error",
    "err": "error",
    "failed": "error",
    "fail": "error",
    "crashed": "error",
    "waiting": "waiting",
    "wait": "waiting",
    "blocked": "waiting",
    "needs_input": "waiting",
    "needs-input": "waiting",
    "approval": "waiting",
    "permission": "waiting",
    "prompt": "waiting",
    "working": "working",
    "run": "working",
    "running": "working",
    "busy": "working",
    "thinking": "working",
    "active": "working",
    "background": "background",
    "bg": "background",
    "subagent": "background",
    "done": "done",
    "complete": "done",
    "completed": "done",
    "finished": "done",
    "ready": "done",
    "idle": "idle",
    "standby": "idle",
    "sleep": "idle",
    "stopped": "idle",
    "paused": "idle",
}


def resolve_agent(value: Optional[str]) -> AgentSpec:
    """Resolve an agent id, alias, or executable name to an AgentSpec."""
    if not value:
        return AGENTS["custom"]
    norm = str(value).strip().lower()
    if norm in _AGENT_ALIAS_MAP:
        return AGENTS[_AGENT_ALIAS_MAP[norm]]
    # Substring fallback for wrapper/binary names (e.g., claude-2.1, codex-cli)
    for agent_id in AGENT_ORDER:
        if agent_id == "custom":
            continue
        spec = AGENTS[agent_id]
        for exe in spec.executables:
            if exe in norm:
                return spec
    return AGENTS["custom"]


def resolve_status(value: Optional[str]) -> StatusSpec:
    """Resolve a status name or alias to a StatusSpec."""
    if not value:
        return STATUSES["idle"]
    norm = str(value).strip().lower()
    return STATUSES[_STATUS_ALIAS_MAP.get(norm, "idle")]


def hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    """Convert #RRGGBB hex string to an (r, g, b) tuple."""
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return (148, 163, 184)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def all_agents() -> List[AgentSpec]:
    return [AGENTS[aid] for aid in AGENT_ORDER]


def all_statuses() -> List[StatusSpec]:
    return [STATUSES[sid] for sid in STATUS_ORDER]
