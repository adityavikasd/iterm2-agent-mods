"""Atomic JSON session state store for iterm2-agent-mods.

Each session writes to its own file under ~/.cache/iterm2-agent-mods/sessions/
so concurrent hooks across many tabs never contend or corrupt one another.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import DEFAULT_STATE_DIR
from .registry import resolve_agent, resolve_status

_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password|passwd|bearer|authorization)\b\s*[:=]\s*\S+"
)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_SAFE_KEY_RE = re.compile(r"[^a-zA-Z0-9._-]+")
MAX_HISTORY = 8


def normalize_session_id(raw: Optional[str]) -> str:
    """Extract the stable UUID part from iTerm2's ITERM_SESSION_ID (w0t0p0:UUID)."""
    if not raw:
        return ""
    s = str(raw).strip()
    if ":" in s:
        s = s.split(":", 1)[1]
    return s.strip()


def sanitize_text(value: Optional[str], max_len: int = 120) -> str:
    """Strip control chars, redact obvious secrets, collapse whitespace, and truncate."""
    if not value:
        return ""
    text = _CONTROL_RE.sub(" ", str(value))
    text = " ".join(text.split())
    text = _SECRET_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", text)
    if len(text) > max_len:
        return text[: max(0, max_len - 1)].rstrip() + "…"
    return text


def read_git_branch(cwd: Optional[str]) -> str:
    """Fast git branch reader without spawning a subprocess."""
    if not cwd:
        return ""
    try:
        cur = Path(cwd).expanduser().resolve()
    except OSError:
        return ""
    for _ in range(12):
        dot_git = cur / ".git"
        if dot_git.is_dir():
            head = dot_git / "HEAD"
        elif dot_git.is_file():
            try:
                content = dot_git.read_text(encoding="utf-8", errors="ignore").strip()
            except OSError:
                return ""
            if content.startswith("gitdir:"):
                gitdir = Path(content.split(":", 1)[1].strip())
                if not gitdir.is_absolute():
                    gitdir = (cur / gitdir).resolve()
                head = gitdir / "HEAD"
            else:
                return ""
        else:
            if cur.parent == cur:
                return ""
            cur = cur.parent
            continue
        try:
            ref = head.read_text(encoding="utf-8", errors="ignore").strip()
        except OSError:
            return ""
        if ref.startswith("ref: refs/heads/"):
            return sanitize_text(ref[len("ref: refs/heads/") :], 48)
        if ref:
            return ref[:7]
        return ""
    return ""


def project_name_from_cwd(cwd: Optional[str]) -> str:
    if not cwd:
        return ""
    try:
        p = Path(cwd)
        return sanitize_text(p.name or str(p), 40)
    except Exception:
        return ""


def format_duration(seconds: float) -> str:
    secs = max(0, int(seconds))
    if secs < 60:
        return f"{secs}s"
    mins, s = divmod(secs, 60)
    if mins < 60:
        return f"{mins}m{s:02d}s" if mins < 10 else f"{mins}m"
    hours, m = divmod(mins, 60)
    if hours < 24:
        return f"{hours}h{m:02d}m"
    days, h = divmod(hours, 24)
    return f"{days}d{h}h"


def current_tty() -> str:
    for fd in (0, 1, 2):
        try:
            if os.isatty(fd):
                return os.ttyname(fd)
        except OSError:
            continue
    return ""


def _session_file_key(record: "AgentRecord") -> str:
    if record.session_id:
        base = f"sid-{record.session_id}"
    elif record.tty:
        base = f"tty-{record.tty.lstrip('/')}"
    elif record.pid:
        base = f"pid-{record.pid}"
    else:
        digest = hashlib.sha256(f"{record.agent}:{record.cwd}".encode("utf-8")).hexdigest()[:12]
        base = f"gen-{digest}"
    return _SAFE_KEY_RE.sub("_", base) + ".json"


