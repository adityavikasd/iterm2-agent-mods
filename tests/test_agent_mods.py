"""Comprehensive unit tests for iterm2-agent-mods (stdlib unittest)."""

from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_mods.config import Config, load_config
from agent_mods.detect import detect_in_tree, match_process_to_agent, parse_ps_output
from agent_mods.osc import (
    build_bundle,
    build_clear_bundle,
    build_osc_1337_user_var,
    build_osc_21337,
    build_osc_7501,
)
from agent_mods.registry import all_agents, all_statuses, hex_to_rgb, resolve_agent, resolve_status
from agent_mods.render import (
    format_badge,
    format_fleet_bar,
    format_session_bar,
    format_tab_title,
    render_fleet_popover,
    render_gallery_html,
    render_session_popover,
    render_toolbelt_html,
)
from agent_mods.server import FleetWebServer, serialize_fleet_snapshot
from agent_mods.state import (
    AgentRecord,
    StateStore,
    format_duration,
    normalize_session_id,
    sanitize_text,
)
from assets.icon_data import ICON_PNG_B64, ICON_SVG, WATERMARK_SVG, get_png_b64, get_svg, get_watermark_svg
from hooks.claude_hook import map_claude_event
from hooks.codex_hook import map_codex_event
from hooks.gemini_hook import map_generic_event


class TestRegistryAndIcons(unittest.TestCase):
    def test_all_agents_have_icons(self) -> None:
        for ag in all_agents():
            self.assertIn(ag.id, ICON_PNG_B64)
            self.assertIn(ag.id, ICON_SVG)
            self.assertIn(ag.id, WATERMARK_SVG)
            raw_1x = base64.b64decode(get_png_b64(ag.id, 1))
            raw_2x = base64.b64decode(get_png_b64(ag.id, 2))
            self.assertTrue(raw_1x.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertTrue(raw_2x.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertIn("<svg", get_svg(ag.id))
            self.assertIn("<svg", get_watermark_svg(ag.id))
        self.assertIn("fleet", ICON_PNG_B64)

    def test_aliases_resolve(self) -> None:
        self.assertEqual(resolve_agent("agy").id, "antigravity")
        self.assertEqual(resolve_agent("claude-code").id, "claude")
        self.assertEqual(resolve_agent("cc").id, "claude")
        self.assertEqual(resolve_agent("cursor-agent").id, "cursor")
        self.assertEqual(resolve_agent("openai-codex").id, "codex")
        self.assertEqual(resolve_agent("nonexistent-xyz").id, "custom")

    def test_status_aliases_and_priority(self) -> None:
        self.assertEqual(resolve_status("blocked").id, "waiting")
        self.assertEqual(resolve_status("approval").id, "waiting")
        self.assertEqual(resolve_status("running").id, "working")
        self.assertEqual(resolve_status("completed").id, "done")
        self.assertEqual(resolve_status("failed").id, "error")
        priorities = [s.priority for s in all_statuses()]
        self.assertEqual(priorities, sorted(priorities))

    def test_hex_to_rgb(self) -> None:
        self.assertEqual(hex_to_rgb("#D97757"), (0xD9, 0x77, 0x57))
        self.assertEqual(hex_to_rgb("#fff"), (255, 255, 255))


class TestStateStore(unittest.TestCase):
    def test_normalize_and_sanitize(self) -> None:
        self.assertEqual(normalize_session_id("w0t1p0:ABC-123"), "ABC-123")
        cleaned = sanitize_text("hello\x1b]0;evil\x07 api_key=sk-123456 world")
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("sk-123456", cleaned)
        self.assertIn("[REDACTED]", cleaned)

    def test_duration_format(self) -> None:
        self.assertEqual(format_duration(9), "9s")
        self.assertEqual(format_duration(74), "1m14s")
        self.assertEqual(format_duration(3720), "1h02m")

    def test_upsert_list_prune_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = StateStore(tmp)
            rec = store.upsert(
                agent="claude",
                state="working",
                session_id="w0t0p0:SID-1",
                cwd="/tmp/my-repo",
                tool="Edit",
                detail="app.py",
            )
            self.assertEqual(rec.session_id, "SID-1")
            self.assertEqual(rec.project, "my-repo")
            fetched = store.get(session_id="SID-1")
            self.assertIsNotNone(fetched)
            assert fetched is not None
            self.assertEqual(fetched.tool, "Edit")
            self.assertEqual(len(fetched.history), 1)

            # Update to waiting
            store.upsert(agent="claude", state="waiting", session_id="SID-1", detail="Approve?")
            recs = store.list_all(stale_ttl_seconds=60)
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0].state, "waiting")
            self.assertEqual(len(recs[0].history), 2)

            # Clear removes file
            self.assertEqual(store.clear(session_id="SID-1"), 1)
            self.assertEqual(store.list_all(), [])


