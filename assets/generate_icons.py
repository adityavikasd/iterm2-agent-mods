#!/usr/bin/env python3
"""Generate crisp anti-aliased 1x (16x17) and 2x (32x34) PNG icons + inline SVGs.

Zero external dependencies: uses a 4x supersampled pure-Python RGBA rasterizer
and writes standard PNG files via stdlib zlib/struct.

Run:
    python3 assets/generate_icons.py
"""

from __future__ import annotations

import base64
import math
import struct
import zlib
from pathlib import Path
from typing import Callable, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent
ICONS_DIR = ROOT / "icons"
ICON_DATA_PY = ROOT / "icon_data.py"

RGBA = Tuple[float, float, float, float]


def _hex(color: str, alpha: float = 1.0) -> RGBA:
    h = color.lstrip("#")
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, alpha)


def _sd_rounded_box(px: float, py: float, cx: float, cy: float, hw: float, hh: float, r: float) -> float:
    dx = abs(px - cx) - (hw - r)
    dy = abs(py - cy) - (hh - r)
    return math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0) - r


def _sd_circle(px: float, py: float, cx: float, cy: float, r: float) -> float:
    return math.hypot(px - cx, py - cy) - r


def _sd_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    pax, pay = px - x1, py - y1
    bax, bay = x2 - x1, y2 - y1
    denom = bax * bax + bay * bay
    if denom == 0:
        return math.hypot(pax, pay)
    h = max(0.0, min(1.0, (pax * bax + pay * bay) / denom))
    return math.hypot(pax - bax * h, pay - bay * h)


def _sd_hexagon(px: float, py: float, cx: float, cy: float, r: float) -> float:
    x = abs(px - cx)
    y = abs(py - cy)
    kx, ky = -0.866025404, 0.5
    dot = min(kx * x + ky * y, 0.0) * 2.0
    x -= dot * kx
    y -= dot * ky
    x -= max(-0.577350269 * r, min(0.577350269 * r, x))
    y -= r
    return math.hypot(x, y) * (1.0 if y >= 0.0 else -1.0)


