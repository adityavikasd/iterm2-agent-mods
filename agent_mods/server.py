"""Zero-dependency loopback HTTP server for the clickable Agent Fleet Toolbelt & popover.

Binds strictly to 127.0.0.1 on an ephemeral port (0) and protects all routes with
a per-process CSPRNG token plus Host header verification.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from .config import Config
from .registry import resolve_agent, resolve_status
from .state import AgentRecord, format_duration

try:
    from assets.icon_data import get_svg, get_watermark_svg
except ImportError:  # pragma: no cover
    try:
        from icon_data import get_svg, get_watermark_svg  # type: ignore
    except ImportError:
        def get_svg(_agent_id: str) -> str:
            return ""

        def get_watermark_svg(_agent_id: str) -> str:
            return ""


MAX_REQUEST_BYTES = 16384


def serialize_fleet_snapshot(
    records: list[AgentRecord],
    cfg: Config,
    *,
    current_session_id: str = "",
    tab_labels: Optional[Dict[str, str]] = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Serialize active agent records for the live Toolbelt WebView."""
    ref_now = now if now is not None else time.time()
    labels = tab_labels or {}
    sorted_recs = sorted(records, key=lambda r: (resolve_status(r.state).priority, -r.updated_at))

    counts: Dict[str, int] = {}
    items = []
    for rec in sorted_recs:
        ag = resolve_agent(rec.agent)
        st = resolve_status(rec.state)
        counts[st.id] = counts.get(st.id, 0) + 1
        elapsed_secs = int(rec.elapsed_seconds(now=ref_now))
        items.append(
            {
                "session_id": rec.session_id,
                "agent": ag.id,
                "agent_name": ag.name,
                "agent_short": ag.short,
                "agent_color": ag.color,
                "agent_accent": ag.accent,
                "agent_glyph": ag.glyph(cfg.glyph_mode),
                "svg": get_svg(ag.id),
                "watermark_svg": get_watermark_svg(ag.id),
                "state": st.id,
                "state_label": st.label,
                "state_icon": st.icon(cfg.glyph_mode, animate=False),
                "dot_color": st.dot_color,
                "text_color": st.text_color,
                "badge_bg": st.badge_bg,
                "attention": st.attention,
                "project": rec.project,
                "title": rec.title,
                "branch": rec.branch,
                "model": rec.model,
                "tool": rec.tool,
                "detail": rec.detail or rec.task or "",
                "subagents": rec.subagents,
                "elapsed": format_duration(elapsed_secs),
                "elapsed_secs": elapsed_secs,
                "source": rec.source,
                "tab_label": labels.get(rec.session_id, ""),
                "is_current": bool(current_session_id and rec.session_id == current_session_id),
            }
        )

    return {
        "updated": time.strftime("%H:%M:%S", time.localtime(ref_now)),
        "glyph_mode": cfg.glyph_mode,
        "tab_color_mode": cfg.tab_color_mode,
        "total": len(items),
        "counts": counts,
        "items": items,
    }


def _http_response(
    status: str,
    content_type: str,
    body: bytes,
    *,
    extra_headers: Optional[Dict[str, str]] = None,
) -> bytes:
    headers = {
        "Content-Type": content_type,
        "Content-Length": str(len(body)),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Connection": "close",
    }
    if extra_headers:
        headers.update(extra_headers)
    head = f"HTTP/1.1 {status}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n"
    return head.encode("ascii") + body


async def _read_http_request(
    reader: asyncio.StreamReader,
) -> Optional[Tuple[str, str, Dict[str, str], bytes]]:
    try:
        raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=2.0)
    except Exception:
        return None
    if len(raw_head) > MAX_REQUEST_BYTES:
        return None
    lines = raw_head.decode("latin-1", errors="ignore").split("\r\n")
    if not lines or not lines[0]:
        return None
    req_parts = lines[0].split(" ", 2)
    if len(req_parts) < 2:
        return None
    method, target = req_parts[0].upper(), req_parts[1]
    headers: Dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()

    body = b""
    try:
        content_len = int(headers.get("content-length") or "0")
    except ValueError:
        return None
    if content_len < 0 or content_len > MAX_REQUEST_BYTES:
        return None
    if content_len > 0:
        try:
            body = await asyncio.wait_for(reader.readexactly(content_len), timeout=2.0)
        except Exception:
            return None
    return method, target, headers, body


