"""Formatters for status bar text, tab titles, badges, Toolbelt, and HTML popovers.

Visual system (Linear / Raycast / Zed inspired):
- Flat neutral luminance steps (#16171A canvas -> #1C1E22 row -> #23262C hover)
- Zero radial gradients, zero neon glows, zero pill/chip soup
- Tabular monospace numerals for jitter-free elapsed timers
- True attention-first hierarchy: error/waiting elevated, working gets a 2px
  calm progress sweep, done/idle visually recede into compact single-line rows
- Upright monochrome bottom-right brand watermarks that reveal full brand tint
  on hover / active selection
"""

from __future__ import annotations

import html
import time
from typing import Dict, List, Optional, Sequence

from .config import Config
from .registry import (
    STATUS_ORDER,
    all_agents,
    all_statuses,
    resolve_agent,
    resolve_status,
)
from .state import AgentRecord, format_duration

try:
    from assets.icon_data import get_png_b64, get_svg, get_watermark_svg
except ImportError:  # pragma: no cover - fallback when loaded from bundle
    try:
        from icon_data import get_png_b64, get_svg, get_watermark_svg  # type: ignore
    except ImportError:
        def get_svg(_agent_id: str) -> str:
            return ""

        def get_watermark_svg(_agent_id: str) -> str:
            return ""

        def get_png_b64(_agent_id: str, scale: int = 2) -> str:
            return ""


def _esc(val: object) -> str:
    return html.escape(str(val or ""), quote=True)


def _agent_glyph(agent_id: str, cfg: Config) -> str:
    override = cfg.agent_overrides.get(agent_id, {})
    if isinstance(override, dict):
        key = f"{cfg.glyph_mode}_glyph"
        if key in override and isinstance(override[key], str):
            return override[key]
    return resolve_agent(agent_id).glyph(cfg.glyph_mode)


def _truncate(text: str, max_len: int) -> str:
    if not text or len(text) <= max_len:
        return text
    return text[: max(0, max_len - 1)].rstrip() + "…"


def _clean_detail(detail: str, title_text: str, ag_id: str, ag_short: str, ag_name: str, exes: Sequence[str]) -> str:
    low = (detail or "").strip().lower()
    if not low:
        return ""
    if low == title_text.strip().lower():
        return ""
    if low in {ag_id.lower(), ag_short.lower(), ag_name.lower(), *(e.lower() for e in exes)}:
        return ""
    return detail.strip()


def _status_word(state_id: str) -> str:
    if state_id == "waiting":
        return "Needs input"
    if state_id == "error":
        return "Failed"
    if state_id == "background":
        return "Background"
    if state_id == "working":
        return "Working"
    if state_id == "done":
        return "Done"
    return "Idle"


def _elapsed_class(state_id: str, elapsed_secs: float) -> str:
    if state_id in ("working", "waiting"):
        if elapsed_secs >= 1800:
            return "elapsed stuck-high"
        if elapsed_secs >= 600:
            return "elapsed stuck-warn"
    return "elapsed"


def format_fleet_bar(
    records: Sequence[AgentRecord],
    cfg: Config,
    tick: int = 0,
    style_override: Optional[str] = None,
) -> str:
    """Format the compact Fleet Status Bar string."""
    style = style_override or cfg.fleet_bar_style
    if not records:
        return "0" if style == "icons" else "no agents"

    sorted_recs = sorted(records, key=lambda r: (resolve_status(r.state).priority, -r.updated_at))

    if style == "agents":
        parts: List[str] = []
        for rec in sorted_recs[:6]:
            ag = _agent_glyph(rec.agent, cfg)
            st = resolve_status(rec.state).icon(cfg.glyph_mode, tick=tick, animate=cfg.animate_spinners)
            parts.append(f"{ag}{st}")
        extra = len(sorted_recs) - 6
        if extra > 0:
            parts.append(f"+{extra}")
        return " ".join(parts)

    counts: Dict[str, int] = {}
    for rec in sorted_recs:
        sid = resolve_status(rec.state).id
        counts[sid] = counts.get(sid, 0) + 1

    if style == "full":
        parts = [f"{len(sorted_recs)}"]
        for sid in STATUS_ORDER:
            n = counts.get(sid, 0)
            if n:
                parts.append(f"{n} {resolve_status(sid).short.lower()}")
        return " · ".join(parts)

    parts = []
    for sid in STATUS_ORDER:
        n = counts.get(sid, 0)
        if n:
            st = resolve_status(sid)
            parts.append(f"{st.icon(cfg.glyph_mode, tick=tick, animate=cfg.animate_spinners)}{n}")
    return " ".join(parts)


def format_session_bar(
    record: Optional[AgentRecord],
    cfg: Config,
    tick: int = 0,
    now: Optional[float] = None,
    show_detail: bool = True,
    show_elapsed: bool = True,
) -> str:
    """Format the Active Agent Status Bar string for the focused session."""
    if not record:
        return "—"
    ag = resolve_agent(record.agent)
    st = resolve_status(record.state)
    glyph = _agent_glyph(ag.id, cfg)
    s_icon = st.icon(cfg.glyph_mode, tick=tick, animate=cfg.animate_spinners)
    parts = [f"{glyph} {ag.short}", f"{s_icon} {st.label}"]
    if show_detail:
        focus = record.tool or record.detail or record.task
        if focus:
            parts.append(_truncate(focus, 26))
    if show_elapsed and record.state in ("working", "waiting", "background", "error"):
        parts.append(format_duration(record.elapsed_seconds(now=now)))
    return " · ".join(parts)