def _sd_triangle(px: float, py: float, ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    e0x, e0y = bx - ax, by - ay
    e1x, e1y = cx - bx, cy - by
    e2x, e2y = ax - cx, ay - cy
    v0x, v0y = px - ax, py - ay
    v1x, v1y = px - bx, py - by
    v2x, v2y = px - cx, py - cy

    def proj(vx: float, vy: float, ex: float, ey: float) -> Tuple[float, float]:
        t = max(0.0, min(1.0, (vx * ex + vy * ey) / (ex * ex + ey * ey)))
        return vx - ex * t, vy - ey * t

    p0 = proj(v0x, v0y, e0x, e0y)
    p1 = proj(v1x, v1y, e1x, e1y)
    p2 = proj(v2x, v2y, e2x, e2y)
    s = 1.0 if (e0x * e2y - e0y * e2x) >= 0.0 else -1.0
    d0 = (p0[0] ** 2 + p0[1] ** 2, s * (v0x * e0y - v0y * e0x))
    d1 = (p1[0] ** 2 + p1[1] ** 2, s * (v1x * e1y - v1y * e1x))
    d2 = (p2[0] ** 2 + p2[1] ** 2, s * (v2x * e2y - v2y * e2x))
    best_d2 = min(d0[0], d1[0], d2[0])
    best_s = min(d0[1], d1[1], d2[1])
    return -math.sqrt(best_d2) * (1.0 if best_s >= 0.0 else -1.0)


def _blend(dst: RGBA, src: RGBA) -> RGBA:
    sa = src[3]
    if sa <= 0.0:
        return dst
    da = dst[3]
    oa = sa + da * (1.0 - sa)
    if oa <= 0.0:
        return (0.0, 0.0, 0.0, 0.0)
    return (
        (src[0] * sa + dst[0] * da * (1.0 - sa)) / oa,
        (src[1] * sa + dst[1] * da * (1.0 - sa)) / oa,
        (src[2] * sa + dst[2] * da * (1.0 - sa)) / oa,
        oa,
    )


def _mask(sd: float, edge: float = 0.03) -> float:
    if sd <= -edge:
        return 1.0
    if sd >= edge:
        return 0.0
    return 0.5 - sd / (2.0 * edge)


def _shader_rounded_badge(bg_top: str, bg_bot: str, border: str) -> Callable[[float, float], RGBA]:
    c1 = _hex(bg_top)
    c2 = _hex(bg_bot)
    cb = _hex(border, 0.9)

    def fn(u: float, v: float) -> RGBA:
        # Leave 2pt-equivalent margin on 16x17 canvas
        d = _sd_rounded_box(u, v, 0.5, 0.48, 0.42, 0.41, 0.14)
        a = _mask(d, 0.025)
        if a <= 0.0:
            return (0.0, 0.0, 0.0, 0.0)
        t = max(0.0, min(1.0, (v - 0.07) / 0.82))
        col = (
            c1[0] * (1 - t) + c2[0] * t,
            c1[1] * (1 - t) + c2[1] * t,
            c1[2] * (1 - t) + c2[2] * t,
            a,
        )
        # Subtle inner border ring
        bd = abs(d + 0.028) - 0.018
        ba = _mask(bd, 0.02) * a
        return _blend(col, (cb[0], cb[1], cb[2], cb[3] * ba))

    return fn


def _make_agent_shader(agent_id: str) -> Callable[[float, float], RGBA]:
    cx, cy = 0.5, 0.48

    if agent_id == "fleet":
        bg = _shader_rounded_badge("#1E293B", "#0F172A", "#38BDF8")
        c_cyan = _hex("#38BDF8")
        c_amber = _hex("#F59E0B")
        c_green = _hex("#10B981")
        c_red = _hex("#D97757")

        def fn(u: float, v: float) -> RGBA:
            px = bg(u, v)
            dots = (
                (0.35, 0.35, c_red),
                (0.65, 0.35, c_green),
                (0.35, 0.62, c_cyan),
                (0.65, 0.62, c_amber),
            )
            for dx, dy, col in dots:
                a = _mask(_sd_circle(u, v, dx, dy, 0.115), 0.025)
                px = _blend(px, (col[0], col[1], col[2], a))
            return px

        return fn

    if agent_id == "claude":
        bg = _shader_rounded_badge("#3D2118", "#23120D", "#D97757")
        fg = _hex("#F28B66")

        def fn(u: float, v: float) -> RGBA:
            px = bg(u, v)
            d = _sd_circle(u, v, cx, cy, 0.09)
            for i in range(8):
                ang = i * math.pi / 4.0 + 0.18
                r_end = 0.285 if i % 2 == 0 else 0.235
                x2 = cx + math.cos(ang) * r_end
                y2 = cy + math.sin(ang) * r_end
                d = min(d, _sd_segment(u, v, cx, cy, x2, y2) - 0.042)
            a = _mask(d, 0.022)
            return _blend(px, (fg[0], fg[1], fg[2], a))

        return fn

    if agent_id == "codex":
        bg = _shader_rounded_badge("#103228", "#0A1F19", "#10A37F")
        fg = _hex("#34D399")
        inner_dot = _hex("#A7F3D0")

        def fn(u: float, v: float) -> RGBA:
            px = bg(u, v)
            hex_d = abs(_sd_hexagon(u, v, cx, cy, 0.235)) - 0.045
            a = _mask(hex_d, 0.022)
            px = _blend(px, (fg[0], fg[1], fg[2], a))
            da = _mask(_sd_circle(u, v, cx, cy, 0.075), 0.022)
            return _blend(px, (inner_dot[0], inner_dot[1], inner_dot[2], da))

        return fn

    if agent_id == "antigravity":
        bg = _shader_rounded_badge("#1B2848", "#10172C", "#60A5FA")
        c1 = _hex("#60A5FA")
        c2 = _hex("#A78BFA")

        def fn(u: float, v: float) -> RGBA:
            px = bg(u, v)
            tri = _sd_triangle(u, v, cx, cy - 0.24, cx - 0.24, cy + 0.19, cx + 0.24, cy + 0.19)
            cut = _sd_triangle(u, v, cx, cy - 0.02, cx - 0.11, cy + 0.20, cx + 0.11, cy + 0.20)
            shape = max(tri, -cut)
            a = _mask(shape, 0.022)
            t = max(0.0, min(1.0, (u - 0.26) / 0.48))
            col = (
                c1[0] * (1 - t) + c2[0] * t,
                c1[1] * (1 - t) + c2[1] * t,
                c1[2] * (1 - t) + c2[2] * t,
                a,
            )
            return _blend(px, col)

        return fn

    if agent_id == "gemini":
        bg = _shader_rounded_badge("#281D46", "#161028", "#8B5CF6")
        c1 = _hex("#C4B5FD")
        c2 = _hex("#60A5FA")

        def fn(u: float, v: float) -> RGBA:
            px = bg(u, v)
            dx = abs(u - cx)
            dy = abs(v - cy)
            # 4-point concave star (astroid-like)
            d = (math.sqrt(max(dx, 0.0)) + math.sqrt(max(dy, 0.0))) - math.sqrt(0.285)
            a = _mask(d * 0.45, 0.02)
            t = max(0.0, min(1.0, (v - 0.2) / 0.56))
            col = (
                c1[0] * (1 - t) + c2[0] * t,
                c1[1] * (1 - t) + c2[1] * t,
                c1[2] * (1 - t) + c2[2] * t,
                a,
            )
            return _blend(px, col)

        return fn

    if agent_id == "cursor":
        bg = _shader_rounded_badge("#123047", "#0B1D2C", "#38BDF8")
        fg = _hex("#7DD3FC")

        def fn(u: float, v: float) -> RGBA:
            px = bg(u, v)
            # Crisp pointer chevron
            d = _sd_triangle(u, v, cx - 0.16, cy - 0.24, cx - 0.16, cy + 0.22, cx + 0.24, cy + 0.0)
            a = _mask(d, 0.022)
            return _blend(px, (fg[0], fg[1], fg[2], a))

        return fn

    if agent_id == "qwen":
        bg = _shader_rounded_badge("#2A1B4A", "#170F2B", "#7C3AED")
        fg = _hex("#C084FC")

        def fn(u: float, v: float) -> RGBA:
            px = bg(u, v)
            outer = abs(u - cx) + abs(v - cy) - 0.27
            inner = abs(u - cx) + abs(v - cy) - 0.14
            ring = max(outer, -inner)
            tail = _sd_segment(u, v, cx + 0.04, cy + 0.04, cx + 0.23, cy + 0.23) - 0.04
            d = min(ring, tail)
            a = _mask(d, 0.022)
            return _blend(px, (fg[0], fg[1], fg[2], a))

        return fn

    if agent_id == "opencode":
        bg = _shader_rounded_badge("#10323A", "#091D22", "#22D3EE")
        fg = _hex("#67E8F9")

        def fn(u: float, v: float) -> RGBA:
            px = bg(u, v)
            d1 = _sd_segment(u, v, cx - 0.12, cy - 0.21, cx + 0.11, cy) - 0.045
            d2 = _sd_segment(u, v, cx + 0.11, cy, cx - 0.12, cy + 0.21) - 0.045
            d3 = _sd_segment(u, v, cx + 0.08, cy + 0.21, cx + 0.24, cy + 0.21) - 0.038
            d = min(d1, d2, d3)
            a = _mask(d, 0.022)
            return _blend(px, (fg[0], fg[1], fg[2], a))

        return fn

    if agent_id == "aider":
        bg = _shader_rounded_badge("#233412", "#141F0A", "#84CC16")
        fg = _hex("#BEF264")

        def fn(u: float, v: float) -> RGBA:
            px = bg(u, v)
            d1 = _sd_segment(u, v, cx + 0.06, cy - 0.24, cx - 0.12, cy + 0.02) - 0.042
            d2 = _sd_segment(u, v, cx - 0.12, cy + 0.02, cx + 0.12, cy + 0.0) - 0.04
            d3 = _sd_segment(u, v, cx + 0.12, cy + 0.0, cx - 0.06, cy + 0.24) - 0.042
            d = min(d1, d2, d3)
            a = _mask(d, 0.022)
            return _blend(px, (fg[0], fg[1], fg[2], a))

        return fn

    # Default / custom agent
    bg = _shader_rounded_badge("#253347", "#141E2C", "#94A3B8")
    fg = _hex("#E2E8F0")

    def fn(u: float, v: float) -> RGBA:
        px = bg(u, v)
        d = _sd_circle(u, v, cx, cy, 0.17)
        a = _mask(d, 0.025)
        return _blend(px, (fg[0], fg[1], fg[2], a))

    return fn


def _render_png(width: int, height: int, shader: Callable[[float, float], RGBA], ss: int = 4) -> bytes:
    raw_rows = bytearray()
    inv_ss2 = 1.0 / (ss * ss)
    for y in range(height):
        raw_rows.append(0)  # Filter type 0 (None)
        for x in range(width):
            r = g = b = a = 0.0
            for sy in range(ss):
                v = (y + (sy + 0.5) / ss) / height
                for sx in range(ss):
                    u = (x + (sx + 0.5) / ss) / width
                    pr, pg, pb, pa = shader(u, v)
                    # Premultiply during averaging for clean anti-aliased edges
                    r += pr * pa
                    g += pg * pa
                    b += pb * pa
                    a += pa
            a *= inv_ss2
            if a > 1e-5:
                r = (r * inv_ss2) / a
                g = (g * inv_ss2) / a
                b = (b * inv_ss2) / a
            else:
                r = g = b = 0.0
            raw_rows.extend(
                (
                    max(0, min(255, int(round(r * 255)))),
                    max(0, min(255, int(round(g * 255)))),
                    max(0, min(255, int(round(b * 255)))),
                    max(0, min(255, int(round(a * 255)))),
                )
            )

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


# Crisp inline SVG vector icons for HTML popovers and gallery
SVGS: Dict[str, str] = {
    "fleet": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#0F172A" stroke="#38BDF8" stroke-width="1.5"/>'
        '<circle cx="8.2" cy="8.2" r="2.7" fill="#D97757"/>'
        '<circle cx="15.8" cy="8.2" r="2.7" fill="#10B981"/>'
        '<circle cx="8.2" cy="15.8" r="2.7" fill="#38BDF8"/>'
        '<circle cx="15.8" cy="15.8" r="2.7" fill="#F59E0B"/>'
        "</svg>"
    ),
    "claude": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#2A160F" stroke="#D97757" stroke-width="1.5"/>'
        '<g stroke="#F28B66" stroke-width="2" stroke-linecap="round">'
        '<line x1="12" y1="5.2" x2="12" y2="18.8"/><line x1="5.2" y1="12" x2="18.8" y2="12"/>'
        '<line x1="7.3" y1="7.3" x2="16.7" y2="16.7"/><line x1="16.7" y1="7.3" x2="7.3" y2="16.7"/>'
        "</g><circle cx=\"12\" cy=\"12\" r=\"2\" fill=\"#F4A261\"/></svg>"
    ),
    "codex": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#0B241D" stroke="#10A37F" stroke-width="1.5"/>'
        '<polygon points="12,5.3 17.8,8.65 17.8,15.35 12,18.7 6.2,15.35 6.2,8.65" fill="none" stroke="#34D399" stroke-width="2"/>'
        '<circle cx="12" cy="12" r="2.2" fill="#A7F3D0"/></svg>'
    ),
    "antigravity": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<defs><linearGradient id="ag" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#60A5FA"/><stop offset="100%" stop-color="#A78BFA"/></linearGradient></defs>'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#131C36" stroke="#60A5FA" stroke-width="1.5"/>'
        '<path d="M12 5.4 L18.4 17.2 L14.8 17.2 L12 11.7 L9.2 17.2 L5.6 17.2 Z" fill="url(#ag)"/></svg>'
    ),
    "gemini": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<defs><linearGradient id="gm" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0%" stop-color="#C4B5FD"/><stop offset="100%" stop-color="#60A5FA"/></linearGradient></defs>'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#1B1333" stroke="#8B5CF6" stroke-width="1.5"/>'
        '<path d="M12 4.8 C12.4 9.5 14.5 11.6 19.2 12 C14.5 12.4 12.4 14.5 12 19.2 C11.6 14.5 9.5 12.4 4.8 12 C9.5 11.6 11.6 9.5 12 4.8 Z" fill="url(#gm)"/></svg>'
    ),
    "cursor": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#0D2233" stroke="#38BDF8" stroke-width="1.5"/>'
        '<path d="M7.5 6 L18 12 L7.5 18 L10 12 Z" fill="#7DD3FC"/></svg>'
    ),
    "qwen": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#1D1235" stroke="#7C3AED" stroke-width="1.5"/>'
        '<polygon points="12,5.6 18.4,12 12,18.4 5.6,12" fill="none" stroke="#C084FC" stroke-width="2"/>'
        '<line x1="13" y1="13" x2="18.2" y2="18.2" stroke="#E9D5FF" stroke-width="2" stroke-linecap="round"/></svg>'
    ),
    "opencode": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#0B2329" stroke="#22D3EE" stroke-width="1.5"/>'
        '<polyline points="8.5,6.8 14.5,12 8.5,17.2" fill="none" stroke="#67E8F9" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
        '<line x1="13.8" y1="17.2" x2="17.8" y2="17.2" stroke="#67E8F9" stroke-width="2" stroke-linecap="round"/></svg>'
    ),
    "aider": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#18250D" stroke="#84CC16" stroke-width="1.5"/>'
        '<path d="M13.5 5.2 L7.8 12.6 H12.4 L10.5 18.8 L16.2 11.4 H11.6 Z" fill="#BEF264"/></svg>'
    ),
    "custom": (
        '<svg viewBox="0 0 24 24" width="20" height="20" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="1.5" y="1.5" width="21" height="21" rx="5.5" fill="#172233" stroke="#94A3B8" stroke-width="1.5"/>'
        '<circle cx="12" cy="12" r="4.2" fill="#E2E8F0"/></svg>'
    ),
}