@dataclass
class AgentRecord:
    agent: str = "custom"
    state: str = "idle"
    session_id: str = ""
    tty: str = ""
    pid: int = 0
    cwd: str = ""
    project: str = ""
    title: str = ""
    branch: str = ""
    model: str = ""
    tool: str = ""
    detail: str = ""
    task: str = ""
    subagents: int = 0
    source: str = "hook"  # "hook" | "cli" | "process"
    started_at: float = 0.0
    updated_at: float = 0.0
    state_changed_at: float = 0.0
    extra: Dict[str, Any] = field(default_factory=dict)
    history: List[Dict[str, Any]] = field(default_factory=list)

    def normalize(self) -> "AgentRecord":
        now = time.time()
        self.agent = resolve_agent(self.agent).id
        self.state = resolve_status(self.state).id
        self.session_id = normalize_session_id(self.session_id)
        self.tty = sanitize_text(self.tty, 64)
        self.cwd = sanitize_text(self.cwd, 240)
        self.project = sanitize_text(self.project or project_name_from_cwd(self.cwd), 48)
        self.title = sanitize_text(self.title, 80)
        self.branch = sanitize_text(self.branch or read_git_branch(self.cwd), 48)
        self.model = sanitize_text(self.model, 48)
        self.tool = sanitize_text(self.tool, 48)
        self.detail = sanitize_text(self.detail, 120)
        self.task = sanitize_text(self.task, 160)
        self.subagents = max(0, int(self.subagents or 0))
        self.pid = max(0, int(self.pid or 0))
        if self.started_at <= 0:
            self.started_at = now
        if self.updated_at <= 0:
            self.updated_at = now
        if self.state_changed_at <= 0:
            self.state_changed_at = self.updated_at
        if len(self.history) > MAX_HISTORY:
            self.history = self.history[-MAX_HISTORY:]
        return self

    def elapsed_seconds(self, now: Optional[float] = None) -> float:
        ref = now if now is not None else time.time()
        base = self.state_changed_at or self.updated_at or self.started_at
        return max(0.0, ref - base)

    def age_seconds(self, now: Optional[float] = None) -> float:
        ref = now if now is not None else time.time()
        return max(0.0, ref - (self.updated_at or self.started_at))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AgentRecord":
        known = cls.__dataclass_fields__.keys()
        kwargs = {k: v for k, v in data.items() if k in known}
        if not isinstance(kwargs.get("extra"), dict):
            kwargs["extra"] = {}
        if not isinstance(kwargs.get("history"), list):
            kwargs["history"] = []
        return cls(**kwargs).normalize()