class TestOSC(unittest.TestCase):
    def test_osc_21337_strips_injection(self) -> None:
        seq = build_osc_21337(
            agent="claude",
            state="waiting",
            detail="bad;value\x1b[31m\x07ok",
            in_tmux=False,
        )
        self.assertTrue(seq.startswith("\x1b]21337;"))
        self.assertTrue(seq.endswith("\x07"))
        self.assertNotIn("bad;value", seq)
        # Only one ESC introducer and one BEL terminator
        self.assertEqual(seq.count("\x1b"), 1)
        self.assertEqual(seq.count("\x07"), 1)

    def test_tmux_passthrough(self) -> None:
        seq = build_osc_21337(agent="codex", state="working", in_tmux=True)
        self.assertTrue(seq.startswith("\x1bPtmux;\x1b\x1b]21337;"))
        self.assertTrue(seq.endswith("\x1b\\"))

    def test_osc_7501_and_1337(self) -> None:
        s7501 = build_osc_7501(state="waiting", progress=55, in_tmux=False)
        self.assertEqual(s7501, "\x1b]7501;state=blocked:progress=55\x07")
        s1337 = build_osc_1337_user_var("agent_name", "Claude Code", in_tmux=False)
        self.assertIn("SetUserVar=agent_name=", s1337)
        bundle = build_bundle(agent="gemini", state="working", emit_7501=True, in_tmux=False)
        self.assertIn("]21337;", bundle)
        self.assertIn("]7501;", bundle)
        self.assertIn("]1337;", bundle)
        cleared = build_clear_bundle(emit_7501=True, in_tmux=False)
        self.assertIn("status=;", cleared)
        self.assertIn("state=idle", cleared)


class TestDetect(unittest.TestCase):
    def test_parse_and_detect_wrapped_agents(self) -> None:
        sample_ps = "\n".join(
            [
                "  100     1 Ss   ttys001 /bin/zsh -zsh",
                "  200   100 S+   ttys001 node node /usr/local/lib/node_modules/@openai/codex/bin/codex.js",
                "  300     1 Ss   ttys002 /bin/zsh -zsh",
                "  400   300 R+   ttys002 /Users/u/.local/bin/agy /Users/u/.local/bin/agy chat",
                "  500   100 S    ttys001 python3 python3 /tmp/iterm2-agent-mods/hooks/claude_hook.py",
            ]
        )
        procs = parse_ps_output(sample_ps)
        self.assertIsNone(match_process_to_agent(procs[500]))
        det_codex = detect_in_tree(100, procs)
        self.assertIsNotNone(det_codex)
        assert det_codex is not None
        self.assertEqual(det_codex.agent, "codex")
        det_agy = detect_in_tree(300, procs)
        self.assertIsNotNone(det_agy)
        assert det_agy is not None
        self.assertEqual(det_agy.agent, "antigravity")
        self.assertEqual(det_agy.state, "working")