def format_tab_title(
    record: Optional[AgentRecord],
    cfg: Config,
    fallback_title: str = "",
    tick: int = 0,
) -> str:
    """Format the tab title for iTerm2's TitleProviderRPC."""
    if not record:
        return fallback_title
    ag = resolve_agent(record.agent)
    st = resolve_status(record.state)
    glyph = _agent_glyph(ag.id, cfg)
    s_icon = st.icon(cfg.glyph_mode, tick=tick, animate=False)
    head = f"{glyph} {s_icon}"
    body_parts: List[str] = []
    if record.title:
        body_parts.append(_truncate(record.title, 26))
    elif cfg.title_show_project and record.project:
        body_parts.append(_truncate(record.project, 22))
    elif fallback_title:
        body_parts.append(_truncate(fallback_title, 22))
    else:
        body_parts.append(ag.short)
    if cfg.title_show_detail and not record.title:
        detail = record.detail or record.tool
        if detail:
            body_parts.append(_truncate(detail, cfg.title_max_detail_len))
    return f"{head} " + " · ".join(body_parts)


def format_badge(record: Optional[AgentRecord], cfg: Config) -> str:
    """Format compact badge text (top-right corner watermark inside the pane)."""
    if not record:
        return ""
    ag = resolve_agent(record.agent)
    st = resolve_status(record.state)
    glyph = _agent_glyph(ag.id, cfg)
    s_icon = st.icon(cfg.glyph_mode, animate=False)
    return f"{glyph} {ag.short}  {s_icon} {st.short}"


_BASE_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
:root {
  color-scheme: dark;
  --bg: #16171A;
  --surface: #1C1E22;
  --surface-hover: #22252B;
  --surface-active: #252A33;
  --border: rgba(255, 255, 255, 0.065);
  --border-strong: rgba(255, 255, 255, 0.13);
  --text: #EDEFF2;
  --text-secondary: #9BA1AE;
  --text-muted: #686F7D;
}
html, body {
  min-height: 100%;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", system-ui, sans-serif;
  font-size: 12px;
  line-height: 1.38;
  letter-spacing: -0.008em;
  -webkit-font-smoothing: antialiased;
}
body { padding: 10px; }
.mono {
  font-family: "SF Mono", Menlo, ui-monospace, monospace;
}
.tnum {
  font-variant-numeric: tabular-nums;
}

/* Header & controls */
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 8px;
  margin-bottom: 6px;
  border-bottom: 1px solid var(--border);
}
.topbar-left {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.brand-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  letter-spacing: -0.015em;
}
.count-meta {
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.count-meta strong {
  color: #7BB0F9;
  font-weight: 600;
}
.count-meta strong.err {
  color: #F27D7D;
}
.topbar-right {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}
.seg {
  display: inline-flex;
  background: #111215;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 1px;
}
.seg button {
  background: transparent;
  border: none;
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 500;
  padding: 2px 6px;
  border-radius: 4px;
  cursor: pointer;
}
.seg button:hover {
  color: var(--text-secondary);
}
.seg button.active {
  background: #262930;
  color: var(--text);
}
.icon-btn {
  width: 22px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 5px;
  color: var(--text-muted);
  font-size: 11px;
  cursor: pointer;
}
.icon-btn:hover {
  background: var(--surface-hover);
  color: var(--text);
  border-color: var(--border);
}
.search-wrap {
  display: none;
  margin-bottom: 6px;
}
.search-wrap.open { display: block; }
.search-input {
  width: 100%;
  background: #111215;
  color: var(--text);
  border: 1px solid var(--border-strong);
  border-radius: 6px;
  padding: 4px 8px;
  font-size: 11.5px;
  outline: none;
}
.search-input::placeholder { color: var(--text-muted); }
.search-input:focus { border-color: rgba(96, 165, 250, 0.55); }

/* Section headers */
.group-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 10px;
  font-weight: 600;
  color: var(--text-muted);
  padding: 8px 4px 3px;
  letter-spacing: 0.01em;
}
.group-label:first-child { padding-top: 2px; }
.group-count {
  font-weight: 500;
  color: #555B68;
}

/* Rows (attention-first density hierarchy) */
.list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.row {
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: 9px 11px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  min-height: 58px;
  transition: background 0.12s ease, border-color 0.12s ease;
}
.row.clickable { cursor: pointer; }
.row.clickable:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
}
.row.is-current {
  background: var(--surface-active);
  border-color: rgba(255, 255, 255, 0.14);
}
.row.is-selected {
  outline: 1px solid rgba(96, 165, 250, 0.65);
  outline-offset: -1px;
  background: var(--surface-hover);
}
/* Attention rows stand out cleanly */
.row.tier-attention {
  background: var(--surface);
  border-color: var(--attn-border, var(--border-strong));
  margin-bottom: 3px;
}
.row.tier-attention.clickable:hover {
  background: #23262E;
}
/* Working rows sit crisp and flat with a subtle 1.5px sweep along bottom */
.row.tier-working {
  background: rgba(255, 255, 255, 0.025);
  border-color: var(--border);
  margin-bottom: 2px;
}
/* Quiet rows (done / idle) stay compact while still showing their icon mark */
.row.tier-quiet {
  min-height: 40px;
  padding: 6px 11px;
}
.row.tier-quiet .row-title {
  color: var(--text-secondary);
  font-weight: 500;
}
.row.tier-quiet .row-meta {
  display: none;
}
.row.tier-quiet:hover .row-title {
  color: var(--text);
}

