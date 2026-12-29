#!/usr/bin/env python3
"""Generic hook handler for Gemini CLI, Antigravity (agy), Qwen, Cursor, OpenCode, or Aider.

Usage:
    python3 hooks/gemini_hook.py --agent gemini
    python3 hooks/gemini_hook.py --agent antigravity
    python3 hooks/gemini_hook.py --agent qwen
"""

from __future__ import annotations

import argparse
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
from agent_mods.registry import resolve_agent
from agent_mods.state import StateStore, current_tty, normalize_session_id, sanitize_text


def map_generic_event(payload: Dict[str, Any], agent: str = "gemini") -> Tuple[str, Dict[str, Any]]:
    ag = resolve_agent(agent).id
    event = str(
        payload.get("hook_event_name")
        or payload.get("event")
        or payload.get("type")
        or ""
    ).strip()
    low = event.lower()
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else os.getcwd()
    model = sanitize_text(str(payload.get("model") or ""), 48)
    tool_name = sanitize_text(str(payload.get("tool_name") or payload.get("tool") or ""), 40)
    message = sanitize_text(str(payload.get("message") or payload.get("prompt") or ""), 100)

    fields: Dict[str, Any] = {
        "agent": ag,
        "cwd": cwd,
        "event": event or "update",
        "source": "hook",
    }
    if model:
        fields["model"] = model
    if tool_name:
        fields["tool"] = tool_name

    if "sessionend" in low or low in ("session_end", "exit", "shutdown"):
        return "clear", fields
    if "sessionstart" in low or low == "session_start":
        fields.update(state="idle", detail="Session ready")
        return "set", fields
    if "error" in low or "fail" in low:
        fields.update(state="error", detail=message or f"{tool_name or 'Step'} failed")
        return "set", fields
    if "permission" in low or "approval" in low or "notification" in low or "wait" in low:
        fields.update(state="waiting", detail=message or "Waiting for input")
        return "set", fields
    if "beforetool" in low or "pretool" in low:
        fields.update(state="working", detail=f"Running {tool_name}" if tool_name else "Running tool")
        return "set", fields
    if "aftertool" in low or "posttool" in low:
        fields.update(state="working", detail=f"Finished {tool_name}" if tool_name else "Working")
        return "set", fields
    if "beforeagent" in low or "userprompt" in low or "start" in low:
        if message:
            fields["task"] = message
        fields.update(state="working", detail="Thinking…")
        return "set", fields
    if "afteragent" in low or "stop" in low or "complete" in low or "done" in low:
        fields.update(state="done", tool="", detail=message or "Finished turn")
        return "set", fields

    fields.update(state="working", detail=message or event or "Active")
    return "set", fields


def process_payload(
    payload: Dict[str, Any],
    *,
    agent: str = "gemini",
    state_dir: str | None = None,
    emit_osc: bool = True,
) -> None:
    cfg = load_config()
    store = StateStore(state_dir)
    sid = normalize_session_id(os.environ.get("ITERM_SESSION_ID", ""))
    tty = current_tty()

    action, fields = map_generic_event(payload, agent=agent)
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
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument("--agent", default="gemini")
        args, _ = parser.parse_known_args()
        raw = sys.stdin.read()
        if not raw.strip():
            return 0
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 0
        process_payload(payload, agent=args.agent)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