class TestRenderAndXSS(unittest.TestCase):
    def test_formats_and_html_escaping(self) -> None:
        cfg = Config()
        now = time.time()
        xss = '<script>alert("xss")</script>'
        recs = [
            AgentRecord(agent="claude", state="waiting", session_id="s1", project=xss, detail=xss, state_changed_at=now - 30),
            AgentRecord(agent="codex", state="working", session_id="s2", project="ui", tool="Edit", state_changed_at=now - 10),
        ]
        self.assertIn("◉1", format_fleet_bar(recs, cfg, style_override="icons"))
        self.assertIn("✦", format_fleet_bar(recs, cfg, style_override="agents"))
        self.assertIn("2 · 1 wait · 1 run", format_fleet_bar(recs, cfg, style_override="full"))
        self.assertIn("Claude", format_session_bar(recs[0], cfg, now=now))
        self.assertIn("✦", format_tab_title(recs[0], cfg))
        self.assertIn("CLAUDE", format_badge(recs[0], cfg).upper())

        fleet_html = render_fleet_popover(recs, cfg, current_session_id="s1", now=now)
        self.assertNotIn("<script>alert", fleet_html)
        self.assertIn("&lt;script&gt;", fleet_html)
        self.assertIn("Content-Security-Policy", fleet_html)

        session_html = render_session_popover(recs[0], cfg, now=now)
        self.assertNotIn("<script>alert", session_html)
        gallery = render_gallery_html(cfg)
        self.assertIn("data:image/png;base64,", gallery)


