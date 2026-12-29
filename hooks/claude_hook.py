#!/usr/bin/env python3
"""Claude Code hook handler for iterm2-agent-mods.

Reads Claude Code hook JSON from stdin, updates the session state store, and
emits iTerm2 3.7 OSC 21337 (+ optional 7501/1337) directly to /dev/tty.
Always exits 0 and never writes to stdout so it never interferes with Claude Code.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_mods.config import load_config
from agent_mods.osc import build_bundle, build_clear_bundle, write_to_tty
from agent_mods.state import StateStore, current_tty, normalize_session_id, sanitize_text


def _tool_detail(tool_name: str, tool_input: Any) -> str:
    if not isinstance(tool_input, dict):
        return tool_name
    for key in ("file_path", "path", "notebook_path"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            return f"{tool_name} {os.path.basename(val)}"
    for key in ("command", "pattern", "query", "url", "description"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            return f"{tool_name}: {sanitize_text(val, 60)}"
    return tool_name


def map_claude_event(payload: Dict[str, Any], prev_subagents: int = 0) -> Tuple[str, Dict[str, Any]]:
    """Map a Claude Code hook payload to (action, fields). Action is 'set' or 'clear'."""
    event = str(payload.get("hook_event_name") or payload.get("event") or "").strip()
    tool_name = sanitize_text(str(payload.get("tool_name") or ""), 40)
    tool_input = payload.get("tool_input")
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else os.getcwd()
    model = sanitize_text(str(payload.get("model") or ""), 48)

    fields: Dict[str, Any] = {
        "agent": "claude",
        "cwd": cwd,
        "event": event or "update",
        "source": "hook",
    }
    if model:
        fields["model"] = model

    if event == "SessionEnd":
        return "clear", fields

    if event == "SessionStart":
        fields.update(state="idle", tool="", detail="Session ready", subagents=0)
        return "set", fields

    if event == "UserPromptSubmit":
        prompt = sanitize_text(str(payload.get("prompt") or ""), 110)
        fields.update(state="working", tool="", detail="Thinking…")
        if prompt:
            fields["task"] = prompt
        return "set", fields

    if event == "PreToolUse":
        detail = _tool_detail(tool_name, tool_input) if tool_name else "Running tool"
        fields.update(state="working", tool=tool_name, detail=detail)
        return "set", fields

    if event == "PostToolUse":
        fields.update(state="working", tool=tool_name, detail=f"Finished {tool_name}" if tool_name else "Working")
        return "set", fields

    if event == "PostToolUseFailure":
        err = sanitize_text(str(payload.get("error") or payload.get("message") or ""), 70)
        detail = f"{tool_name} failed: {err}" if (tool_name and err) else (err or f"{tool_name or 'Tool'} failed")
        fields.update(state="error", tool=tool_name, detail=detail)
        return "set", fields

    if event == "PermissionRequest":
        detail = f"Approve {_tool_detail(tool_name, tool_input)}" if tool_name else "Needs approval"
        fields.update(state="waiting", tool=tool_name, detail=detail)
        return "set", fields

    if event == "Notification":
        msg = sanitize_text(str(payload.get("message") or payload.get("title") or ""), 90)
        ntype = str(payload.get("notification_type") or "").lower()
        if "permission" in ntype or "input" in ntype or "idle" in ntype or "waiting" in ntype:
            fields.update(state="waiting", detail=msg or "Waiting for input")
        elif "error" in ntype:
            fields.update(state="error", detail=msg or "Error")
        else:
            fields.update(state="waiting", detail=msg or "Needs attention")
        return "set", fields

    if event == "SubagentStart":
        count = prev_subagents + 1
        fields.update(state="working", subagents=count, detail=f"Subagent started ({count} active)")
        return "set", fields

    if event == "SubagentStop":
        count = max(0, prev_subagents - 1)
        fields.update(
            state="background" if count > 0 else "working",
            subagents=count,
            detail=f"{count} subagent(s) running" if count > 0 else "Subagent completed",
        )
        return "set", fields

    if event == "Stop":
        if prev_subagents > 0:
            fields.update(state="background", detail=f"{prev_subagents} subagent(s) running")
        else:
            fields.update(state="done", tool="", detail="Finished turn")
        return "set", fields

    fields.update(state="working", detail=event or "Active")
    return "set", fields


def process_payload(payload: Dict[str, Any], *, state_dir: str | None = None, emit_osc: bool = True) -> None:
    cfg = load_config()
    store = StateStore(state_dir)
    sid = normalize_session_id(os.environ.get("ITERM_SESSION_ID", ""))
    tty = current_tty()
    existing = store.get(session_id=sid, tty=tty)
    prev_subagents = existing.subagents if existing else 0

    action, fields = map_claude_event(payload, prev_subagents=prev_subagents)
    if action == "clear":
        store.clear(session_id=sid, tty=tty)
        if emit_osc:
            write_to_tty(
                build_clear_bundle(
                    emit_7501=cfg.emit_osc_7501,
                    emit_user_vars=cfg.emit_osc_1337_user_vars,
                ),
                tty_path=tty or None,
            )
        return

    rec = store.upsert(
        session_id=sid,
        tty=tty,
        pid=os.getppid(),
        **fields,
    )
    if emit_osc:
        write_to_tty(
            build_bundle(
                agent=rec.agent,
                state=rec.state,
                detail=rec.detail or rec.tool,
                model=rec.model,
                branch=rec.branch,
                glyph_mode=cfg.glyph_mode,
                emit_7501=cfg.emit_osc_7501,
                emit_user_vars=cfg.emit_osc_1337_user_vars,
            ),
            tty_path=tty or None,
        )


def main() -> int:
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return 0
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 0
        process_payload(payload)
    except Exception:
        # Never break the host agent
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