# Frameless official-style brand marks for bottom-right card background watermarks.
WATERMARK_SVGS: Dict[str, str] = {
    "fleet": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<circle cx="30" cy="30" r="14" fill="#D97757"/>'
        '<circle cx="70" cy="30" r="14" fill="#10B981"/>'
        '<circle cx="30" cy="70" r="14" fill="#38BDF8"/>'
        '<circle cx="70" cy="70" r="14" fill="#F59E0B"/>'
        "</svg>"
    ),
    # Anthropic / Claude official-style 12-ray organic starburst mark
    "claude": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<g stroke="#D97757" stroke-linecap="round">'
        '<line x1="50" y1="50" x2="50" y2="10" stroke-width="7.5"/>'
        '<line x1="50" y1="50" x2="72" y2="17" stroke-width="6"/>'
        '<line x1="50" y1="50" x2="87" y2="33" stroke-width="7.5"/>'
        '<line x1="50" y1="50" x2="90" y2="54" stroke-width="6.5"/>'
        '<line x1="50" y1="50" x2="80" y2="77" stroke-width="7.5"/>'
        '<line x1="50" y1="50" x2="61" y2="89" stroke-width="6"/>'
        '<line x1="50" y1="50" x2="40" y2="90" stroke-width="7.5"/>'
        '<line x1="50" y1="50" x2="19" y2="76" stroke-width="6.5"/>'
        '<line x1="50" y1="50" x2="10" y2="52" stroke-width="7.5"/>'
        '<line x1="50" y1="50" x2="16" y2="29" stroke-width="6"/>'
        '<line x1="50" y1="50" x2="31" y2="15" stroke-width="7"/>'
        "</g>"
        '<circle cx="50" cy="50" r="10.5" fill="#D97757"/>'
        "</svg>"
    ),
    # OpenAI / Codex interlocking hexagonal rosette mark
    "codex": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<g fill="none" stroke="#10A37F" stroke-width="6.5" stroke-linejoin="round" stroke-linecap="round">'
        '<rect x="33" y="13" width="34" height="44" rx="17" transform="rotate(0 50 50)"/>'
        '<rect x="33" y="13" width="34" height="44" rx="17" transform="rotate(60 50 50)"/>'
        '<rect x="33" y="13" width="34" height="44" rx="17" transform="rotate(120 50 50)"/>'
        '<rect x="33" y="13" width="34" height="44" rx="17" transform="rotate(180 50 50)"/>'
        '<rect x="33" y="13" width="34" height="44" rx="17" transform="rotate(240 50 50)"/>'
        '<rect x="33" y="13" width="34" height="44" rx="17" transform="rotate(300 50 50)"/>'
        "</g>"
        "</svg>"
    ),
    # Antigravity ascending delta / arch mark
    "antigravity": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<defs><linearGradient id="agw" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#60A5FA"/><stop offset="100%" stop-color="#A78BFA"/>'
        "</linearGradient></defs>"
        '<path d="M50 10 C60 10 82 68 88 86 C89 90 83 92 78 88 C68 78 60 54 50 54 C40 54 32 78 22 88 C17 92 11 90 12 86 C18 68 40 10 50 10 Z" fill="url(#agw)"/>'
        "</svg>"
    ),
    # Google Gemini official 4-point concave sparkle mark
    "gemini": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<defs><linearGradient id="gmw" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#C4B5FD"/><stop offset="55%" stop-color="#8B5CF6"/><stop offset="100%" stop-color="#3B82F6"/>'
        "</linearGradient></defs>"
        '<path d="M50 4 C52 32 68 48 96 50 C68 52 52 68 50 96 C48 68 32 52 4 50 C32 48 48 32 50 4 Z" fill="url(#gmw)"/>'
        "</svg>"
    ),
    # Cursor official-style isometric 3D cube mark
    "cursor": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<polygon points="50,8 88,30 50,52 12,30" fill="#BAE6FD"/>'
        '<polygon points="12,30 50,52 50,92 12,70" fill="#38BDF8"/>'
        '<polygon points="88,30 50,52 50,92 88,70" fill="#0284C7"/>'
        '<polygon points="50,24 72,37 50,68 42,50" fill="#E0F2FE" opacity="0.9"/>'
        "</svg>"
    ),
    # Qwen official-style faceted geometric hex/star emblem
    "qwen": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<defs><linearGradient id="qww" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#C084FC"/><stop offset="100%" stop-color="#6D28D9"/>'
        "</linearGradient></defs>"
        '<path d="M50 8 L86 29 L86 71 L50 92 L14 71 L14 29 Z" fill="none" stroke="url(#qww)" stroke-width="9" stroke-linejoin="round"/>'
        '<polygon points="50,25 71,37 71,63 50,75 29,63 29,37" fill="url(#qww)" opacity="0.65"/>'
        '<line x1="52" y1="52" x2="88" y2="88" stroke="#E9D5FF" stroke-width="9" stroke-linecap="round"/>'
        "</svg>"
    ),
    # OpenCode bold minimal chevron prompt
    "opencode": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<polyline points="20,22 54,50 20,78" fill="none" stroke="#22D3EE" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>'
        '<line x1="52" y1="78" x2="86" y2="78" stroke="#67E8F9" stroke-width="11" stroke-linecap="round"/>'
        "</svg>"
    ),
    # Aider bold lightning bolt
    "aider": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<path d="M58 8 L22 54 H50 L40 92 L78 44 H50 Z" fill="#A3E635"/>'
        "</svg>"
    ),
    # Generic clean terminal emblem
    "custom": (
        '<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
        '<circle cx="50" cy="50" r="36" fill="none" stroke="#94A3B8" stroke-width="9"/>'
        '<circle cx="50" cy="50" r="14" fill="#CBD5E1"/>'
        "</svg>"
    ),
}


