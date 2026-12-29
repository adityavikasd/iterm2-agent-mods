"""Fallback process-tree agent detector using a single `ps` snapshot per cycle."""

from __future__ import annotations

import os
import re
import subprocess
from collections import deque
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .registry import AGENT_ORDER, AGENTS


@dataclass(frozen=True)
class ProcInfo:
    pid: int
    ppid: int
    stat: str
    comm: str
    args: str
    tty: str


@dataclass(frozen=True)
class DetectedAgent:
    agent: str
    pid: int
    comm: str
    command_hint: str
    state: str  # Conservative guess: "working" or "idle"


# Wrapper binaries whose first meaningful argument names the real agent CLI
_WRAPPERS = {"node", "bun", "deno", "python", "python3", "env", "npx", "uvx", "pnpm", "bunx"}

# Exact basename / token matches ordered by specificity
_EXE_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    (aid, AGENTS[aid].executables) for aid in AGENT_ORDER if aid != "custom"
]

_IGNORED_ARGS = re.compile(r"(iterm2-agent-mods|agent_mods|agent-status|claude_hook|codex_hook|gemini_hook)")


def parse_ps_output(text: str) -> Dict[int, ProcInfo]:
    """Parse `ps -axo pid=,ppid=,stat=,tty=,comm=,args=` output into a PID map."""
    procs: Dict[int, ProcInfo] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 5)
        if len(parts) < 5:
            continue
        try:
            pid = int(parts[0])
            ppid = int(parts[1])
        except ValueError:
            continue
        stat = parts[2]
        tty = parts[3]
        comm = parts[4]
        args = parts[5] if len(parts) >= 6 else comm
        procs[pid] = ProcInfo(pid=pid, ppid=ppid, stat=stat, comm=comm, args=args, tty=tty)
    return procs


def snapshot_processes() -> Dict[int, ProcInfo]:
    """Capture a single snapshot of running processes (safe argv, no shell)."""
    try:
        res = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,stat=,tty=,comm=,args="],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if res.returncode != 0:
        return {}
    return parse_ps_output(res.stdout)


def match_process_to_agent(proc: ProcInfo) -> Optional[str]:
    """Identify whether a single process is a known coding agent CLI."""
    if _IGNORED_ARGS.search(proc.args):
        return None
    comm_base = os.path.basename(proc.comm).lower()
    # Direct executable match
    for agent_id, exes in _EXE_RULES:
        if comm_base in exes:
            return agent_id

    tokens = proc.args.split()
    if not tokens:
        return None
    argv0 = os.path.basename(tokens[0]).lower()
    for agent_id, exes in _EXE_RULES:
        if argv0 in exes:
            return agent_id

    # Check wrapped scripts (e.g., `node /path/to/@openai/codex/bin/codex.js`)
    if comm_base in _WRAPPERS or argv0 in _WRAPPERS:
        for tok in tokens[1:5]:
            if tok.startswith("-"):
                continue
            low_tok = tok.lower()
            base_tok = os.path.basename(low_tok)
            stem_tok = base_tok.rsplit(".", 1)[0] if "." in base_tok else base_tok
            for agent_id, exes in _EXE_RULES:
                if base_tok in exes or stem_tok in exes:
                    return agent_id
                # Match scoped node packages like @anthropic-ai/claude-code
                for exe in exes:
                    if f"/{exe}/" in low_tok or low_tok.endswith(f"/{exe}"):
                        return agent_id
    return None


def _guess_state(proc: ProcInfo, has_active_children: bool) -> str:
    # 'R' = runnable / CPU active; active child processes usually mean a tool/command is running
    if "R" in proc.stat or has_active_children:
        return "working"
    return "idle"


def detect_in_tree(
    root_pid: int,
    procs: Dict[int, ProcInfo],
    *,
    fallback_job_name: str = "",
) -> Optional[DetectedAgent]:
    """Find a coding agent process at or beneath `root_pid`."""
    if not procs or root_pid <= 0:
        if fallback_job_name:
            low = os.path.basename(fallback_job_name).lower()
            for agent_id, exes in _EXE_RULES:
                if low in exes:
                    return DetectedAgent(
                        agent=agent_id,
                        pid=root_pid,
                        comm=low,
                        command_hint=low,
                        state="idle",
                    )
        return None

    children_map: Dict[int, List[int]] = {}
    for p in procs.values():
        children_map.setdefault(p.ppid, []).append(p.pid)

    queue: deque[int] = deque([root_pid])
    visited = set()
    while queue:
        pid = queue.popleft()
        if pid in visited:
            continue
        visited.add(pid)
        proc = procs.get(pid)
        if not proc:
            continue
        agent_id = match_process_to_agent(proc)
        if agent_id:
            child_pids = children_map.get(pid, [])
            active_children = any(
                (procs[cp].stat and ("R" in procs[cp].stat or "D" in procs[cp].stat))
                for cp in child_pids
                if cp in procs
            ) or len(child_pids) > 0
            hint_tokens: Sequence[str] = proc.args.split()
            hint = " ".join(os.path.basename(t) if i == 0 else t for i, t in enumerate(hint_tokens[:4]))
            return DetectedAgent(
                agent=agent_id,
                pid=proc.pid,
                comm=os.path.basename(proc.comm),
                command_hint=hint[:60],
                state=_guess_state(proc, active_children),
            )
        for cp in children_map.get(pid, []):
            queue.append(cp)

    return None