/* 1.5px calm progress sweep for working sessions */
@keyframes sweep {
  0% { transform: translateX(-100%); }
  100% { transform: translateX(350%); }
}
.progress-rail {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 1.5px;
  background: rgba(255, 255, 255, 0.04);
  overflow: hidden;
  pointer-events: none;
  z-index: 2;
}
.progress-bar {
  width: 30%;
  height: 100%;
  background: var(--status-color, #D99B38);
  opacity: 0.78;
  animation: sweep 2.4s cubic-bezier(0.4, 0, 0.2, 1) infinite;
}

/* Contained ambient brand halo behind the bottom-right icon mark */
.icon-halo {
  position: absolute;
  right: -24px;
  bottom: -28px;
  width: 120px;
  height: 120px;
  border-radius: 50%;
  background: radial-gradient(circle, var(--agent-color, #64748B) 0%, transparent 68%);
  opacity: 0.24;
  filter: blur(12px);
  pointer-events: none;
  z-index: 0;
  transition: opacity 0.18s ease, transform 0.2s ease;
}
.row.tier-quiet .icon-halo {
  width: 82px;
  height: 82px;
  right: -18px;
  bottom: -22px;
  opacity: 0.16;
}
.row:hover .icon-halo,
.row.is-current .icon-halo {
  opacity: 0.42;
  transform: scale(1.08);
}

/* Full-color brand mark peeking from bottom-right with subtle halo glow */
.watermark {
  position: absolute;
  right: -8px;
  bottom: -12px;
  width: 78px;
  height: 78px;
  opacity: 0.36;
  filter: drop-shadow(0 0 12px var(--agent-color, transparent));
  pointer-events: none;
  z-index: 0;
  transition: opacity 0.18s ease, transform 0.2s ease, filter 0.18s ease;
}
.row.tier-quiet .watermark {
  width: 48px;
  height: 48px;
  right: -5px;
  bottom: -8px;
  opacity: 0.24;
}
.row:hover .watermark,
.row.is-current .watermark {
  opacity: 0.56;
  transform: scale(1.05);
  filter: drop-shadow(0 0 16px var(--agent-color, transparent));
}
.watermark svg {
  width: 100%;
  height: 100%;
  display: block;
}

.row-inner {
  position: relative;
  z-index: 1;
  padding-right: 52px;
}
.row-top {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.status-dot {
  width: 6.5px;
  height: 6.5px;
  border-radius: 50%;
  flex-shrink: 0;
  background: var(--status-color, #64748B);
  box-shadow: 0 0 7px var(--status-color, transparent);
}
.row.tier-quiet .status-dot {
  width: 5.5px;
  height: 5.5px;
  opacity: 0.78;
  box-shadow: 0 0 4px var(--status-color, transparent);
}
.row-title {
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text);
  letter-spacing: -0.012em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.row-right {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
}
.elapsed {
  font-size: 10.5px;
  color: var(--text-muted);
  white-space: nowrap;
}
.elapsed.stuck-warn { color: #E2A856; font-weight: 500; }
.elapsed.stuck-high { color: #E57A73; font-weight: 600; }
.kbd {
  display: none;
  font-family: "SF Mono", Menlo, ui-monospace, monospace;
  font-size: 9.5px;
  color: var(--text-secondary);
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 3px;
  padding: 0 4px;
  line-height: 14px;
}
.row:hover .kbd,
.row.is-selected .kbd {
  display: inline-block;
}
.row:hover .elapsed.hide-on-hover {
  display: none;
}
.dismiss-btn {
  display: none;
  background: transparent;
  border: none;
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1;
  padding: 0 3px;
  border-radius: 3px;
  cursor: pointer;
}
.row:hover .dismiss-btn { display: inline-block; }
.dismiss-btn:hover {
  background: rgba(239, 68, 68, 0.18);
  color: #FCA5A5;
}
.row-meta {
  margin-top: 2px;
  padding-left: 13px;
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.meta-status {
  font-weight: 500;
}
.meta-status.attn { color: var(--status-text, #93C5FD); }
.meta-status.run { color: var(--text-secondary); }
.meta-sep {
  color: #454B57;
  padding: 0 3px;
}
.quiet-tag {
  font-size: 10.5px;
  color: var(--text-muted);
  flex-shrink: 0;
}
.row:hover .quiet-tag { display: none; }

/* Empty state */
.empty {
  padding: 26px 12px;
  text-align: center;
  color: var(--text-muted);
  font-size: 11.5px;
  border: 1px dashed var(--border);
  border-radius: 8px;
  margin-top: 6px;
}
.empty strong {
  display: block;
  color: var(--text-secondary);
  font-weight: 500;
  margin-bottom: 3px;
}

/* Bottom keybind hint strip */
.keybar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 10px;
  padding-top: 7px;
  border-top: 1px solid var(--border);
  font-size: 10px;
  color: var(--text-muted);
}
.keybar-hints {
  display: flex;
  align-items: center;
  gap: 8px;
  overflow: hidden;
  white-space: nowrap;
}
.keybar kbd {
  font-family: "SF Mono", Menlo, ui-monospace, monospace;
  font-size: 9.5px;
  color: var(--text-secondary);
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid var(--border);
  border-radius: 3px;
  padding: 0 3px;
  margin-right: 2px;
}

/* Session detail popover extras */
.detail-kv {
  margin-top: 8px;
  border-top: 1px solid var(--border);
  padding-top: 6px;
}
.kv-row {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  padding: 3px 2px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.035);
  font-size: 11px;
}
.kv-key { color: var(--text-muted); flex-shrink: 0; }
.kv-val {
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.timeline {
  margin-top: 8px;
  padding-top: 6px;
  border-top: 1px solid var(--border);
}
.event-row {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 11px;
  padding: 2.5px 2px;
  color: var(--text-secondary);
}
.event-time { width: 38px; flex-shrink: 0; color: var(--text-muted); }
.event-msg { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* Gallery grid */
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 6px;
}
.agent-tile {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 7px;
  padding: 8px 10px;
  display: flex;
  align-items: center;
  gap: 9px;
}
"""

_CSP_META = (
    "<meta http-equiv=\"Content-Security-Policy\" "
    "content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:;\">"
)


def _row_tier(state_id: str) -> str:
    if state_id in ("error", "waiting"):
        return "attention"
    if state_id in ("working", "background"):
        return "working"
    return "quiet"


def _render_card(
    rec: AgentRecord,
    cfg: Config,
    *,
    is_current: bool = False,
    now: Optional[float] = None,
    tab_label: str = "",
    clickable: bool = False,
    shortcut_num: Optional[int] = None,
) -> str:
    ag = resolve_agent(rec.agent)
    st = resolve_status(rec.state)
    watermark = get_watermark_svg(ag.id)
    elapsed_secs = rec.elapsed_seconds(now=now)
    elapsed = format_duration(elapsed_secs)
    tier = _row_tier(st.id)
    title_text = rec.title or rec.task or rec.project or ag.name
    detail = _clean_detail(
        rec.detail or rec.task,
        title_text,
        ag.id,
        ag.short,
        ag.name,
        ag.executables,
    )

    classes = ["row", f"tier-{tier}"]
    if is_current:
        classes.append("is-current")
    if clickable and rec.session_id:
        classes.append("clickable")
    data_attr = (
        f' data-session-id="{_esc(rec.session_id)}" role="button" tabindex="0"'
        if (clickable and rec.session_id)
        else ""
    )

    style_vars = f"--status-color:{st.dot_color};--status-text:{st.text_color};--agent-color:{ag.color}"
    if st.id == "error":
        style_vars += ";--attn-border:rgba(239,68,68,0.34)"
    elif st.id == "waiting":
        style_vars += ";--attn-border:rgba(59,130,246,0.34)"

    meta_parts: List[str] = []
    status_cls = "meta-status attn" if tier == "attention" else "meta-status run"
    meta_parts.append(f'<span class="{status_cls}">{_esc(_status_word(st.id))}</span>')
    if detail:
        meta_parts.append(_esc(detail))
    elif rec.tool:
        meta_parts.append(_esc(rec.tool))
    if rec.project and rec.project.lower() != title_text.lower():
        meta_parts.append(_esc(rec.project))
    if rec.branch:
        meta_parts.append(f'<span class="mono">{_esc(rec.branch)}</span>')
    if rec.subagents > 0:
        meta_parts.append(f"{rec.subagents} sub")
    if tab_label:
        meta_parts.append(_esc(tab_label))
    meta_html = '<span class="meta-sep">·</span>'.join(meta_parts)

    el_cls = _elapsed_class(st.id, elapsed_secs)
    hide_cls = f"{el_cls} hide-on-hover" if (clickable and shortcut_num is not None) else el_cls
    kbd_html = f'<span class="kbd">{shortcut_num}</span>' if (clickable and shortcut_num is not None) else ""
    quiet_tag_html = f'<span class="quiet-tag">{_esc(ag.short)}</span>' if tier == "quiet" else ""
    progress_html = (
        '<div class="progress-rail"><div class="progress-bar"></div></div>'
        if st.id == "working"
        else ""
    )

    return (
        f'<div class="{" ".join(classes)}" style="{style_vars}"{data_attr}>'
        '<div class="icon-halo" aria-hidden="true"></div>'
        f'<div class="watermark" aria-hidden="true">{watermark}</div>'
        f'{progress_html}'
        '<div class="row-inner">'
        '<div class="row-top">'
        '<span class="status-dot"></span>'
        f'<span class="row-title">{_esc(title_text)}</span>'
        '<span class="row-right">'
        f'{quiet_tag_html}'
        f'<span class="{hide_cls} tnum">{_esc(elapsed)}</span>'
        f'{kbd_html}'
        '</span>'
        '</div>'
        f'<div class="row-meta">{meta_html}</div>'
        '</div>'
        '</div>'
    )


def render_fleet_popover(
    records: Sequence[AgentRecord],
    cfg: Config,
    *,
    current_session_id: str = "",
    tab_labels: Optional[Dict[str, str]] = None,
    now: Optional[float] = None,
    action_url: str = "",
    token: str = "",
) -> str:
    """Render the restrained dark-mode Fleet popover with clickable rows."""
    ref_now = now if now is not None else time.time()
    sorted_recs = sorted(records, key=lambda r: (resolve_status(r.state).priority, -r.updated_at))
    labels = tab_labels or {}
    clickable = bool(action_url and token)

    err_n = sum(1 for r in sorted_recs if r.state == "error")
    wait_n = sum(1 for r in sorted_recs if r.state == "waiting")
    meta_bits = [f"{len(sorted_recs)}"]
    if err_n:
        meta_bits.append(f'<strong class="err">{err_n} failed</strong>')
    if wait_n:
        meta_bits.append(f'<strong>{wait_n} waiting</strong>')
    count_html = " · ".join(meta_bits)

    if not sorted_recs:
        body_html = (
            '<div class="empty">'
            '<strong>No active agents</strong>'
            'Start Claude, Codex, AGY, Gemini, Cursor, or Qwen in any tab.'
            '</div>'
        )
    else:
        groups = [
            ("Needs you", [r for r in sorted_recs if _row_tier(r.state) == "attention"]),
            ("Running", [r for r in sorted_recs if _row_tier(r.state) == "working"]),
            ("Quiet", [r for r in sorted_recs if _row_tier(r.state) == "quiet"]),
        ]
        sections: List[str] = []
        idx = 0
        for label, group in groups:
            if not group:
                continue
            sections.append(
                f'<div class="group-label"><span>{_esc(label)}</span>'
                f'<span class="group-count tnum">{len(group)}</span></div><div class="list">'
            )
            for r in group:
                idx += 1
                sections.append(
                    _render_card(
                        r,
                        cfg,
                        is_current=bool(current_session_id and r.session_id == current_session_id),
                        now=ref_now,
                        tab_label=labels.get(r.session_id, ""),
                        clickable=clickable,
                        shortcut_num=idx if idx <= 9 else None,
                    )
                )
            sections.append("</div>")
        body_html = "".join(sections)

    if clickable:
        safe_url = _esc(action_url.rstrip("/"))
        csp = (
            '<meta http-equiv="Content-Security-Policy" '
            f'content="default-src \'none\'; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'; '
            f'img-src data:; connect-src {safe_url};">'
        )
        script = (
            "<script>(function(){"
            f"const BASE={action_url.rstrip('/')!r};"
            f"const TOKEN={token!r};"
            "function jump(sid){if(!sid)return;"
            "fetch(BASE+'/api/activate',{method:'POST',"
            "headers:{'Content-Type':'application/json','X-Agent-Mods-Token':TOKEN},"
            "body:JSON.stringify({session_id:sid})}).catch(function(){});}"
            "document.addEventListener('click',function(e){"
            "const r=e.target.closest('[data-session-id]');if(r)jump(r.getAttribute('data-session-id'));});"
            "document.addEventListener('keydown',function(e){"
            "if(e.key>='1'&&e.key<='9'){"
            "const rows=document.querySelectorAll('[data-session-id]');"
            "const t=rows[Number(e.key)-1];if(t)jump(t.getAttribute('data-session-id'));}"
            "else if(e.key==='Enter'||e.key===' '){"
            "const r=e.target.closest('[data-session-id]');"
            "if(r){e.preventDefault();jump(r.getAttribute('data-session-id'));}}"
            "});})();</script>"
        )
    else:
        csp = _CSP_META
        script = ""

    updated = time.strftime("%H:%M", time.localtime(ref_now))
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"{csp}<style>{_BASE_CSS}</style></head><body>"
        '<div class="topbar">'
        '<div class="topbar-left">'
        '<span class="brand-title">Agents</span>'
        f'<span class="count-meta tnum">{count_html}</span>'
        '</div>'
        f'<span class="count-meta mono tnum">{_esc(updated)}</span>'
        '</div>'
        f'{body_html}'
        '<div class="keybar">'
        '<div class="keybar-hints">'
        '<span><kbd>↵</kbd>jump</span>'
        '<span><kbd>1–9</kbd>switch</span>'
        '</div>'
        f'<span>{_esc(cfg.glyph_mode)}</span>'
        f'</div>{script}</body></html>'
    )


def render_toolbelt_html(base_url: str, token: str, cfg: Optional[Config] = None) -> str:
    """Render the persistent, keyboard-first, Linear/Raycast-style Agent Fleet Toolbelt."""
    del cfg  # Reserved for future display preferences
    csp = (
        "<meta http-equiv=\"Content-Security-Policy\" "
        "content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
        "img-src data:; connect-src 'self';\">"
    )
    js = f"""
(function() {{
  const BASE = {base_url.rstrip('/')!r};
  const TOKEN = {token!r};
  let groupMode = "urgency"; // "urgency" | "repo"
  let query = "";
  let rawItems = [];
  let visibleIds = [];
  let selectedIdx = -1;

  function esc(s) {{
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }}

  function tierOf(state) {{
    if (state === "error" || state === "waiting") return "attention";
    if (state === "working" || state === "background") return "working";
    return "quiet";
  }}

  function statusWord(state) {{
    if (state === "waiting") return "Needs input";
    if (state === "error") return "Failed";
    if (state === "background") return "Background";
    if (state === "working") return "Working";
    if (state === "done") return "Done";
    return "Idle";
  }}

  function cleanDetail(item, titleText) {{
    const d = String(item.detail || "").trim();
    if (!d) return "";
    const low = d.toLowerCase();
    if (low === titleText.trim().toLowerCase()) return "";
    const ag = String(item.agent || "").toLowerCase();
    const sh = String(item.agent_short || "").toLowerCase();
    if (low === ag || low === sh || low === "agy" || low === "codex" || low === "claude" || low === "gemini") return "";
    return d;
  }}

  async function postAction(path, sessionId) {{
    try {{
      await fetch(BASE + path, {{
        method: "POST",
        headers: {{
          "Content-Type": "application/json",
          "X-Agent-Mods-Token": TOKEN
        }},
        body: JSON.stringify({{ session_id: sessionId }})
      }});
      if (path === "/api/clear") refresh();
    }} catch (_e) {{}}
  }}

  function matchesQuery(item) {{
    if (!query) return true;
    const hay = [
      item.title, item.project, item.branch, item.agent_name,
      item.agent_short, item.detail, item.tool, item.state_label
    ].join(" ").toLowerCase();
    return hay.indexOf(query) !== -1;
  }}

  function renderRow(item, flatIdx) {{
    const tier = tierOf(item.state);
    const titleText = item.title || item.project || item.agent_name || item.agent_short;
    const detail = cleanDetail(item, titleText);
    const cls = ["row", "clickable", "tier-" + tier];
    if (item.is_current) cls.push("is-current");
    if (flatIdx === selectedIdx) cls.push("is-selected");

    let styleVars = "--status-color:" + esc(item.dot_color) + ";--status-text:" + esc(item.text_color) + ";--agent-color:" + esc(item.agent_color || item.dot_color);
    if (item.state === "error") styleVars += ";--attn-border:rgba(239,68,68,0.34)";
    else if (item.state === "waiting") styleVars += ";--attn-border:rgba(59,130,246,0.34)";

    const meta = [];
    meta.push('<span class="meta-status ' + (tier === "attention" ? "attn" : "run") + '">' + esc(statusWord(item.state)) + '</span>');
    if (detail) meta.push(esc(detail));
    else if (item.tool) meta.push(esc(item.tool));
    if (groupMode !== "repo" && item.project && item.project.toLowerCase() !== titleText.toLowerCase()) {{
      meta.push(esc(item.project));
    }}
    if (item.branch) meta.push('<span class="mono">' + esc(item.branch) + '</span>');
    if (item.subagents > 0) meta.push(esc(item.subagents) + " sub");
    if (item.tab_label) meta.push(esc(item.tab_label));

    const secs = Number(item.elapsed_secs || 0);
    let elCls = "elapsed tnum";
    if (item.state === "working" || item.state === "waiting") {{
      if (secs >= 1800) elCls += " stuck-high";
      else if (secs >= 600) elCls += " stuck-warn";
    }}
    const num = flatIdx < 9 ? flatIdx + 1 : null;
    if (num !== null) elCls += " hide-on-hover";
    const kbd = num !== null ? '<span class="kbd">' + num + '</span>' : "";
    const quietTag = tier === "quiet" ? '<span class="quiet-tag">' + esc(item.agent_short) + '</span>' : "";
    const dismiss = item.source !== "process"
      ? '<button class="dismiss-btn" type="button" title="Clear" data-clear-id="' + esc(item.session_id) + '">×</button>'
      : "";
    const progress = item.state === "working"
      ? '<div class="progress-rail"><div class="progress-bar"></div></div>'
      : "";

    return (
      '<div class="' + cls.join(" ") + '" style="' + styleVars + '" ' +
      'data-session-id="' + esc(item.session_id) + '" data-flat-idx="' + flatIdx + '" role="button" tabindex="-1">' +
      '<div class="icon-halo" aria-hidden="true"></div>' +
      '<div class="watermark" aria-hidden="true">' + (item.watermark_svg || "") + '</div>' +
      progress +
      '<div class="row-inner">' +
      '<div class="row-top">' +
      '<span class="status-dot"></span>' +
      '<span class="row-title">' + esc(titleText) + '</span>' +
      '<span class="row-right">' +
      quietTag +
      '<span class="' + elCls + '">' + esc(item.elapsed) + '</span>' +
      kbd + dismiss +
      '</span>' +
      '</div>' +
      '<div class="row-meta">' + meta.join('<span class="meta-sep">·</span>') + '</div>' +
      '</div>' +
      '</div>'
    );
  }}

  function render() {{
    const countEl = document.getElementById("count-meta");
    const errN = rawItems.filter(function(x) {{ return x.state === "error"; }}).length;
    const waitN = rawItems.filter(function(x) {{ return x.state === "waiting"; }}).length;
    if (countEl) {{
      const bits = [String(rawItems.length)];
      if (errN) bits.push('<strong class="err">' + errN + ' failed</strong>');
      if (waitN) bits.push('<strong>' + waitN + ' waiting</strong>');
      countEl.innerHTML = bits.join(" · ");
    }}

    const filtered = rawItems.filter(matchesQuery);
    const wrap = document.getElementById("rows");
    if (!wrap) return;

    visibleIds = [];
    if (!filtered.length) {{
      selectedIdx = -1;
      wrap.innerHTML = (
        '<div class="empty">' +
        '<strong>' + (rawItems.length ? "No matching agents" : "No active agents") + '</strong>' +
        (rawItems.length ? "Press Esc to clear the filter." : "Start Claude, Codex, AGY, Gemini, Cursor, or Qwen in any tab.") +
        '</div>'
      );
      return;
    }}

    let groups = [];
    if (groupMode === "repo") {{
      const byRepo = new Map();
      for (const item of filtered) {{
        const key = item.project || "other";
        if (!byRepo.has(key)) byRepo.set(key, []);
        byRepo.get(key).push(item);
      }}
      groups = Array.from(byRepo.entries()).sort(function(a, b) {{
        const pa = tierOf(a[1][0].state) === "attention" ? 0 : (tierOf(a[1][0].state) === "working" ? 1 : 2);
        const pb = tierOf(b[1][0].state) === "attention" ? 0 : (tierOf(b[1][0].state) === "working" ? 1 : 2);
        return pa !== pb ? pa - pb : a[0].localeCompare(b[0]);
      }});
    }} else {{
      groups = [
        ["Needs you", filtered.filter(function(x) {{ return tierOf(x.state) === "attention"; }})],
        ["Running", filtered.filter(function(x) {{ return tierOf(x.state) === "working"; }})],
        ["Quiet", filtered.filter(function(x) {{ return tierOf(x.state) === "quiet"; }})]
      ].filter(function(g) {{ return g[1].length > 0; }});
    }}

    let html = "";
    let idx = 0;
    for (const pair of groups) {{
      const label = pair[0], list = pair[1];
      html += '<div class="group-label"><span>' + esc(label) + '</span><span class="group-count tnum">' + list.length + '</span></div>';
      html += '<div class="list">';
      for (const item of list) {{
        visibleIds.push(item.session_id);
        html += renderRow(item, idx);
        idx++;
      }}
      html += '</div>';
    }}
    if (selectedIdx >= visibleIds.length) selectedIdx = visibleIds.length - 1;
    wrap.innerHTML = html;
  }}

  function setGroupMode(mode) {{
    groupMode = mode;
    document.querySelectorAll("[data-group]").forEach(function(b) {{
      b.classList.toggle("active", b.getAttribute("data-group") === mode);
    }});
    render();
  }}

  function toggleSearch(open) {{
    const sw = document.getElementById("search-wrap");
    const inp = document.getElementById("search-input");
    if (!sw || !inp) return;
    if (open) {{
      sw.classList.add("open");
      inp.focus();
    }} else {{
      sw.classList.remove("open");
      inp.value = "";
      query = "";
      inp.blur();
      render();
    }}
  }}

  async function refresh() {{
    try {{
      const res = await fetch(BASE + "/api/state?token=" + encodeURIComponent(TOKEN), {{ cache: "no-store" }});
      if (!res.ok) return;
      const data = await res.json();
      rawItems = data.items || [];
      render();
    }} catch (_e) {{}}
  }}

  document.addEventListener("click", function(e) {{
    const clearBtn = e.target.closest("[data-clear-id]");
    if (clearBtn) {{
      e.stopPropagation();
      postAction("/api/clear", clearBtn.getAttribute("data-clear-id"));
      return;
    }}
    const grpBtn = e.target.closest("[data-group]");
    if (grpBtn) {{
      setGroupMode(grpBtn.getAttribute("data-group"));
      return;
    }}
    if (e.target.closest("#search-toggle")) {{
      const sw = document.getElementById("search-wrap");
      toggleSearch(!(sw && sw.classList.contains("open")));
      return;
    }}
    const row = e.target.closest("[data-session-id]");
    if (row) {{
      selectedIdx = Number(row.getAttribute("data-flat-idx"));
      postAction("/api/activate", row.getAttribute("data-session-id"));
      render();
    }}
  }});

  document.addEventListener("input", function(e) {{
    if (e.target && e.target.id === "search-input") {{
      query = e.target.value.trim().toLowerCase();
      selectedIdx = query ? 0 : -1;
      render();
    }}
  }});

  document.addEventListener("keydown", function(e) {{
    const inInput = document.activeElement && document.activeElement.id === "search-input";
    if (e.key === "Escape") {{
      toggleSearch(false);
      selectedIdx = -1;
      render();
      return;
    }}
    if (e.key === "ArrowDown" || (!inInput && e.key === "j")) {{
      if (visibleIds.length) {{
        e.preventDefault();
        selectedIdx = (selectedIdx + 1) % visibleIds.length;
        render();
      }}
      return;
    }}
    if (e.key === "ArrowUp" || (!inInput && e.key === "k")) {{
      if (visibleIds.length) {{
        e.preventDefault();
        selectedIdx = selectedIdx <= 0 ? visibleIds.length - 1 : selectedIdx - 1;
        render();
      }}
      return;
    }}
    if (e.key === "Enter" && selectedIdx >= 0 && selectedIdx < visibleIds.length) {{
      e.preventDefault();
      postAction("/api/activate", visibleIds[selectedIdx]);
      return;
    }}
    if (inInput) return;
    if (e.key === "/") {{
      e.preventDefault();
      toggleSearch(true);
      return;
    }}
    if (e.key === "g") {{
      setGroupMode(groupMode === "urgency" ? "repo" : "urgency");
      return;
    }}
    if (e.key === "x" && selectedIdx >= 0 && selectedIdx < visibleIds.length) {{
      postAction("/api/clear", visibleIds[selectedIdx]);
      return;
    }}
    if (e.key >= "1" && e.key <= "9") {{
      const idx = Number(e.key) - 1;
      if (idx < visibleIds.length) {{
        postAction("/api/activate", visibleIds[idx]);
      }}
    }}
  }});

  refresh();
  setInterval(refresh, 1200);
}})();
"""
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"{csp}<title>Agents</title>"
        f"<style>{_BASE_CSS}</style></head><body>"
        '<div class="topbar">'
        '<div class="topbar-left">'
        '<span class="brand-title">Agents</span>'
        '<span id="count-meta" class="count-meta tnum">0</span>'
        '</div>'
        '<div class="topbar-right">'
        '<div class="seg" role="group" aria-label="Group by">'
        '<button type="button" class="active" data-group="urgency">Status</button>'
        '<button type="button" data-group="repo">Repo</button>'
        '</div>'
        '<button id="search-toggle" class="icon-btn" type="button" title="Filter (/)">/</button>'
        '</div>'
        '</div>'
        '<div id="search-wrap" class="search-wrap">'
        '<input id="search-input" class="search-input" type="text" placeholder="Filter by title, repo, branch, tool…" autocomplete="off">'
        '</div>'
        '<div id="rows"><div class="empty"><strong>Loading…</strong></div></div>'
        '<div class="keybar">'
        '<div class="keybar-hints">'
        '<span><kbd>↵</kbd>jump</span>'
        '<span><kbd>1–9</kbd>switch</span>'
        '<span><kbd>/</kbd>filter</span>'
        '<span><kbd>g</kbd>group</span>'
        '</div>'
        '</div>'
        f'<script>{js}</script></body></html>'
    )


def render_session_popover(
    record: Optional[AgentRecord],
    cfg: Config,
    *,
    now: Optional[float] = None,
) -> str:
    """Render the detailed session card popover for the focused tab."""
    ref_now = now if now is not None else time.time()
    if not record:
        return (
            "<!doctype html><html><head><meta charset=\"utf-8\">"
            f"{_CSP_META}<style>{_BASE_CSS}</style></head><body>"
            '<div class="topbar"><span class="brand-title">Active Agent</span></div>'
            '<div class="empty"><strong>No agent in this session</strong></div>'
            '</body></html>'
        )

    ag = resolve_agent(record.agent)
    st = resolve_status(record.state)
    row_html = _render_card(record, cfg, is_current=True, now=ref_now)

    meta_rows = []
    for label, val in (
        ("Directory", record.cwd),
        ("Branch", record.branch),
        ("Model", record.model),
        ("Task", record.task),
        ("TTY", record.tty),
        ("Source", record.source),
        ("PID", str(record.pid) if record.pid else ""),
    ):
        if val:
            meta_rows.append(
                '<div class="kv-row">'
                f'<span class="kv-key">{_esc(label)}</span>'
                f'<span class="kv-val mono">{_esc(val)}</span></div>'
            )

    hist_rows = []
    for item in reversed(record.history[-6:]):
        ev_st = resolve_status(str(item.get("state", "idle")))
        ts = float(item.get("ts") or ref_now)
        ts_str = time.strftime("%H:%M", time.localtime(ts))
        ev_txt = item.get("detail") or item.get("tool") or item.get("event") or ev_st.label
        hist_rows.append(
            '<div class="event-row">'
            f'<span class="event-time mono tnum">{_esc(ts_str)}</span>'
            f'<span class="status-dot" style="--status-color:{ev_st.dot_color}"></span>'
            f'<span class="event-msg">{_esc(ev_txt)}</span>'
            '</div>'
        )

    timeline_html = (
        '<div class="timeline">'
        '<div class="group-label" style="padding-top:0"><span>Activity</span></div>'
        f'{"".join(hist_rows)}</div>'
        if hist_rows
        else ""
    )

    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"{_CSP_META}<style>{_BASE_CSS}</style></head><body>"
        '<div class="topbar">'
        f'<div class="topbar-left"><span class="brand-title">{_esc(ag.name)}</span>'
        f'<span class="count-meta" style="color:{st.text_color}">{_esc(_status_word(st.id))}</span></div>'
        '</div>'
        f'<div class="list">{row_html}</div>'
        f'<div class="detail-kv">{"".join(meta_rows)}</div>'
        f'{timeline_html}'
        '</body></html>'
    )


def render_gallery_html(cfg: Optional[Config] = None) -> str:
    """Render a standalone HTML visual gallery showing icons, states, and the Toolbelt list."""
    eff_cfg = cfg or Config()
    now = time.time()
    sample_records = [
        AgentRecord(
            agent="claude",
            state="waiting",
            session_id="demo-1",
            project="backend-api",
            title="Fix webhook retry backoff",
            branch="feat/webhook-retries",
            model="claude-opus-4",
            tool="Bash",
            detail="Approve pytest run on migrations?",
            subagents=2,
            state_changed_at=now - 74,
            updated_at=now - 2,
        ),
        AgentRecord(
            agent="codex",
            state="working",
            session_id="demo-2",
            project="web-app",
            title="Refactor StatusBanner states",
            branch="feat/status-banner",
            model="gpt-5-codex",
            tool="Edit",
            detail="Updating StatusBanner.tsx",
            state_changed_at=now - 195,
            updated_at=now - 1,
        ),
        AgentRecord(
            agent="cursor",
            state="error",
            session_id="demo-5",
            project="api-contracts",
            title="OpenAPI v2 schema check",
            branch="chore/openapi",
            detail="Validation failed on /v2/runs",
            state_changed_at=now - 18,
            updated_at=now - 3,
        ),
        AgentRecord(
            agent="gemini",
            state="working",
            session_id="demo-4",
            project="docs",
            title="Audit API reference prose",
            branch="main",
            tool="Search",
            detail="Indexing endpoint descriptions",
            state_changed_at=now - 860,
            updated_at=now - 6,
        ),
        AgentRecord(
            agent="antigravity",
            state="done",
            session_id="demo-3",
            project="iterm2-agent-mods",
            title="Linear-style Toolbelt redesign",
            branch="main",
            detail="All tests green",
            state_changed_at=now - 28,
            updated_at=now - 4,
        ),
        AgentRecord(
            agent="qwen",
            state="idle",
            session_id="demo-6",
            project="scratch",
            branch="main",
            source="process",
            state_changed_at=now - 900,
            updated_at=now - 20,
        ),
    ]
    sample_records.sort(key=lambda r: (resolve_status(r.state).priority, -r.updated_at))

    agent_tiles: List[str] = []
    for ag in all_agents():
        b64 = get_png_b64(ag.id, 2)
        png_img = (
            f'<img src="data:image/png;base64,{b64}" width="22" height="23" '
            f'style="border-radius:4px" alt="{_esc(ag.name)}">'
            if b64
            else get_svg(ag.id)
        )
        agent_tiles.append(
            '<div class="agent-tile">'
            f'{png_img}'
            '<div style="min-width:0">'
            f'<div style="font-weight:600;color:var(--text)">{_esc(ag.name)}</div>'
            f'<div class="mono" style="font-size:10.5px;color:var(--text-muted)">'
            f'{_esc(ag.unicode_glyph)}  {_esc(ag.ascii_glyph)}  {_esc(ag.color)}</div>'
            '</div></div>'
        )

    state_tiles: List[str] = []
    for st in all_statuses():
        state_tiles.append(
            '<div class="agent-tile">'
            f'<span class="status-dot" style="--status-color:{st.dot_color}"></span>'
            f'<span style="font-weight:600;color:var(--text)">{_esc(_status_word(st.id))}</span>'
            f'<span class="mono" style="margin-left:auto;font-size:10.5px;color:var(--text-muted)">{_esc(st.dot_color)}</span>'
            '</div>'
        )

    rows_html = []
    for i, r in enumerate(sample_records):
        rows_html.append(
            _render_card(
                r,
                eff_cfg,
                is_current=(r.session_id == "demo-2"),
                now=now,
                tab_label=f"T{i + 1}",
                clickable=True,
                shortcut_num=i + 1,
            )
        )

    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"{_CSP_META}<title>iTerm2 Agent Mods</title>"
        f"<style>{_BASE_CSS} body{{max-width:860px;margin:0 auto;padding:24px}}"
        ".preview-frame{max-width:340px;background:#16171A;border:1px solid rgba(255,255,255,0.08);"
        "border-radius:10px;padding:10px}</style></head><body>"
        '<div class="topbar" style="margin-bottom:16px">'
        '<div class="topbar-left"><span class="brand-title" style="font-size:15px">iTerm2 Agent Mods</span>'
        f'<span class="count-meta mono">Fleet bar: {_esc(format_fleet_bar(sample_records, eff_cfg))}</span></div>'
        '</div>'
        '<div class="group-label"><span>Toolbelt Sidebar Preview (hover rows to reveal brand tint &amp; keycap)</span></div>'
        f'<div class="preview-frame">'
        '<div class="topbar"><div class="topbar-left"><span class="brand-title">Agents</span>'
        '<span class="count-meta tnum">6 · <strong class="err">1 failed</strong> · <strong>1 waiting</strong></span></div>'
        '<div class="topbar-right"><div class="seg"><button class="active">Status</button><button>Repo</button></div>'
        '<button class="icon-btn">/</button></div></div>'
        f'<div class="list">{"".join(rows_html)}</div>'
        '<div class="keybar"><div class="keybar-hints">'
        '<span><kbd>↵</kbd>jump</span><span><kbd>1–9</kbd>switch</span><span><kbd>/</kbd>filter</span><span><kbd>g</kbd>group</span>'
        '</div></div></div>'
        '<div class="group-label" style="margin-top:20px"><span>Agents</span></div>'
        f'<div class="grid">{"".join(agent_tiles)}</div>'
        '<div class="group-label" style="margin-top:16px"><span>Statuses</span></div>'
        f'<div class="grid">{"".join(state_tiles)}</div>'
        '</body></html>'
    )
