#!/usr/bin/env python3
"""Codex CLI notify hook handler for iterm2-agent-mods.

Codex invokes the notify command with a JSON payload as argv[1] (also accepts stdin).
Always exits 0 and avoids writing to stdout.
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


def map_codex_event(payload: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """Map a Codex CLI notify payload to (action, fields)."""
    etype = str(payload.get("type") or payload.get("event") or "").strip().lower()
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else os.getcwd()
    model = sanitize_text(str(payload.get("model") or ""), 48)
    last_msg = sanitize_text(str(payload.get("last-assistant-message") or payload.get("message") or ""), 90)
    inputs = payload.get("input-messages")
    task = ""
    if isinstance(inputs, list) and inputs:
        last_in = inputs[-1]
        if isinstance(last_in, str):
            task = sanitize_text(last_in, 100)
        elif isinstance(last_in, dict):
            task = sanitize_text(str(last_in.get("content") or ""), 100)

    fields: Dict[str, Any] = {
        "agent": "codex",
        "cwd": cwd,
        "event": etype or "notify",
        "source": "hook",
    }
    if model:
        fields["model"] = model
    if task:
        fields["task"] = task

    if etype in ("session-end", "session_end", "exit"):
        return "clear", fields
    if "error" in etype or "fail" in etype:
        fields.update(state="error", detail=last_msg or "Turn failed")
        return "set", fields
    if "approval" in etype or "wait" in etype or "permission" in etype or "confirm" in etype:
        fields.update(state="waiting", detail=last_msg or "Needs approval")
        return "set", fields
    if "start" in etype or "working" in etype or "running" in etype:
        fields.update(state="working", detail=last_msg or "Working…")
        return "set", fields
    # Default Codex `notify` event is `agent-turn-complete`
    fields.update(state="done", detail=last_msg or "Turn complete")
    return "set", fields


def process_payload(payload: Dict[str, Any], *, state_dir: str | None = None, emit_osc: bool = True) -> None:
    cfg = load_config()
    store = StateStore(state_dir)
    sid = normalize_session_id(os.environ.get("ITERM_SESSION_ID", ""))
    tty = current_tty()

    action, fields = map_codex_event(payload)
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
                detail=rec.detail or rec.task,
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
        raw = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()
        if not raw.strip():
            return 0
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 0
        process_payload(payload)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
