#!/usr/bin/env python3
"""iTerm2 3.7 AutoLaunch Plugin — Agent Icons, Status Bars, Title Provider & Tab Tint.

Features:
  1. "Agent Fleet" Status Bar component with custom Retina icon & clickable HTML dashboard popover
  2. "Active Agent" Status Bar component with live session metadata & clickable detail card popover
  3. "Agent Status Title" dynamic Title Provider with agent & status glyphs
  4. Automatic Tab Colorizer (by status state or agent brand) + optional corner badge
  5. Syncs `user.agent_*` session variables for iTerm2 3.7 Rich Tab Content
  6. Process-tree fallback detection for agents running without hooks

Installation:
  Run ./install.sh (or copy/symlink into iTerm2's Scripts/AutoLaunch directory).

Self-test (no iTerm2 required):
  python3 iterm2/AutoLaunch/agent_mods.py --self-test
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_LEADING_SPINNER_RE = re.compile(r"^[\s✳✶✷✸✹✺✦✧◆◇◈◉◎◐◑◒◓⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏▸▲⬡⟩⚡●○✖✓•·\-]+")
_GENERIC_TITLES = {"", "default", "shell", "zsh", "bash", "fish", "-zsh", "login", "node", "python", "python3"}


def _clean_session_title(raw: str, agent_id: str = "", project: str = "") -> str:
    """Clean an iTerm2 terminalWindowName/autoName into a crisp card title."""
    s = " ".join(str(raw or "").split()).strip()
    if not s:
        return ""
    s = _LEADING_SPINNER_RE.sub("", s).strip()
    low = s.lower()
    if low in _GENERIC_TITLES:
        return ""
    ag = resolve_agent(agent_id) if agent_id else None
    if ag and low in (ag.id, ag.short.lower(), ag.name.lower(), *(e.lower() for e in ag.executables)):
        return ""
    if project and low == project.lower():
        return ""
    return s[:80]

# Ensure bundled library and assets are importable under iTerm2's Python runtime.
_HERE = Path(__file__).resolve().parent
_CANDIDATE_ROOTS = [
    _HERE,
    _HERE / "agent_mods_bundle",
    _HERE.parent.parent,
    Path.home() / ".local" / "share" / "iterm2-agent-mods",
]
for _root in _CANDIDATE_ROOTS:
    if _root.is_dir() and str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from agent_mods.config import Config, load_config  # noqa: E402
from agent_mods.detect import detect_in_tree, snapshot_processes  # noqa: E402
from agent_mods.osc import build_osc_21337, build_osc_21337_clear  # noqa: E402
from agent_mods.registry import hex_to_rgb, resolve_agent, resolve_status  # noqa: E402
from agent_mods.render import (  # noqa: E402
    format_badge,
    format_fleet_bar,
    format_session_bar,
    format_tab_title,
    render_fleet_popover,
    render_session_popover,
    render_toolbelt_html,
)
from agent_mods.server import FleetWebServer, serialize_fleet_snapshot  # noqa: E402
from agent_mods.state import AgentRecord, StateStore, format_duration  # noqa: E402

try:
    from assets.icon_data import get_png_b64  # noqa: E402
except ImportError:  # pragma: no cover
    from icon_data import get_png_b64  # type: ignore  # noqa: E402


class AgentMonitor:
    """Shared polling coordinator that keeps all UI surfaces in sync."""

    def __init__(self, cfg: Optional[Config] = None):
        self.cfg = cfg or load_config()
        self.store = StateStore()
        self.by_session: Dict[str, AgentRecord] = {}
        self.tab_labels: Dict[str, str] = {}
        self.records: List[AgentRecord] = []
        self.current_session_id: str = ""
        self.tick: int = 0
        self._last_visual: Dict[str, Tuple[Any, ...]] = {}
        self._last_vars: Dict[str, Dict[str, str]] = {}
        self._last_osc: Dict[str, Optional[Tuple[str, str, str, str]]] = {}
        self._proc_state_since: Dict[str, Tuple[str, str, float]] = {}
        self._proc_started_at: Dict[str, Tuple[str, float]] = {}
        self._session_tty_cache: Dict[str, str] = {}
        self._cfg_mtime: float = 0.0
        self._last_prune: float = 0.0

    def _maybe_reload_config(self) -> None:
        from agent_mods.config import DEFAULT_CONFIG_PATH

        try:
            mtime = DEFAULT_CONFIG_PATH.stat().st_mtime
        except OSError:
            return
        if mtime > self._cfg_mtime:
            self._cfg_mtime = mtime
            self.cfg = load_config()

    async def refresh(self, app: Any, iterm2_mod: Any) -> None:
        self._maybe_reload_config()
        now = time.time()
        self.tick += 1

        # Prune stale hook records once per minute
        should_prune = (now - self._last_prune) > 60.0
        if should_prune:
            self._last_prune = now
        stored = self.store.list_all(
            stale_ttl_seconds=self.cfg.stale_ttl_seconds,
            prune=should_prune,
        )

        by_sid: Dict[str, AgentRecord] = {}
        by_tty: Dict[str, AgentRecord] = {}
        for rec in stored:
            if rec.session_id:
                by_sid[rec.session_id] = rec
            if rec.tty:
                by_tty[rec.tty] = rec

        # Single process snapshot shared across all tabs/panes
        procs = snapshot_processes() if self.cfg.enable_process_detection else {}

        new_by_session: Dict[str, AgentRecord] = {}
        new_tab_labels: Dict[str, str] = {}
        live_sids = set()

        for win_idx, window in enumerate(app.terminal_windows):
            for tab_idx, tab in enumerate(window.tabs):
                tab_label = f"T{tab_idx + 1}" if len(app.terminal_windows) == 1 else f"W{win_idx + 1}·T{tab_idx + 1}"
                for session in tab.sessions:
                    sid = session.session_id
                    live_sids.add(sid)
                    new_tab_labels[sid] = tab_label

                    rec = by_sid.get(sid)
                    if rec is None:
                        tty = self._session_tty_cache.get(sid, "")
                        if not tty:
                            try:
                                tty_val = await session.async_get_variable("tty")
                                tty = str(tty_val or "")
                                if tty:
                                    self._session_tty_cache[sid] = tty
                            except Exception:
                                tty = ""
                        if tty:
                            rec = by_tty.get(tty)

                    # Fallback: process-tree detection for agents without hooks
                    if rec is None and self.cfg.enable_process_detection:
                        job_pid = 0
                        job_name = ""
                        cwd = ""
                        try:
                            jp = await session.async_get_variable("jobPid")
                            if jp:
                                job_pid = int(jp)
                        except Exception:
                            pass
                        try:
                            jn = await session.async_get_variable("jobName")
                            job_name = str(jn or "")
                        except Exception:
                            pass
                        detected = detect_in_tree(job_pid, procs, fallback_job_name=job_name)
                        if detected is not None:
                            try:
                                path_val = await session.async_get_variable("path")
                                cwd = str(path_val or "")
                            except Exception:
                                cwd = ""
                            prev_start = self._proc_started_at.get(sid)
                            if prev_start and prev_start[0] == detected.agent:
                                started_ts = prev_start[1]
                            else:
                                started_ts = now
                                self._proc_started_at[sid] = (detected.agent, started_ts)

                            prev_state = self._proc_state_since.get(sid)
                            if prev_state and prev_state[0] == detected.agent and prev_state[1] == detected.state:
                                changed_ts = prev_state[2]
                            else:
                                changed_ts = now
                                self._proc_state_since[sid] = (detected.agent, detected.state, changed_ts)

                            rec = AgentRecord(
                                agent=detected.agent,
                                state=detected.state,
                                session_id=sid,
                                tty=self._session_tty_cache.get(sid, ""),
                                pid=detected.pid,
                                cwd=cwd,
                                detail=detected.command_hint,
                                source="process",
                                started_at=started_ts,
                                updated_at=now,
                                state_changed_at=changed_ts,
                            ).normalize()
                        else:
                            self._proc_started_at.pop(sid, None)
                            self._proc_state_since.pop(sid, None)

                    # Optional auto-expire "done" highlight into "idle"
                    if (
                        rec is not None
                        and self.cfg.done_expire_seconds > 0
                        and rec.state == "done"
                        and rec.elapsed_seconds(now=now) >= self.cfg.done_expire_seconds
                    ):
                        rec = AgentRecord(**rec.to_dict())
                        rec.state = "idle"

                    if rec is not None:
                        # Pull the live iTerm2 session title (OSC 0/2 or user-edited tab name)
                        # so cards always show real conversation/session titles instead of just "workspace".
                        win_title = ""
                        auto_title = ""
                        icon_title = ""
                        try:
                            win_title = str(await session.async_get_variable("terminalWindowName") or "")
                        except Exception:
                            pass
                        try:
                            auto_title = str(await session.async_get_variable("autoName") or "")
                        except Exception:
                            pass
                        try:
                            icon_title = str(await session.async_get_variable("terminalIconName") or "")
                        except Exception:
                            pass
                        best_title = (
                            _clean_session_title(win_title, rec.agent, rec.project)
                            or _clean_session_title(icon_title, rec.agent, rec.project)
                            or _clean_session_title(auto_title, rec.agent, rec.project)
                        )
                        if best_title:
                            rec = AgentRecord(**rec.to_dict())
                            rec.title = best_title
                        new_by_session[sid] = rec

                    await self._sync_session_visuals(session, rec, iterm2_mod, now)

        # Track focused session for highlighting inside the Toolbelt sidebar
        try:
            cur_win = app.current_terminal_window
            cur_tab = cur_win.current_tab if cur_win else None
            cur_sess = cur_tab.current_session if cur_tab else None
            self.current_session_id = cur_sess.session_id if cur_sess else ""
        except Exception:
            self.current_session_id = ""

        # Clean up caches for closed sessions
        for stale_sid in list(self._last_visual.keys()):
            if stale_sid not in live_sids:
                self._last_visual.pop(stale_sid, None)
                self._last_vars.pop(stale_sid, None)
                self._last_osc.pop(stale_sid, None)
                self._proc_state_since.pop(stale_sid, None)
                self._proc_started_at.pop(stale_sid, None)
                self._session_tty_cache.pop(stale_sid, None)

        self.by_session = new_by_session
        self.tab_labels = new_tab_labels
        self.records = sorted(
            new_by_session.values(),
            key=lambda r: (resolve_status(r.state).priority, -r.updated_at),
        )

    async def _sync_session_visuals(
        self,
        session: Any,
        rec: Optional[AgentRecord],
        iterm2_mod: Any,
        now: float,
    ) -> None:
        sid = session.session_id

        # 1. Sync user.agent_* session variables (used by Rich Tab Content & badges)
        if rec is None:
            desired_vars: Dict[str, str] = {
                "user.agent_id": "",
                "user.agent_name": "",
                "user.agent_short": "",
                "user.agent_icon": "",
                "user.agent_color": "",
                "user.agent_state": "",
                "user.agent_state_label": "",
                "user.agent_state_icon": "",
                "user.agent_detail": "",
                "user.agent_model": "",
                "user.agent_branch": "",
                "user.agent_elapsed": "",
                "user.agent_subagents": "",
            }
        else:
            ag = resolve_agent(rec.agent)
            st = resolve_status(rec.state)
            desired_vars = {
                "user.agent_id": ag.id,
                "user.agent_name": ag.name,
                "user.agent_short": ag.short,
                "user.agent_icon": ag.glyph(self.cfg.glyph_mode),
                "user.agent_color": ag.color,
                "user.agent_state": st.id,
                "user.agent_state_label": st.label,
                "user.agent_state_icon": st.icon(self.cfg.glyph_mode, tick=0, animate=False),
                "user.agent_detail": rec.detail or rec.tool or "",
                "user.agent_model": rec.model,
                "user.agent_branch": rec.branch,
                "user.agent_elapsed": format_duration(rec.elapsed_seconds(now=now)),
                "user.agent_subagents": str(rec.subagents) if rec.subagents else "",
            }

        prev_vars = self._last_vars.get(sid, {})
        changed_vars = {k: v for k, v in desired_vars.items() if prev_vars.get(k) != v}
        if changed_vars:
            for k, v in changed_vars.items():
                try:
                    await session.async_set_variable(k, v)
                except Exception:
                    pass
            self._last_vars[sid] = desired_vars

        # 2. Inject native iTerm2 3.7 OSC 21337 directly into the session VT stream
        #    so tab dots, colored subtitles & the Session Status toolbelt light up even without hooks!
        if self.cfg.inject_osc_21337:
            osc_key: Optional[Tuple[str, str, str, str]] = (
                (rec.agent, rec.state, rec.detail or rec.tool or "", self.cfg.glyph_mode)
                if rec is not None
                else None
            )
            if self._last_osc.get(sid) != osc_key:
                prev_osc = self._last_osc.get(sid)
                self._last_osc[sid] = osc_key
                try:
                    if osc_key is not None:
                        seq = build_osc_21337(
                            agent=osc_key[0],
                            state=osc_key[1],
                            detail=osc_key[2],
                            glyph_mode=osc_key[3],
                            in_tmux=False,
                        )
                        await session.async_inject(seq.encode("utf-8"))
                    elif prev_osc is not None:
                        seq = build_osc_21337_clear(in_tmux=False)
                        await session.async_inject(seq.encode("utf-8"))
                except Exception:
                    pass

        # 3. Sync tab color tint and optional corner badge (only when changed!)
        tab_rgb: Optional[Tuple[int, int, int]] = None
        if rec is not None and self.cfg.tab_color_mode != "off":
            if self.cfg.tab_color_mode == "agent":
                tab_rgb = hex_to_rgb(resolve_agent(rec.agent).color)
            else:
                tab_rgb = resolve_status(rec.state).tab_color

        badge_text = format_badge(rec, self.cfg) if self.cfg.enable_badge else None
        visual_key = (
            tab_rgb,
            self.cfg.tab_color_mode,
            self.cfg.reset_tab_color_when_inactive,
            badge_text,
        )
        if self._last_visual.get(sid) == visual_key:
            return

        prev_key = self._last_visual.get(sid)
        self._last_visual[sid] = visual_key

        try:
            change = iterm2_mod.LocalWriteOnlyProfile()
            dirty = False
            if tab_rgb is not None:
                change.set_tab_color(iterm2_mod.Color(*tab_rgb))
                change.set_use_tab_color(True)
                dirty = True
            elif prev_key is not None and prev_key[0] is not None and self.cfg.reset_tab_color_when_inactive:
                change.set_use_tab_color(False)
                dirty = True

            if self.cfg.enable_badge:
                change.set_badge_text(badge_text or "")
                dirty = True

            if dirty:
                await session.async_set_profile_properties(change)
        except Exception:
            pass


def _build_icons(iterm2_mod: Any, icon_id: str) -> List[Any]:
    return [
        iterm2_mod.StatusBarComponent.Icon(1, get_png_b64(icon_id, 1)),
        iterm2_mod.StatusBarComponent.Icon(2, get_png_b64(icon_id, 2)),
    ]


async def main(connection: Any) -> None:
    import iterm2

    app = await iterm2.async_get_app(connection)
    monitor = AgentMonitor()

    # Initial scan happens AFTER registering components/title provider below so
    # iTerm2 sees user.agent_* updates and immediately evaluates tab titles.
    async def poll_loop() -> None:
        try:
            await monitor.refresh(app, iterm2)
        except Exception as exc:
            print(f"[agent_mods] initial refresh error: {exc}", flush=True)
        while True:
            await asyncio.sleep(monitor.cfg.poll_interval)
            try:
                await monitor.refresh(app, iterm2)
            except Exception as exc:
                print(f"[agent_mods] refresh error: {exc}", flush=True)

    # --- Interactive Click-to-Jump Loopback Server (powers Toolbelt & Popover) ---
    async def activate_session(session_id: str) -> bool:
        try:
            target = app.get_session_by_id(session_id)
            if target is None:
                return False
            await app.async_activate()
            await target.async_activate(select_tab=True, order_window_front=True)
            monitor.current_session_id = session_id
            return True
        except Exception:
            return False

    async def clear_session(session_id: str) -> bool:
        try:
            removed = monitor.store.clear(session_id=session_id)
            if removed:
                await monitor.refresh(app, iterm2)
            return removed > 0
        except Exception:
            return False

    server = FleetWebServer(
        get_snapshot=lambda: serialize_fleet_snapshot(
            monitor.records,
            monitor.cfg,
            current_session_id=monitor.current_session_id,
            tab_labels=monitor.tab_labels,
        ),
        render_page=lambda base_url, token: render_toolbelt_html(base_url, token, monitor.cfg),
        on_activate=activate_session,
        on_clear=clear_session,
    )
    server_started = False
    try:
        await server.start()
        server_started = True
    except Exception:
        server_started = False

    if server_started and monitor.cfg.enable_toolbelt:
        try:
            await iterm2.tool.async_register_web_view_tool(
                connection,
                display_name="Agent Fleet",
                identifier="com.local.agent-mods.toolbelt",
                reveal_if_already_registered=True,
                url=server.toolbelt_url,
            )
        except Exception:
            pass

    # --- Status Bar Component #1: Agent Fleet ---
    fleet_component = iterm2.StatusBarComponent(
        short_description="Agent Fleet",
        detailed_description="Shows live coding agent counts & status across all tabs. Click for Fleet Dashboard.",
        knobs=[
            iterm2.StringKnob(
                "Style (icons / agents / full)",
                "icons",
                "icons",
                "style",
            ),
            iterm2.CheckboxKnob(
                "Animate spinners",
                True,
                "animate",
            ),
        ],
        exemplar="◉1 ◐2 ✓1",
        update_cadence=1.0,
        identifier="com.local.agent-mods.fleet",
        icons=_build_icons(iterm2, "fleet"),
    )

    @iterm2.StatusBarRPC
    async def fleet_coro(knobs: Dict[str, Any]) -> str:
        style = str(knobs.get("style") or monitor.cfg.fleet_bar_style).strip().lower()
        if style not in ("icons", "agents", "full"):
            style = monitor.cfg.fleet_bar_style
        orig_anim = monitor.cfg.animate_spinners
        monitor.cfg.animate_spinners = bool(knobs.get("animate", orig_anim))
        try:
            return format_fleet_bar(monitor.records, monitor.cfg, tick=monitor.tick, style_override=style)
        finally:
            monitor.cfg.animate_spinners = orig_anim

    @iterm2.RPC
    async def fleet_onclick(session_id: str) -> None:
        html_doc = render_fleet_popover(
            monitor.records,
            monitor.cfg,
            current_session_id=session_id,
            tab_labels=monitor.tab_labels,
            action_url=server.base_url if server_started else "",
            token=server.token if server_started else "",
        )
        est_height = max(240, min(640, 150 + 92 * max(1, len(monitor.records))))
        await fleet_component.async_open_popover(
            session_id,
            html_doc,
            iterm2.util.Size(440, est_height),
        )

    await fleet_component.async_register(connection, fleet_coro, onclick=fleet_onclick)

    # --- Status Bar Component #2: Active Session Agent ---
    active_component = iterm2.StatusBarComponent(
        short_description="Active Agent",
        detailed_description="Shows the coding agent icon, state, tool & elapsed time for this tab. Click for details.",
        knobs=[
            iterm2.CheckboxKnob("Show current tool/detail", True, "show_detail"),
            iterm2.CheckboxKnob("Show elapsed time", True, "show_elapsed"),
        ],
        exemplar="✦ Claude ◉ Waiting · 1m12s",
        update_cadence=1.0,
        identifier="com.local.agent-mods.active",
        icons=_build_icons(iterm2, "custom"),
    )

    @iterm2.StatusBarRPC
    async def active_coro(
        knobs: Dict[str, Any],
        session_id: str = iterm2.Reference("id"),
    ) -> str:
        rec = monitor.by_session.get(session_id)
        return format_session_bar(
            rec,
            monitor.cfg,
            tick=monitor.tick,
            show_detail=bool(knobs.get("show_detail", True)),
            show_elapsed=bool(knobs.get("show_elapsed", True)),
        )

    @iterm2.RPC
    async def active_onclick(session_id: str) -> None:
        rec = monitor.by_session.get(session_id)
        html_doc = render_session_popover(rec, monitor.cfg)
        est_height = 240 if not rec else max(320, min(560, 290 + 24 * len(rec.history[-6:])))
        await active_component.async_open_popover(
            session_id,
            html_doc,
            iterm2.util.Size(400, est_height),
        )

    await active_component.async_register(connection, active_coro, onclick=active_onclick)

    # --- Title Provider: Agent Status Title ---
    @iterm2.TitleProviderRPC
    async def agent_title_provider(
        session_id: str = iterm2.Reference("id"),
        agent_id: str = iterm2.Reference("user.agent_id?"),
        agent_short: str = iterm2.Reference("user.agent_short?"),
        agent_icon: str = iterm2.Reference("user.agent_icon?"),
        agent_state: str = iterm2.Reference("user.agent_state?"),
        agent_state_icon: str = iterm2.Reference("user.agent_state_icon?"),
        agent_detail: str = iterm2.Reference("user.agent_detail?"),
        agent_branch: str = iterm2.Reference("user.agent_branch?"),
        auto_name: str = iterm2.Reference("autoName?"),
        window_name: str = iterm2.Reference("terminalWindowName?"),
        job_name: str = iterm2.Reference("jobName?"),
        path: str = iterm2.Reference("path?"),
        profile_name: str = iterm2.Reference("profileName?"),
    ) -> str:
        try:
            proj = os.path.basename(str(path or "").rstrip("/")) if path else ""
            fallback = (
                str(auto_name or "").strip()
                or str(window_name or "").strip()
                or proj
                or str(job_name or "").strip()
                or str(profile_name or "").strip()
                or "Shell"
            )
            rec = monitor.by_session.get(str(session_id or ""))
            if rec is not None:
                title = format_tab_title(rec, monitor.cfg, fallback_title=fallback, tick=monitor.tick)
                if title:
                    return title

            # Build directly from reactive user.agent_* references if present
            if agent_id or agent_short or agent_state:
                ag = resolve_agent(str(agent_id or agent_short or "custom"))
                st = resolve_status(str(agent_state or "idle"))
                glyph = str(agent_icon or "") or ag.glyph(monitor.cfg.glyph_mode)
                s_icon = str(agent_state_icon or "") or st.icon(monitor.cfg.glyph_mode, animate=False)
                body_parts: List[str] = []
                if monitor.cfg.title_show_project and proj:
                    body_parts.append(proj[:22])
                else:
                    body_parts.append(ag.short)
                if monitor.cfg.title_show_detail and agent_detail:
                    det = str(agent_detail).strip()
                    max_d = monitor.cfg.title_max_detail_len
                    body_parts.append(det if len(det) <= max_d else det[: max(0, max_d - 1)].rstrip() + "…")
                elif agent_branch:
                    body_parts.append(str(agent_branch)[:20])
                return f"{glyph} {s_icon} " + " · ".join(body_parts)

            return fallback
        except Exception as exc:
            print(f"[agent_mods] title provider error: {exc}", flush=True)
            return str(auto_name or job_name or profile_name or "Shell")

    await agent_title_provider.async_register(
        connection,
        display_name="Agent Status Title",
        unique_identifier="com.local.agent-mods.title-provider",
    )

    # Start the polling loop now that all RPCs, status bars, and title provider are registered.
    asyncio.create_task(poll_loop())


def _self_test() -> int:
    mon = AgentMonitor()
    fleet_b64 = get_png_b64("fleet", 2)
    assert len(fleet_b64) > 50, "Missing fleet 2x PNG icon"
    sample = AgentRecord(agent="claude", state="waiting", project="demo", detail="Run tests")
    assert "Claude" in format_session_bar(sample, mon.cfg)
    assert "demo" in format_tab_title(sample, mon.cfg)
    assert "Agents" in render_fleet_popover([sample], mon.cfg)
    assert _clean_session_title("✳ Fix webhook retries", "claude", "workspace") == "Fix webhook retries"
    assert _clean_session_title("claude", "claude", "workspace") == ""
    assert _clean_session_title("workspace", "claude", "workspace") == ""
    assert "data-session-id" in render_fleet_popover(
        [sample],
        mon.cfg,
        action_url="http://127.0.0.1:9999",
        token="test-token",
    )
    assert 'data-group="repo"' in render_toolbelt_html("http://127.0.0.1:9999", "test-token", mon.cfg)
    assert "Claude Code" in render_session_popover(sample, mon.cfg)
    print("agent_mods.py self-test OK")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        raise SystemExit(_self_test())
    import iterm2

    iterm2.run_forever(main)