def generate() -> None:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    icon_ids: List[str] = [
        "fleet",
        "claude",
        "codex",
        "antigravity",
        "gemini",
        "cursor",
        "qwen",
        "opencode",
        "aider",
        "custom",
    ]
    png_b64: Dict[str, Dict[int, str]] = {}

    for icon_id in icon_ids:
        shader = _make_agent_shader(icon_id)
        data_1x = _render_png(16, 17, shader, ss=4)
        data_2x = _render_png(32, 34, shader, ss=3)
        (ICONS_DIR / f"{icon_id}_1x.png").write_bytes(data_1x)
        (ICONS_DIR / f"{icon_id}_2x.png").write_bytes(data_2x)
        png_b64[icon_id] = {
            1: base64.b64encode(data_1x).decode("ascii"),
            2: base64.b64encode(data_2x).decode("ascii"),
        }

    lines = [
        '"""Auto-generated icon assets (1x/2x PNG base64 for iTerm2 StatusBarComponent + inline SVGs).',
        "",
        "Regenerate with: python3 assets/generate_icons.py",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "from typing import Dict",
        "",
        "ICON_PNG_B64: Dict[str, Dict[int, str]] = {",
    ]
    for icon_id in icon_ids:
        lines.append(f'    "{icon_id}": {{')
        lines.append(f'        1: "{png_b64[icon_id][1]}",')
        lines.append(f'        2: "{png_b64[icon_id][2]}",')
        lines.append("    },")
    lines.append("}")
    lines.append("")
    lines.append("ICON_SVG: Dict[str, str] = {")
    for icon_id in icon_ids:
        svg_escaped = SVGS[icon_id].replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'    "{icon_id}": "{svg_escaped}",')
    lines.append("}")
    lines.append("")
    lines.append("WATERMARK_SVG: Dict[str, str] = {")
    for icon_id in icon_ids:
        wsvg_escaped = WATERMARK_SVGS[icon_id].replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'    "{icon_id}": "{wsvg_escaped}",')
    lines.append("}")
    lines.append("")
    lines.append("def get_svg(agent_id: str) -> str:")
    lines.append('    return ICON_SVG.get(agent_id, ICON_SVG["custom"])')
    lines.append("")
    lines.append("def get_watermark_svg(agent_id: str) -> str:")
    lines.append('    return WATERMARK_SVG.get(agent_id, WATERMARK_SVG["custom"])')
    lines.append("")
    lines.append("def get_png_b64(agent_id: str, scale: int = 2) -> str:")
    lines.append('    entry = ICON_PNG_B64.get(agent_id, ICON_PNG_B64["custom"])')
    lines.append("    return entry.get(scale, entry[1])")
    lines.append("")

    ICON_DATA_PY.write_text("\n".join(lines), encoding="utf-8")
    print(f"Generated {len(icon_ids) * 2} PNG icons in {ICONS_DIR}")
    print(f"Generated {ICON_DATA_PY}")


if __name__ == "__main__":
    generate()