class FleetWebServer:
    """Loopback-only HTTP server serving the interactive Agent Fleet Toolbelt UI."""

    def __init__(
        self,
        *,
        get_snapshot: Callable[[], Dict[str, Any]],
        render_page: Callable[[str, str], str],
        on_activate: Callable[[str], Awaitable[bool]],
        on_clear: Optional[Callable[[str], Awaitable[bool]]] = None,
    ):
        self._get_snapshot = get_snapshot
        self._render_page = render_page
        self._on_activate = on_activate
        self._on_clear = on_clear
        self.token: str = secrets.token_urlsafe(24)
        self.port: int = 0
        self._server: Optional[asyncio.AbstractServer] = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def toolbelt_url(self) -> str:
        return f"{self.base_url}/?token={self.token}"

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, host="127.0.0.1", port=0)
        sockets = self._server.sockets or []
        if sockets:
            self.port = int(sockets[0].getsockname()[1])

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    def _valid_host(self, host_header: str) -> bool:
        allowed = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        return host_header.lower() in allowed

    def _valid_token(self, provided: str) -> bool:
        return bool(provided) and secrets.compare_digest(provided, self.token)

    def _cors_origin(self, origin: str) -> Optional[str]:
        if origin in ("null", self.base_url, f"http://localhost:{self.port}"):
            return origin
        return None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req = await _read_http_request(reader)
            if req is None:
                writer.write(_http_response("400 Bad Request", "text/plain", b"Bad request"))
                return
            method, target, headers, body = req
            if not self._valid_host(headers.get("host", "")):
                writer.write(_http_response("403 Forbidden", "text/plain", b"Forbidden host"))
                return

            parsed = urlsplit(target)
            path = parsed.path
            query = parse_qs(parsed.query)
            q_token = query.get("token", [""])[0]
            h_token = headers.get("x-agent-mods-token", "")
            cors = self._cors_origin(headers.get("origin", ""))
            cors_headers = {"Access-Control-Allow-Origin": cors} if cors else None

            if method == "OPTIONS" and path in ("/api/activate", "/api/clear"):
                opt_headers: Dict[str, str] = {
                    "Access-Control-Allow-Methods": "POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type, X-Agent-Mods-Token",
                }
                if cors:
                    opt_headers["Access-Control-Allow-Origin"] = cors
                writer.write(_http_response("204 No Content", "text/plain", b"", extra_headers=opt_headers))
                return

            if method == "GET" and path == "/":
                if not self._valid_token(q_token):
                    writer.write(_http_response("403 Forbidden", "text/plain", b"Invalid token"))
                    return
                page = self._render_page(self.base_url, self.token).encode("utf-8")
                writer.write(_http_response("200 OK", "text/html; charset=utf-8", page))
                return

            if method == "GET" and path == "/api/state":
                if not (self._valid_token(q_token) or self._valid_token(h_token)):
                    writer.write(_http_response("403 Forbidden", "application/json", b'{"ok":false}'))
                    return
                payload = json.dumps(self._get_snapshot(), ensure_ascii=False).encode("utf-8")
                writer.write(_http_response("200 OK", "application/json; charset=utf-8", payload))
                return

            if method == "POST" and path in ("/api/activate", "/api/clear"):
                if not self._valid_token(h_token):
                    writer.write(_http_response("403 Forbidden", "application/json", b'{"ok":false}'))
                    return
                try:
                    data = json.loads(body.decode("utf-8") or "{}")
                except ValueError:
                    writer.write(_http_response("400 Bad Request", "application/json", b'{"ok":false}'))
                    return
                sid = str(data.get("session_id") or "").strip() if isinstance(data, dict) else ""
                if not sid:
                    writer.write(_http_response("400 Bad Request", "application/json", b'{"ok":false}'))
                    return
                if path == "/api/activate":
                    ok = await self._on_activate(sid)
                else:
                    ok = await self._on_clear(sid) if self._on_clear else False
                payload = json.dumps({"ok": bool(ok)}).encode("utf-8")
                writer.write(
                    _http_response(
                        "200 OK" if ok else "404 Not Found",
                        "application/json; charset=utf-8",
                        payload,
                        extra_headers=cors_headers,
                    )
                )
                return

            writer.write(_http_response("404 Not Found", "text/plain", b"Not found"))
        except Exception:
            try:
                writer.write(_http_response("500 Internal Server Error", "text/plain", b"Error"))
            except Exception:
                pass
        finally:
            try:
                await writer.drain()
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