class TestHooksAndCLI(unittest.TestCase):
    def test_claude_hook_mapping(self) -> None:
        action, f = map_claude_event({"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "pytest"}})
        self.assertEqual(action, "set")
        self.assertEqual(f["state"], "waiting")
        self.assertIn("pytest", f["detail"])

        action, f = map_claude_event({"hook_event_name": "Stop"}, prev_subagents=2)
        self.assertEqual(f["state"], "background")

        action, _ = map_claude_event({"hook_event_name": "SessionEnd"})
        self.assertEqual(action, "clear")

    def test_codex_and_generic_hook_mapping(self) -> None:
        action, f = map_codex_event({"type": "agent-turn-complete", "last-assistant-message": "All done"})
        self.assertEqual(action, "set")
        self.assertEqual(f["state"], "done")
        self.assertEqual(f["agent"], "codex")

        action, f = map_generic_event({"hook_event_name": "BeforeTool", "tool_name": "read_file"}, agent="antigravity")
        self.assertEqual(action, "set")
        self.assertEqual(f["agent"], "antigravity")
        self.assertEqual(f["state"], "working")

    def test_cli_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "bin" / "agent-status"),
                    "--state-dir",
                    tmp,
                    "set",
                    "codex",
                    "working",
                    "--session-id",
                    "CLI-1",
                    "--tool",
                    "Edit",
                    "--detail",
                    "index.ts",
                    "--no-osc",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            data = json.loads(res.stdout)
            self.assertEqual(data["agent"], "codex")
            self.assertEqual(data["state"], "working")

            ls_res = subprocess.run(
                [sys.executable, str(ROOT / "bin" / "agent-status"), "--state-dir", tmp, "list", "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            listed = json.loads(ls_res.stdout)
            self.assertEqual(len(listed), 1)

            subprocess.run(
                [sys.executable, str(ROOT / "bin" / "agent-status"), "--state-dir", tmp, "clear", "--session-id", "CLI-1", "--no-osc"],
                check=True,
            )
            ls_after = subprocess.run(
                [sys.executable, str(ROOT / "bin" / "agent-status"), "--state-dir", tmp, "list", "--json"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(json.loads(ls_after.stdout), [])

    def test_config_loads_default_file(self) -> None:
        cfg = load_config(ROOT / "configs" / "default-config.json")
        self.assertEqual(cfg.glyph_mode, "unicode")
        self.assertEqual(cfg.tab_color_mode, "status")
        self.assertTrue(cfg.inject_osc_21337)
        self.assertTrue(cfg.enable_toolbelt)


class TestFleetServerAndClickToJump(unittest.TestCase):
    def test_clickable_popover_and_toolbelt_html(self) -> None:
        cfg = Config()
        rec = AgentRecord(
            agent="claude",
            state="waiting",
            session_id="SID-99",
            project="workspace",
            title="Fix webhook retries",
            detail="claude",
        )
        pop = render_fleet_popover([rec], cfg, action_url="http://127.0.0.1:4321", token="tok123")
        self.assertIn('data-session-id="SID-99"', pop)
        self.assertIn("/api/activate", pop)
        self.assertIn("color-scheme: dark;", pop)
        self.assertIn("#16171A", pop)
        self.assertIn("tier-attention", pop)
        self.assertIn("watermark", pop)
        self.assertIn("Fix webhook retries", pop)
        # Bare executable detail is suppressed
        self.assertNotIn("·claude", pop)
        snap = serialize_fleet_snapshot([rec], cfg)
        self.assertEqual(snap["items"][0]["title"], "Fix webhook retries")
        self.assertIn("elapsed_secs", snap["items"][0])
        tb = render_toolbelt_html("http://127.0.0.1:4321", "tok123", cfg)
        self.assertIn("color-scheme: dark;", tb)
        self.assertIn("watermark_svg", tb)
        self.assertIn("item.title", tb)
        self.assertIn('data-group="repo"', tb)
        self.assertIn("search-input", tb)
        self.assertIn("progress-rail", tb)
        self.assertIn("/api/clear", tb)

    def test_loopback_server_auth_and_activate(self) -> None:
        cfg = Config()
        activated = []
        cleared = []
        rec = AgentRecord(agent="codex", state="working", session_id="SID-7", project="web", detail="Edit App.tsx")

        async def run() -> None:
            server = FleetWebServer(
                get_snapshot=lambda: serialize_fleet_snapshot([rec], cfg, current_session_id="SID-7", tab_labels={"SID-7": "T2"}),
                render_page=lambda base, tok: render_toolbelt_html(base, tok, cfg),
                on_activate=lambda sid: _record(activated, sid),
                on_clear=lambda sid: _record(cleared, sid),
            )
            await server.start()
            try:
                loop = asyncio.get_running_loop()

                def fetch_status(req: Request) -> tuple[int, str]:
                    try:
                        with urlopen(req, timeout=2) as resp:
                            return resp.status, resp.read().decode("utf-8")
                    except HTTPError as err:
                        return err.code, err.read().decode("utf-8")

                # Missing token rejected on GET / and /api/state
                code, _ = await loop.run_in_executor(None, fetch_status, Request(f"{server.base_url}/"))
                self.assertEqual(code, 403)
                code, _ = await loop.run_in_executor(None, fetch_status, Request(f"{server.base_url}/api/state"))
                self.assertEqual(code, 403)

                # Bad Host header rejected (DNS rebinding protection)
                bad_host = Request(f"{server.base_url}/api/state?token={server.token}", headers={"Host": "evil.example"})
                code, _ = await loop.run_in_executor(None, fetch_status, bad_host)
                self.assertEqual(code, 403)

                # Valid token returns Toolbelt HTML and JSON snapshot
                code, page = await loop.run_in_executor(None, fetch_status, Request(server.toolbelt_url))
                self.assertEqual(code, 200)
                self.assertIn("Agents", page)

                code, raw_json = await loop.run_in_executor(
                    None, fetch_status, Request(f"{server.base_url}/api/state?token={server.token}")
                )
                self.assertEqual(code, 200)
                snap = json.loads(raw_json)
                self.assertEqual(snap["total"], 1)
                self.assertTrue(snap["items"][0]["is_current"])
                self.assertEqual(snap["items"][0]["tab_label"], "T2")

                # POST /api/activate without token fails
                unauth = Request(
                    f"{server.base_url}/api/activate",
                    data=json.dumps({"session_id": "SID-7"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                code, _ = await loop.run_in_executor(None, fetch_status, unauth)
                self.assertEqual(code, 403)

                # POST /api/activate with valid token invokes callback
                auth = Request(
                    f"{server.base_url}/api/activate",
                    data=json.dumps({"session_id": "SID-7"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-Agent-Mods-Token": server.token},
                    method="POST",
                )
                code, body = await loop.run_in_executor(None, fetch_status, auth)
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(body), {"ok": True})
                self.assertEqual(activated, ["SID-7"])

                # POST /api/clear invokes callback
                clr = Request(
                    f"{server.base_url}/api/clear",
                    data=json.dumps({"session_id": "SID-7"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-Agent-Mods-Token": server.token},
                    method="POST",
                )
                code, body = await loop.run_in_executor(None, fetch_status, clr)
                self.assertEqual(code, 200)
                self.assertEqual(cleared, ["SID-7"])
            finally:
                await server.close()

        async def _record(bucket: list[str], sid: str) -> bool:
            bucket.append(sid)
            return True

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
