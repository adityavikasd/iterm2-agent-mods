"""Terminal escape sequence emitters for iTerm2 3.7 native session status.

Supports:
- OSC 21337: iTerm2 3.7 Session Status (indicator dot, status subtitle, status-color, detail)
- OSC 7501:  Program Status Protocol (state + optional progress)
- OSC 1337:  iTerm2 SetUserVar (works across SSH sessions too)
- Automatic tmux DCS passthrough when $TMUX is set
"""

from __future__ import annotations

import base64
import os
import re
import sys
from typing import Dict, List, Optional

from .registry import AgentSpec, StatusSpec, resolve_agent, resolve_status

_STRIP_CTL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f;]+")
_STRIP_TITLE_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")

_OSC_7501_STATE = {
    "error": "error",
    "waiting": "blocked",
    "working": "working",
    "background": "working",
    "done": "done",
    "idle": "idle",
}


def _clean_osc_value(value: str, max_len: int = 80) -> str:
    cleaned = _STRIP_CTL_RE.sub(" ", str(value))
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_len:
        return cleaned[: max(0, max_len - 1)].rstrip() + "…"
    return cleaned


def _wrap_tmux(seq: str, in_tmux: Optional[bool] = None) -> str:
    use_tmux = bool(os.environ.get("TMUX")) if in_tmux is None else in_tmux
    if not use_tmux:
        return seq
    # Double ESC characters inside the DCS tmux passthrough payload
    return "\x1bPtmux;" + seq.replace("\x1b", "\x1b\x1b") + "\x1b\\"


def build_osc_21337(
    *,
    agent: str,
    state: str,
    detail: str = "",
    glyph_mode: str = "unicode",
    in_tmux: Optional[bool] = None,
) -> str:
    """Build iTerm2 3.7 OSC 21337 session status escape sequence."""
    ag: AgentSpec = resolve_agent(agent)
    st: StatusSpec = resolve_status(state)
    glyph = ag.glyph(glyph_mode)
    state_icon = st.icon(glyph_mode)
    status_text = _clean_osc_value(f"{glyph} {ag.short} {state_icon} {st.label}", 60)
    parts: List[str] = [
        f"indicator={st.dot_color}",
        f"status={status_text}",
        f"status-color={st.text_color}",
    ]
    if detail:
        parts.append(f"detail={_clean_osc_value(detail, 100)}")
    seq = "\x1b]21337;" + ";".join(parts) + "\x07"
    return _wrap_tmux(seq, in_tmux=in_tmux)


def build_osc_21337_clear(in_tmux: Optional[bool] = None) -> str:
    """Clear iTerm2 3.7 session status indicator and subtitle."""
    seq = "\x1b]21337;indicator=;status=;status-color=;detail=\x07"
    return _wrap_tmux(seq, in_tmux=in_tmux)


def build_osc_7501(
    *,
    state: str,
    progress: Optional[int] = None,
    in_tmux: Optional[bool] = None,
) -> str:
    """Build OSC 7501 Program Status Protocol sequence."""
    mapped = _OSC_7501_STATE.get(resolve_status(state).id, "idle")
    payload = f"state={mapped}"
    if progress is not None and 0 <= progress <= 100:
        payload += f":progress={int(progress)}"
    seq = f"\x1b]7501;{payload}\x07"
    return _wrap_tmux(seq, in_tmux=in_tmux)


def build_osc_1337_user_var(name: str, value: str, in_tmux: Optional[bool] = None) -> str:
    """Build iTerm2 OSC 1337 SetUserVar sequence (base64-encoded value)."""
    safe_name = re.sub(r"[^a-zA-Z0-9_]", "_", name)
    clean_val = _STRIP_TITLE_RE.sub(" ", str(value))
    b64 = base64.b64encode(clean_val.encode("utf-8")).decode("ascii")
    seq = f"\x1b]1337;SetUserVar={safe_name}={b64}\x07"
    return _wrap_tmux(seq, in_tmux=in_tmux)


def build_bundle(
    *,
    agent: str,
    state: str,
    detail: str = "",
    model: str = "",
    branch: str = "",
    glyph_mode: str = "unicode",
    emit_7501: bool = False,
    emit_user_vars: bool = True,
    progress: Optional[int] = None,
    in_tmux: Optional[bool] = None,
) -> str:
    """Build the combined escape sequence bundle for a session update."""
    ag = resolve_agent(agent)
    st = resolve_status(state)
    chunks = [
        build_osc_21337(
            agent=ag.id,
            state=st.id,
            detail=detail,
            glyph_mode=glyph_mode,
            in_tmux=in_tmux,
        )
    ]
    if emit_7501:
        chunks.append(build_osc_7501(state=st.id, progress=progress, in_tmux=in_tmux))
    if emit_user_vars:
        user_vars: Dict[str, str] = {
            "agent_id": ag.id,
            "agent_name": ag.name,
            "agent_short": ag.short,
            "agent_icon": ag.glyph(glyph_mode),
            "agent_color": ag.color,
            "agent_state": st.id,
            "agent_state_label": st.label,
            "agent_state_icon": st.icon(glyph_mode),
            "agent_detail": _clean_osc_value(detail, 80),
            "agent_model": _clean_osc_value(model, 40),
            "agent_branch": _clean_osc_value(branch, 48),
        }
        for k, v in user_vars.items():
            chunks.append(build_osc_1337_user_var(k, v, in_tmux=in_tmux))
    return "".join(chunks)


def build_clear_bundle(
    *,
    emit_7501: bool = False,
    emit_user_vars: bool = True,
    in_tmux: Optional[bool] = None,
) -> str:
    chunks = [build_osc_21337_clear(in_tmux=in_tmux)]
    if emit_7501:
        chunks.append(build_osc_7501(state="idle", in_tmux=in_tmux))
    if emit_user_vars:
        for k in (
            "agent_id",
            "agent_name",
            "agent_short",
            "agent_icon",
            "agent_color",
            "agent_state",
            "agent_state_label",
            "agent_state_icon",
            "agent_detail",
            "agent_model",
            "agent_branch",
        ):
            chunks.append(build_osc_1337_user_var(k, "", in_tmux=in_tmux))
    return "".join(chunks)


def write_to_tty(payload: str, tty_path: Optional[str] = None) -> bool:
    """Safely write escape sequences directly to the controlling terminal.

    Hooks often have stdout redirected to JSON parsing by the host CLI, so
    writing to /dev/tty (or the session's tty device) keeps hook stdout clean.
    """
    if not payload:
        return False
    targets: List[str] = []
    if tty_path:
        targets.append(tty_path)
    targets.append("/dev/tty")
    for target in targets:
        try:
            with open(target, "w", encoding="utf-8", errors="ignore") as fh:
                fh.write(payload)
                fh.flush()
            return True
        except OSError:
            continue
    # Only fall back to stdout if it is actually a TTY
    try:
        if sys.stdout.isatty():
            sys.stdout.write(payload)
            sys.stdout.flush()
            return True
    except OSError:
        pass
    return False