class StateStore:
    """File-backed atomic state store for agent sessions."""

    def __init__(self, state_dir: Optional[Path | str] = None):
        self.state_dir = Path(state_dir) if state_dir else DEFAULT_STATE_DIR

    def ensure_dir(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.state_dir, 0o700)
        except OSError:
            pass

    def _path_for(self, record: AgentRecord) -> Path:
        return self.state_dir / _session_file_key(record)

    def get(self, session_id: str = "", tty: str = "", pid: int = 0) -> Optional[AgentRecord]:
        norm_sid = normalize_session_id(session_id)
        if norm_sid:
            candidate = self.state_dir / _session_file_key(AgentRecord(session_id=norm_sid))
            rec = self._read_file(candidate)
            if rec:
                return rec
        if tty:
            candidate = self.state_dir / _session_file_key(AgentRecord(tty=tty))
            rec = self._read_file(candidate)
            if rec:
                return rec
        for rec in self.list_all():
            if norm_sid and rec.session_id == norm_sid:
                return rec
            if tty and rec.tty == tty:
                return rec
            if pid and rec.pid == pid:
                return rec
        return None

    def upsert(
        self,
        *,
        agent: Optional[str] = None,
        state: Optional[str] = None,
        session_id: Optional[str] = None,
        tty: Optional[str] = None,
        pid: Optional[int] = None,
        cwd: Optional[str] = None,
        project: Optional[str] = None,
        title: Optional[str] = None,
        branch: Optional[str] = None,
        model: Optional[str] = None,
        tool: Optional[str] = None,
        detail: Optional[str] = None,
        task: Optional[str] = None,
        subagents: Optional[int] = None,
        source: str = "hook",
        event: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> AgentRecord:
        self.ensure_dir()
        now = time.time()
        norm_sid = normalize_session_id(
            session_id if session_id is not None else os.environ.get("ITERM_SESSION_ID", "")
        )
        eff_tty = tty if tty is not None else current_tty()
        existing = self.get(session_id=norm_sid, tty=eff_tty, pid=pid or 0)

        if existing:
            rec = existing
            prev_state = rec.state
            prev_agent = rec.agent
        else:
            rec = AgentRecord(
                session_id=norm_sid,
                tty=eff_tty,
                started_at=now,
                state_changed_at=now,
            )
            prev_state = ""
            prev_agent = ""

        if agent is not None:
            rec.agent = resolve_agent(agent).id
        if state is not None:
            rec.state = resolve_status(state).id
        if norm_sid:
            rec.session_id = norm_sid
        if eff_tty:
            rec.tty = eff_tty
        if pid is not None and pid > 0:
            rec.pid = pid
        if cwd is not None:
            rec.cwd = cwd
            rec.project = project or project_name_from_cwd(cwd)
            rec.branch = branch or read_git_branch(cwd)
        if project is not None:
            rec.project = project
        if title is not None:
            rec.title = title
        if branch is not None:
            rec.branch = branch
        if model is not None:
            rec.model = model
        if tool is not None:
            rec.tool = tool
        if detail is not None:
            rec.detail = detail
        if task is not None:
            rec.task = task
        if subagents is not None:
            rec.subagents = subagents
        if extra:
            rec.extra.update(extra)
        rec.source = source
        rec.updated_at = now
        if rec.state != prev_state or rec.agent != prev_agent or rec.state_changed_at <= 0:
            rec.state_changed_at = now

        entry_label = event or (f"{rec.state}" if rec.state != prev_state else "")
        if entry_label or (rec.detail and (not rec.history or rec.history[-1].get("detail") != rec.detail)):
            rec.history.append(
                {
                    "ts": round(now, 2),
                    "state": rec.state,
                    "event": sanitize_text(entry_label or rec.state, 32),
                    "tool": sanitize_text(rec.tool, 32),
                    "detail": sanitize_text(rec.detail, 90),
                }
            )
            rec.history = rec.history[-MAX_HISTORY:]

        rec.normalize()
        self._write_atomic(self._path_for(rec), rec)
        return rec

    def clear(self, session_id: str = "", tty: str = "", pid: int = 0) -> int:
        norm_sid = normalize_session_id(session_id)
        removed = 0
        if not self.state_dir.is_dir():
            return 0
        for path in self.state_dir.glob("*.json"):
            rec = self._read_file(path)
            if rec is None:
                continue
            match = False
            if norm_sid and rec.session_id == norm_sid:
                match = True
            elif tty and rec.tty == tty:
                match = True
            elif pid and rec.pid == pid:
                match = True
            if match:
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed

    def list_all(self, stale_ttl_seconds: Optional[int] = None, prune: bool = False) -> List[AgentRecord]:
        if not self.state_dir.is_dir():
            return []
        now = time.time()
        records: List[AgentRecord] = []
        for path in self.state_dir.glob("*.json"):
            rec = self._read_file(path)
            if rec is None:
                continue
            if stale_ttl_seconds is not None and stale_ttl_seconds > 0:
                if (now - rec.updated_at) > stale_ttl_seconds:
                    if prune:
                        try:
                            path.unlink()
                        except OSError:
                            pass
                    continue
            records.append(rec)
        # Sort by urgency, then most recently updated
        records.sort(key=lambda r: (resolve_status(r.state).priority, -r.updated_at))
        return records

    def _read_file(self, path: Path) -> Optional[AgentRecord]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        return AgentRecord.from_dict(data)

    def _write_atomic(self, target: Path, record: AgentRecord) -> None:
        payload = json.dumps(record.to_dict(), ensure_ascii=False, separators=(",", ":"))
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(self.state_dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, target)
        except OSError:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
