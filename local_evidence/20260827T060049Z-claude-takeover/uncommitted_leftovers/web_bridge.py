#!/usr/bin/env python3
"""Web Bridge Bootstrap V3.1.1.

A dependency-free local bridge core built around strict framed commands, SQLite
WAL durability, exact-once effect authorization, detached workers, immutable
artifacts, deterministic packages, replaceable transports, and explicit
empirical seams for browser and local-agent wrappers.

The module is intentionally self-contained so a weak local implementation
owner can audit and execute the factory prebuild without rediscovering state
ownership or failure semantics.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Protocol, Sequence

VERSION = "3.1.1"
PROTOCOL_VERSION = 1
COMMAND_BEGIN = "<<<WEB_BRIDGE_COMMAND_V1>>>"
COMMAND_END = "<<<END_WEB_BRIDGE_COMMAND_V1>>>"
RESULT_BEGIN = "<<<WEB_BRIDGE_RESULT_V1>>>"
RESULT_END = "<<<END_WEB_BRIDGE_RESULT_V1>>>"
UTC = dt.timezone.utc
ACTIVE_TASK_STATES = ("PREPARED", "RUNNING", "AMBIGUOUS")
TERMINAL_TASK_STATES = ("SUCCEEDED", "FAILED", "CANCELLED")
ALLOWED_ACTIONS = {
    "run_argv",
    "run_agent",
    "git_status",
    "git_diff",
    "git_checkpoint",
    "build_state_package",
    "build_prebuilt_package",
    "doctor",
}
MUTATING_ACTIONS = {
    "run_argv",
    "run_agent",
    "git_checkpoint",
    "build_state_package",
    "build_prebuilt_package",
}
DENIED_GENERIC_EXECUTABLES = {
    "sh", "bash", "dash", "zsh", "fish", "cmd", "cmd.exe", "powershell",
    "pwsh", "git", "sudo", "su", "ssh", "scp", "curl", "wget",
}
TRANSITIONS = {
    "PREPARED": {"RUNNING", "FAILED", "CANCELLED", "AMBIGUOUS"},
    "RUNNING": {"SUCCEEDED", "FAILED", "CANCELLED", "AMBIGUOUS"},
    "AMBIGUOUS": {"SUCCEEDED", "FAILED", "CANCELLED"},
    "SUCCEEDED": set(),
    "FAILED": set(),
    "CANCELLED": set(),
}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class BridgeError(RuntimeError):
    code = "BRIDGE_ERROR"


class ContractError(BridgeError):
    code = "CONTRACT_ERROR"


class SecurityError(BridgeError):
    code = "SECURITY_ERROR"


class StateError(BridgeError):
    code = "STATE_ERROR"


class CapacityError(BridgeError):
    code = "CAPACITY_ERROR"


class AmbiguousEffectError(BridgeError):
    code = "AMBIGUOUS_EFFECT"


def utcnow() -> str:
    return dt.datetime.now(UTC).isoformat().replace("+00:00", "Z")


def parse_utc(value: str, field: str) -> dt.datetime:
    if not isinstance(value, str):
        raise ContractError(f"{field} must be an RFC3339 string")
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError(f"{field} is not RFC3339") from exc
    if parsed.tzinfo is None:
        raise ContractError(f"{field} must include timezone")
    return parsed.astimezone(UTC)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise


def atomic_json(path: Path, value: Any) -> None:
    atomic_write(path, (canonical_json(value) + "\n").encode("utf-8"))


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ContractError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def strict_json_loads(text: str) -> Any:
    def reject_constant(value: str) -> None:
        raise ContractError(f"non-finite JSON number is forbidden: {value}")

    try:
        return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=reject_constant)
    except ContractError:
        raise
    except json.JSONDecodeError as exc:
        raise ContractError(f"invalid JSON at line {exc.lineno} column {exc.colno}") from exc


def extract_single_frame(text: str, begin: str, end: str) -> str:
    if not isinstance(text, str):
        raise ContractError("frame input must be text")
    if text.count(begin) != 1 or text.count(end) != 1:
        raise ContractError("exactly one complete frame is required")
    start = text.find(begin)
    stop = text.find(end)
    if stop < start:
        raise ContractError("frame markers are reversed")
    before = text[:start]
    body_start = start + len(begin)
    body = text[body_start:stop]
    after = text[stop + len(end):]
    if before.strip() or after.strip():
        raise ContractError("non-whitespace outside the frame is forbidden")
    if begin in body or end in body:
        raise ContractError("nested frame markers are forbidden")
    if not body.strip():
        raise ContractError("empty frame")
    return body.strip()


def require_id(value: Any, field: str) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise ContractError(f"{field} must match {ID_RE.pattern}")
    return value


def require_object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ContractError(f"{field} must be an object")
    return value


def reject_unknown(obj: Mapping[str, Any], allowed: set[str], where: str) -> None:
    unknown = set(obj) - allowed
    if unknown:
        raise ContractError(f"unknown {where} fields: {sorted(unknown)}")


@dataclasses.dataclass(frozen=True)
class CommandEnvelope:
    protocol_version: int
    command_id: str
    project_id: str
    conversation_id: str
    action: str
    payload: dict[str, Any]
    idempotency_key: str
    issued_at: str
    deadline: str
    preconditions: dict[str, Any]
    source: dict[str, Any]

    @classmethod
    def parse_frame(cls, text: str) -> "CommandEnvelope":
        body = extract_single_frame(text, COMMAND_BEGIN, COMMAND_END)
        obj = strict_json_loads(body)
        if not isinstance(obj, dict):
            raise ContractError("command envelope must be an object")
        return cls.from_object(obj)

    @classmethod
    def from_object(cls, obj: Mapping[str, Any]) -> "CommandEnvelope":
        allowed = {
            "protocol_version", "command_id", "project_id", "conversation_id",
            "action", "payload", "idempotency_key", "issued_at", "deadline",
            "preconditions", "source",
        }
        reject_unknown(obj, allowed, "command")
        missing = allowed - set(obj)
        if missing:
            raise ContractError(f"missing command fields: {sorted(missing)}")
        if obj["protocol_version"] != PROTOCOL_VERSION:
            raise ContractError("unsupported protocol_version")
        action = require_id(obj["action"], "action")
        if action not in ALLOWED_ACTIONS:
            raise ContractError(f"unsupported action: {action}")
        issued_at = parse_utc(obj["issued_at"], "issued_at")
        deadline = parse_utc(obj["deadline"], "deadline")
        if deadline <= issued_at:
            raise ContractError("deadline must be after issued_at")
        return cls(
            protocol_version=PROTOCOL_VERSION,
            command_id=require_id(obj["command_id"], "command_id"),
            project_id=require_id(obj["project_id"], "project_id"),
            conversation_id=require_id(obj["conversation_id"], "conversation_id"),
            action=action,
            payload=require_object(obj["payload"], "payload"),
            idempotency_key=require_id(obj["idempotency_key"], "idempotency_key"),
            issued_at=obj["issued_at"],
            deadline=obj["deadline"],
            preconditions=require_object(obj["preconditions"], "preconditions"),
            source=require_object(obj["source"], "source"),
        )

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    def semantic_identity_projection(self) -> dict[str, Any]:
        normalized_source = {
            key: value for key, value in self.source.items() if key != "message_id"
        }
        return {
            "protocol_version": self.protocol_version,
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "action": self.action,
            "payload": self.payload,
            "idempotency_key": self.idempotency_key,
            "preconditions": self.preconditions,
            "source": normalized_source,
        }

    @property
    def semantic_digest(self) -> str:
        projection = self.semantic_identity_projection()
        return sha256_bytes(canonical_json(projection).encode("utf-8"))

    def assert_not_expired(self, now: dt.datetime | None = None) -> None:
        now = now or dt.datetime.now(UTC)
        if now > parse_utc(self.deadline, "deadline"):
            raise ContractError("command deadline has expired")

    def framed(self) -> str:
        return f"{COMMAND_BEGIN}\n{canonical_json(self.as_dict())}\n{COMMAND_END}"


@dataclasses.dataclass(frozen=True)
class EffectRequest:
    protocol_version: int
    effect_key: str
    task_id: str
    project_id: str
    action: str
    payload: dict[str, Any]
    project_root: str
    state_dir: str
    timeout_seconds: int
    command_allowlist: list[str]
    environment_allowlist: list[str]
    agent_adapters: dict[str, Any]
    created_at: str

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, obj: Mapping[str, Any]) -> "EffectRequest":
        allowed = {f.name for f in dataclasses.fields(cls)}
        reject_unknown(obj, allowed, "effect request")
        missing = allowed - set(obj)
        if missing:
            raise ContractError(f"missing effect request fields: {sorted(missing)}")
        if obj["protocol_version"] != PROTOCOL_VERSION:
            raise ContractError("unsupported effect request protocol")
        timeout = obj["timeout_seconds"]
        if not isinstance(timeout, int) or not 1 <= timeout <= 86400:
            raise ContractError("timeout_seconds outside 1..86400")
        return cls(
            protocol_version=PROTOCOL_VERSION,
            effect_key=require_id(obj["effect_key"], "effect_key"),
            task_id=require_id(obj["task_id"], "task_id"),
            project_id=require_id(obj["project_id"], "project_id"),
            action=require_id(obj["action"], "action"),
            payload=require_object(obj["payload"], "payload"),
            project_root=str(obj["project_root"]),
            state_dir=str(obj["state_dir"]),
            timeout_seconds=timeout,
            command_allowlist=list(obj["command_allowlist"]),
            environment_allowlist=list(obj["environment_allowlist"]),
            agent_adapters=require_object(obj["agent_adapters"], "agent_adapters"),
            created_at=str(obj["created_at"]),
        )


@dataclasses.dataclass(frozen=True)
class EffectResult:
    protocol_version: int
    effect_key: str
    task_id: str
    status: str
    started_at: str
    finished_at: str
    exit_code: int | None
    stdout_artifact: str | None
    stderr_artifact: str | None
    data: dict[str, Any]
    error: dict[str, Any] | None

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, obj: Mapping[str, Any]) -> "EffectResult":
        allowed = {f.name for f in dataclasses.fields(cls)}
        reject_unknown(obj, allowed, "effect result")
        missing = allowed - set(obj)
        if missing:
            raise ContractError(f"missing effect result fields: {sorted(missing)}")
        if obj["protocol_version"] != PROTOCOL_VERSION:
            raise ContractError("unsupported effect result protocol")
        if obj["status"] not in {"SUCCEEDED", "FAILED", "CANCELLED"}:
            raise ContractError("invalid terminal result status")
        return cls(**dict(obj))

    def framed(self) -> str:
        return f"{RESULT_BEGIN}\n{canonical_json(self.as_dict())}\n{RESULT_END}"


@dataclasses.dataclass(frozen=True)
class BridgeConfig:
    state_dir: Path
    artifact_dir: Path
    allowed_project_roots: tuple[Path, ...]
    command_allowlist: tuple[str, ...]
    environment_allowlist: tuple[str, ...]
    protected_branches: tuple[str, ...]
    effect_timeout_seconds: int
    agent_adapters: dict[str, Any]
    web: dict[str, Any]

    @classmethod
    def default(cls, home: Path | None = None) -> "BridgeConfig":
        home = (home or Path.home()).resolve()
        state = home / ".local" / "state" / "web-bridge"
        return cls(
            state_dir=state,
            artifact_dir=state / "artifacts",
            allowed_project_roots=(home,),
            command_allowlist=("python3", "python", "pytest", "make", "node", "npm"),
            environment_allowlist=("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR"),
            protected_branches=("main", "master"),
            effect_timeout_seconds=3600,
            agent_adapters={},
            web={"transport": "spool", "dry_run": True},
        )

    @classmethod
    def from_toml(cls, path: Path) -> "BridgeConfig":
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        reject_unknown(data, {"bridge", "security", "agents", "web"}, "config")
        bridge = require_object(data.get("bridge", {}), "bridge")
        security = require_object(data.get("security", {}), "security")
        home = Path(os.path.expanduser(str(bridge.get("home", Path.home())))).resolve()
        state = Path(os.path.expanduser(str(bridge.get("state_dir", home / ".local/state/web-bridge")))).resolve()
        artifact = Path(os.path.expanduser(str(bridge.get("artifact_dir", state / "artifacts")))).resolve()
        roots = tuple(Path(os.path.expanduser(str(p))).resolve() for p in security.get("allowed_project_roots", [str(home)]))
        timeout = int(bridge.get("effect_timeout_seconds", 3600))
        if not 1 <= timeout <= 86400:
            raise ContractError("effect_timeout_seconds outside 1..86400")
        return cls(
            state_dir=state,
            artifact_dir=artifact,
            allowed_project_roots=roots,
            command_allowlist=tuple(str(x) for x in security.get("command_allowlist", ["python3", "python", "pytest", "make", "node", "npm"])),
            environment_allowlist=tuple(str(x) for x in security.get("environment_allowlist", ["PATH", "HOME", "LANG", "LC_ALL", "TMPDIR"])),
            protected_branches=tuple(str(x) for x in security.get("protected_branches", ["main", "master"])),
            effect_timeout_seconds=timeout,
            agent_adapters=require_object(data.get("agents", {}), "agents"),
            web=require_object(data.get("web", {"transport": "spool", "dry_run": True}), "web"),
        )

    @property
    def database_path(self) -> Path:
        return self.state_dir / "bridge.sqlite3"


def _iter_components(path: Path) -> Iterator[Path]:
    current = Path(path.anchor) if path.is_absolute() else Path()
    for part in path.parts[1:] if path.is_absolute() else path.parts:
        current = current / part
        yield current


def reject_symlink_components(path: Path) -> None:
    for component in _iter_components(path.absolute()):
        if component.exists() and component.is_symlink():
            raise SecurityError(f"symlink component forbidden: {component}")


def resolve_contained(root: Path, candidate: str | Path, *, must_exist: bool = False) -> Path:
    root = root.resolve(strict=True)
    raw = Path(candidate)
    path = raw if raw.is_absolute() else root / raw
    reject_symlink_components(path)
    resolved = path.resolve(strict=must_exist)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise SecurityError(f"path escapes authorized root: {candidate}") from exc
    return resolved


def authorize_project_root(root: Path, allowed_roots: Sequence[Path]) -> Path:
    root = root.resolve(strict=True)
    for allowed in allowed_roots:
        try:
            root.relative_to(allowed.resolve(strict=True))
            reject_symlink_components(root)
            return root
        except ValueError:
            continue
    raise SecurityError(f"project root is outside allowed roots: {root}")


def sanitized_environment(allowlist: Sequence[str], additions: Mapping[str, str] | None = None) -> dict[str, str]:
    env = {key: os.environ[key] for key in allowlist if key in os.environ}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.setdefault("LANG", "C.UTF-8")
    for key in list(env):
        upper = key.upper()
        if any(marker in upper for marker in ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "AWS_", "AZURE_", "GOOGLE_", "GITHUB_", "GH_")):
            env.pop(key, None)
    if additions:
        for key, value in additions.items():
            if key not in allowlist:
                raise SecurityError(f"environment key is not allowlisted: {key}")
            env[key] = str(value)
    return env


def validate_argv(argv: Any, allowlist: Sequence[str]) -> list[str]:
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) and x for x in argv):
        raise ContractError("argv must be a non-empty array of strings")
    executable = Path(argv[0]).name.lower()
    if executable in DENIED_GENERIC_EXECUTABLES:
        raise SecurityError(f"generic execution of {executable!r} is forbidden")
    allowed = {Path(x).name for x in allowlist}
    if executable not in allowed:
        raise SecurityError(f"executable is not allowlisted: {executable}")
    if any("\x00" in arg for arg in argv):
        raise SecurityError("NUL in argv")
    return argv


class ArtifactStore:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, digest: str) -> Path:
        if not HEX64_RE.fullmatch(digest):
            raise ContractError("invalid artifact digest")
        return self.root / digest[:2] / digest[2:]

    def put_bytes(self, data: bytes) -> str:
        digest = sha256_bytes(data)
        target = self._path(digest)
        if target.exists():
            if sha256_file(target) != digest:
                raise StateError(f"artifact corruption at {target}")
            return digest
        atomic_write(target, data, mode=0o600)
        if sha256_file(target) != digest:
            raise StateError("artifact write verification failed")
        return digest

    def put_text(self, text: str) -> str:
        return self.put_bytes(text.encode("utf-8"))

    def get_bytes(self, digest: str) -> bytes:
        path = self._path(digest)
        data = path.read_bytes()
        if sha256_bytes(data) != digest:
            raise StateError(f"artifact corruption detected: {digest}")
        return data

    def verify_all(self) -> list[str]:
        bad: list[str] = []
        for prefix in self.root.iterdir() if self.root.exists() else []:
            if not prefix.is_dir() or len(prefix.name) != 2:
                continue
            for item in prefix.iterdir():
                digest = prefix.name + item.name
                if not HEX64_RE.fullmatch(digest) or not item.is_file() or sha256_file(item) != digest:
                    bad.append(str(item))
        return bad


class Store:
    SCHEMA_VERSION = 1

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, isolation_level=None, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA busy_timeout=30000")
        self.migrate()

    def close(self) -> None:
        self.connection.close()

    @contextlib.contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield self.connection
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        else:
            self.connection.execute("COMMIT")

    def migrate(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS schema_meta(
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS projects(
                project_id TEXT PRIMARY KEY,
                root TEXT NOT NULL UNIQUE,
                checkpoint_branch TEXT NOT NULL,
                protected_branches_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS conversations(
                conversation_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(project_id),
                logical_key TEXT NOT NULL,
                transport_session_id TEXT,
                physical_locator TEXT,
                generation INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tasks(
                task_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(project_id),
                conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
                command_id TEXT NOT NULL UNIQUE,
                semantic_digest TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                action TEXT NOT NULL,
                envelope_json TEXT NOT NULL,
                state TEXT NOT NULL,
                effect_key TEXT NOT NULL UNIQUE,
                result_json TEXT,
                ambiguity_reason TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, semantic_digest),
                UNIQUE(project_id, idempotency_key)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_task_per_project
                ON tasks(project_id)
                WHERE state IN ('PREPARED','RUNNING','AMBIGUOUS');
            CREATE TABLE IF NOT EXISTS effects(
                effect_key TEXT PRIMARY KEY,
                task_id TEXT NOT NULL UNIQUE REFERENCES tasks(task_id),
                state TEXT NOT NULL,
                request_path TEXT NOT NULL,
                started_path TEXT NOT NULL,
                result_path TEXT NOT NULL,
                pid INTEGER,
                boot_id TEXT,
                start_ticks INTEGER,
                attempt INTEGER NOT NULL DEFAULT 0,
                terminal_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS observations(
                observation_id TEXT PRIMARY KEY,
                task_id TEXT REFERENCES tasks(task_id),
                kind TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS outbox(
                message_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(task_id),
                conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
                payload_json TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'PENDING',
                attempts INTEGER NOT NULL DEFAULT 0,
                ack_token TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                sent_at TEXT,
                acked_at TEXT
            );
            CREATE TABLE IF NOT EXISTS checkpoints(
                checkpoint_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(project_id),
                task_id TEXT REFERENCES tasks(task_id),
                git_head TEXT,
                git_tree TEXT,
                branch TEXT,
                metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS packages(
                package_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(project_id),
                kind TEXT NOT NULL,
                artifact_digest TEXT NOT NULL,
                manifest_digest TEXT NOT NULL,
                source_head TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS endpoints(
                endpoint_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                capacity INTEGER NOT NULL CHECK(capacity >= 0),
                inflight INTEGER NOT NULL DEFAULT 0 CHECK(inflight >= 0),
                health TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS endpoint_leases(
                lease_id TEXT PRIMARY KEY,
                endpoint_id TEXT NOT NULL REFERENCES endpoints(endpoint_id),
                task_id TEXT NOT NULL,
                state TEXT NOT NULL,
                created_at TEXT NOT NULL,
                released_at TEXT
            );
            CREATE TABLE IF NOT EXISTS transport_sessions(
                session_id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
                provider TEXT NOT NULL,
                physical_locator TEXT,
                generation INTEGER NOT NULL,
                status TEXT NOT NULL,
                observed_at TEXT NOT NULL
            );
            """
        )
        with self.transaction() as tx:
            tx.execute(
                "INSERT INTO schema_meta(key,value) VALUES('schema_version',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(self.SCHEMA_VERSION),),
            )

    def register_project(self, project_id: str, root: Path, checkpoint_branch: str, protected: Sequence[str]) -> None:
        require_id(project_id, "project_id")
        require_id(checkpoint_branch.replace("/", ":"), "checkpoint_branch")
        now = utcnow()
        with self.transaction() as tx:
            tx.execute(
                "INSERT INTO projects(project_id,root,checkpoint_branch,protected_branches_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET "
                "root=excluded.root,checkpoint_branch=excluded.checkpoint_branch,"
                "protected_branches_json=excluded.protected_branches_json,updated_at=excluded.updated_at",
                (project_id, str(root), checkpoint_branch, canonical_json(list(protected)), now, now),
            )

    def project(self, project_id: str) -> sqlite3.Row:
        row = self.connection.execute("SELECT * FROM projects WHERE project_id=?", (project_id,)).fetchone()
        if row is None:
            raise StateError(f"unknown project: {project_id}")
        return row

    def accept(self, command: CommandEnvelope, effects_dir: Path) -> dict[str, Any]:
        command.assert_not_expired()
        self.project(command.project_id)
        now = utcnow()
        with self.transaction() as tx:
            duplicate = tx.execute(
                "SELECT * FROM tasks WHERE project_id=? AND (idempotency_key=? OR semantic_digest=?)",
                (command.project_id, command.idempotency_key, command.semantic_digest),
            ).fetchone()
            if duplicate is not None:
                return {"accepted": False, "duplicate": True, "task": dict(duplicate)}
            active = tx.execute(
                "SELECT task_id,state FROM tasks WHERE project_id=? AND state IN ('PREPARED','RUNNING','AMBIGUOUS')",
                (command.project_id,),
            ).fetchone()
            if active is not None:
                raise CapacityError(f"project already has active task {active['task_id']} in {active['state']}")
            tx.execute(
                "INSERT INTO conversations(conversation_id,project_id,logical_key,created_at,updated_at) "
                "VALUES(?,?,?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET updated_at=excluded.updated_at",
                (command.conversation_id, command.project_id, command.conversation_id, now, now),
            )
            task_id = "task-" + uuid.uuid4().hex
            effect_key = "effect-" + sha256_bytes(
                f"{command.project_id}:{command.action}:{command.semantic_digest}".encode("utf-8")
            )[:48]
            effect_root = effects_dir / effect_key
            request_path = effect_root / "request.json"
            started_path = effect_root / "started.json"
            result_path = effect_root / "result.json"
            tx.execute(
                "INSERT INTO tasks(task_id,project_id,conversation_id,command_id,semantic_digest,idempotency_key,"
                "action,envelope_json,state,effect_key,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    task_id, command.project_id, command.conversation_id, command.command_id,
                    command.semantic_digest, command.idempotency_key, command.action,
                    canonical_json(command.as_dict()), "PREPARED", effect_key, now, now,
                ),
            )
            tx.execute(
                "INSERT INTO effects(effect_key,task_id,state,request_path,started_path,result_path,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (effect_key, task_id, "PREPARED", str(request_path), str(started_path), str(result_path), now, now),
            )
            task = tx.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            return {"accepted": True, "duplicate": False, "task": dict(task)}

    def transition(self, task_id: str, target: str, *, result: Mapping[str, Any] | None = None, reason: str | None = None) -> None:
        with self.transaction() as tx:
            row = tx.execute("SELECT state FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            if row is None:
                raise StateError(f"unknown task: {task_id}")
            current = row["state"]
            if target not in TRANSITIONS.get(current, set()):
                raise StateError(f"illegal task transition {current}->{target}")
            tx.execute(
                "UPDATE tasks SET state=?,result_json=?,ambiguity_reason=?,updated_at=? WHERE task_id=?",
                (target, canonical_json(result) if result is not None else None, reason, utcnow(), task_id),
            )

    def task(self, task_id: str) -> sqlite3.Row:
        row = self.connection.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise StateError(f"unknown task: {task_id}")
        return row

    def effect(self, effect_key: str) -> sqlite3.Row:
        row = self.connection.execute("SELECT * FROM effects WHERE effect_key=?", (effect_key,)).fetchone()
        if row is None:
            raise StateError(f"unknown effect: {effect_key}")
        return row

    def pending_effects(self) -> list[sqlite3.Row]:
        return list(self.connection.execute("SELECT * FROM effects WHERE state IN ('PREPARED','LAUNCHING','RUNNING') ORDER BY created_at"))

    def mark_effect_running(self, effect_key: str, started: Mapping[str, Any]) -> None:
        with self.transaction() as tx:
            effect = tx.execute("SELECT * FROM effects WHERE effect_key=?", (effect_key,)).fetchone()
            if effect is None:
                raise StateError(f"unknown effect: {effect_key}")
            task = tx.execute("SELECT state FROM tasks WHERE task_id=?", (effect["task_id"],)).fetchone()
            if task["state"] == "PREPARED":
                tx.execute("UPDATE tasks SET state='RUNNING',updated_at=? WHERE task_id=?", (utcnow(), effect["task_id"]))
            tx.execute(
                "UPDATE effects SET state='RUNNING',pid=?,boot_id=?,start_ticks=?,attempt=attempt+1,updated_at=? "
                "WHERE effect_key=?",
                (started.get("pid"), started.get("boot_id"), started.get("start_ticks"), utcnow(), effect_key),
            )

    def mark_ambiguous(self, effect_key: str, reason: str) -> None:
        with self.transaction() as tx:
            effect = tx.execute("SELECT task_id,state FROM effects WHERE effect_key=?", (effect_key,)).fetchone()
            if effect is None:
                raise StateError(f"unknown effect: {effect_key}")
            tx.execute("UPDATE effects SET state='AMBIGUOUS',updated_at=? WHERE effect_key=?", (utcnow(), effect_key))
            tx.execute(
                "UPDATE tasks SET state='AMBIGUOUS',ambiguity_reason=?,updated_at=? WHERE task_id=? AND state IN ('PREPARED','RUNNING')",
                (reason, utcnow(), effect["task_id"]),
            )

    def complete_effect(self, result: EffectResult) -> str:
        with self.transaction() as tx:
            effect = tx.execute("SELECT * FROM effects WHERE effect_key=?", (result.effect_key,)).fetchone()
            if effect is None:
                raise StateError(f"unknown effect: {result.effect_key}")
            if effect["task_id"] != result.task_id:
                raise StateError("result task_id does not match effect")
            task = tx.execute("SELECT * FROM tasks WHERE task_id=?", (result.task_id,)).fetchone()
            if task["state"] in TERMINAL_TASK_STATES:
                prior = json.loads(task["result_json"])
                if canonical_json(prior) != canonical_json(result.as_dict()):
                    raise StateError("conflicting terminal result")
                existing = tx.execute("SELECT message_id FROM outbox WHERE task_id=?", (result.task_id,)).fetchone()
                return existing["message_id"]
            if result.status not in TRANSITIONS.get(task["state"], set()):
                raise StateError(f"result cannot resolve task in {task['state']}")
            now = utcnow()
            payload = result.as_dict()
            tx.execute(
                "UPDATE effects SET state=?,terminal_json=?,updated_at=? WHERE effect_key=?",
                (result.status, canonical_json(payload), now, result.effect_key),
            )
            tx.execute(
                "UPDATE tasks SET state=?,result_json=?,ambiguity_reason=NULL,updated_at=? WHERE task_id=?",
                (result.status, canonical_json(payload), now, result.task_id),
            )
            message_id = "msg-" + uuid.uuid4().hex
            ack_token = "ack-" + uuid.uuid4().hex
            result_envelope = {
                "protocol_version": PROTOCOL_VERSION,
                "message_id": message_id,
                "task_id": result.task_id,
                "command_id": task["command_id"],
                "project_id": task["project_id"],
                "conversation_id": task["conversation_id"],
                "status": result.status,
                "result": payload,
                "ack_token": ack_token,
                "created_at": now,
            }
            tx.execute(
                "INSERT INTO outbox(message_id,task_id,conversation_id,payload_json,state,ack_token,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (message_id, result.task_id, task["conversation_id"], canonical_json(result_envelope), "PENDING", ack_token, now),
            )
            return message_id

    def outbox_pending(self, limit: int = 100) -> list[sqlite3.Row]:
        return list(self.connection.execute(
            "SELECT * FROM outbox WHERE state IN ('PENDING','SENT') ORDER BY created_at LIMIT ?", (limit,)
        ))

    def mark_sent(self, message_id: str) -> None:
        with self.transaction() as tx:
            tx.execute(
                "UPDATE outbox SET state=CASE WHEN state='ACKED' THEN state ELSE 'SENT' END,"
                "attempts=attempts+1,sent_at=COALESCE(sent_at,?) WHERE message_id=?",
                (utcnow(), message_id),
            )

    def acknowledge(self, ack_token: str) -> bool:
        with self.transaction() as tx:
            row = tx.execute("SELECT message_id,state FROM outbox WHERE ack_token=?", (ack_token,)).fetchone()
            if row is None:
                return False
            if row["state"] != "ACKED":
                tx.execute("UPDATE outbox SET state='ACKED',acked_at=? WHERE ack_token=?", (utcnow(), ack_token))
            return True

    def rotate_transport(self, conversation_id: str, provider: str, locator: str | None) -> str:
        with self.transaction() as tx:
            conv = tx.execute("SELECT generation FROM conversations WHERE conversation_id=?", (conversation_id,)).fetchone()
            if conv is None:
                raise StateError(f"unknown conversation: {conversation_id}")
            generation = int(conv["generation"]) + 1
            session_id = "session-" + uuid.uuid4().hex
            tx.execute("UPDATE transport_sessions SET status='REPLACED' WHERE conversation_id=? AND status='ACTIVE'", (conversation_id,))
            tx.execute(
                "INSERT INTO transport_sessions(session_id,conversation_id,provider,physical_locator,generation,status,observed_at) "
                "VALUES(?,?,?,?,?,'ACTIVE',?)",
                (session_id, conversation_id, provider, locator, generation, utcnow()),
            )
            tx.execute(
                "UPDATE conversations SET transport_session_id=?,physical_locator=?,generation=?,updated_at=? WHERE conversation_id=?",
                (session_id, locator, generation, utcnow(), conversation_id),
            )
            return session_id

    def observe(self, kind: str, payload: Mapping[str, Any], task_id: str | None = None) -> str:
        observation_id = "obs-" + uuid.uuid4().hex
        with self.transaction() as tx:
            tx.execute(
                "INSERT INTO observations(observation_id,task_id,kind,payload_json,created_at) VALUES(?,?,?,?,?)",
                (observation_id, task_id, kind, canonical_json(payload), utcnow()),
            )
        return observation_id

    def set_endpoint(self, endpoint_id: str, kind: str, capacity: int, health: str, metadata: Mapping[str, Any] | None = None) -> None:
        if capacity < 0 or health not in {"GREEN", "YELLOW", "RED", "UNKNOWN"}:
            raise ContractError("invalid endpoint capacity/health")
        with self.transaction() as tx:
            tx.execute(
                "INSERT INTO endpoints(endpoint_id,kind,capacity,inflight,health,metadata_json,updated_at) "
                "VALUES(?,?,?,0,?,?,?) ON CONFLICT(endpoint_id) DO UPDATE SET kind=excluded.kind,"
                "capacity=excluded.capacity,health=excluded.health,metadata_json=excluded.metadata_json,updated_at=excluded.updated_at",
                (endpoint_id, kind, capacity, health, canonical_json(metadata or {}), utcnow()),
            )

    def acquire_endpoint(self, kind: str, task_id: str) -> dict[str, Any]:
        with self.transaction() as tx:
            row = tx.execute(
                "SELECT * FROM endpoints WHERE kind=? AND health='GREEN' AND inflight < capacity "
                "ORDER BY CAST(inflight AS REAL)/CASE WHEN capacity=0 THEN 1 ELSE capacity END,endpoint_id LIMIT 1",
                (kind,),
            ).fetchone()
            if row is None:
                raise CapacityError(f"no GREEN capacity for endpoint kind {kind}")
            lease_id = "lease-" + uuid.uuid4().hex
            tx.execute("UPDATE endpoints SET inflight=inflight+1,updated_at=? WHERE endpoint_id=?", (utcnow(), row["endpoint_id"]))
            tx.execute(
                "INSERT INTO endpoint_leases(lease_id,endpoint_id,task_id,state,created_at) VALUES(?,?,?,'ACTIVE',?)",
                (lease_id, row["endpoint_id"], task_id, utcnow()),
            )
            return {"lease_id": lease_id, "endpoint": dict(row)}

    def release_endpoint(self, lease_id: str) -> bool:
        with self.transaction() as tx:
            lease = tx.execute("SELECT * FROM endpoint_leases WHERE lease_id=?", (lease_id,)).fetchone()
            if lease is None:
                return False
            if lease["state"] == "RELEASED":
                return True
            tx.execute("UPDATE endpoint_leases SET state='RELEASED',released_at=? WHERE lease_id=?", (utcnow(), lease_id))
            tx.execute(
                "UPDATE endpoints SET inflight=CASE WHEN inflight>0 THEN inflight-1 ELSE 0 END,updated_at=? WHERE endpoint_id=?",
                (utcnow(), lease["endpoint_id"]),
            )
            return True

    def record_package(self, project_id: str, kind: str, artifact_digest: str, manifest_digest: str, source_head: str | None) -> str:
        package_id = "pkg-" + uuid.uuid4().hex
        with self.transaction() as tx:
            tx.execute(
                "INSERT INTO packages(package_id,project_id,kind,artifact_digest,manifest_digest,source_head,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (package_id, project_id, kind, artifact_digest, manifest_digest, source_head, utcnow()),
            )
        return package_id

class GitAdapter:
    def __init__(self, root: Path, environment_allowlist: Sequence[str] = ("PATH", "HOME", "LANG")):
        self.root = root.resolve(strict=True)
        self.environment_allowlist = environment_allowlist
        self._run(["rev-parse", "--is-inside-work-tree"])

    def _run(self, args: Sequence[str], *, timeout: int = 120, check: bool = True) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(
            ["git", "-C", str(self.root), *args],
            shell=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            env=sanitized_environment(self.environment_allowlist),
        )
        if check and proc.returncode != 0:
            raise StateError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
        return proc

    def branch(self) -> str:
        return self._run(["branch", "--show-current"]).stdout.strip()

    def head(self) -> str:
        return self._run(["rev-parse", "HEAD"]).stdout.strip()

    def tree(self) -> str:
        return self._run(["rev-parse", "HEAD^{tree}"]).stdout.strip()

    def status(self) -> dict[str, Any]:
        porcelain = self._run(["status", "--porcelain=v1", "--untracked-files=all"]).stdout
        return {
            "branch": self.branch(),
            "head": self.head(),
            "tree": self.tree(),
            "clean": not bool(porcelain.strip()),
            "porcelain": porcelain.splitlines(),
        }

    def diff(self, staged: bool = False) -> str:
        args = ["diff", "--no-ext-diff", "--binary"]
        if staged:
            args.append("--cached")
        return self._run(args).stdout

    def assert_checkpoint_branch(self, checkpoint_branch: str, protected: Sequence[str]) -> None:
        branch = self.branch()
        if branch in set(protected):
            raise SecurityError(f"protected branch mutation forbidden: {branch}")
        if branch != checkpoint_branch:
            raise SecurityError(f"mutation requires checkpoint branch {checkpoint_branch}, current={branch}")

    def checkpoint(self, checkpoint_branch: str, protected: Sequence[str], paths: Sequence[str], message: str) -> dict[str, Any]:
        self.assert_checkpoint_branch(checkpoint_branch, protected)
        if not isinstance(message, str) or not message.strip() or len(message) > 240:
            raise ContractError("checkpoint message must be 1..240 characters")
        if not paths:
            raise ContractError("checkpoint paths must be non-empty")
        safe_paths: list[str] = []
        for raw in paths:
            target = resolve_contained(self.root, raw, must_exist=False)
            safe_paths.append(str(target.relative_to(self.root)))
        self._run(["add", "--", *safe_paths])
        if self._run(["diff", "--cached", "--quiet"], check=False).returncode == 0:
            raise StateError("checkpoint has no staged changes")
        self._run(["commit", "-m", message])
        return self.status()

    def source_manifest(self, tracked_only: bool = True) -> dict[str, Any]:
        if tracked_only:
            output = self._run(["ls-files", "-z"]).stdout
            rels = [x for x in output.split("\x00") if x]
        else:
            rels = [str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts]
        files: list[dict[str, Any]] = []
        for rel in sorted(rels):
            raw = self.root / rel
            if raw.is_symlink():
                raise SecurityError(f"tracked symlink forbidden: {rel}")
            path = resolve_contained(self.root, rel, must_exist=True)
            if path.is_file():
                files.append({"path": rel.replace(os.sep, "/"), "sha256": sha256_file(path), "size": path.stat().st_size})
        manifest = {
            "schema": "web-bridge-source-manifest/v1",
            "generated_at": utcnow(),
            "git_head": self.head(),
            "git_tree": self.tree(),
            "files": files,
        }
        manifest["manifest_sha256"] = sha256_bytes(canonical_json(manifest).encode("utf-8"))
        return manifest


def safe_zip_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members = archive.infolist()
    seen: set[str] = set()
    for info in members:
        name = info.filename.replace("\\", "/")
        pure = Path(name)
        if name.startswith("/") or pure.is_absolute() or ".." in pure.parts or "\x00" in name:
            raise SecurityError(f"unsafe ZIP member: {name}")
        if name in seen:
            raise SecurityError(f"duplicate ZIP member: {name}")
        seen.add(name)
        unix_mode = (info.external_attr >> 16) & 0o170000
        if unix_mode == 0o120000:
            raise SecurityError(f"ZIP symlink forbidden: {name}")
    return members


def deterministic_zip(entries: Mapping[str, bytes], output: Path) -> dict[str, Any]:
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest_files: list[dict[str, Any]] = []
    normalized: dict[str, bytes] = {}
    for name, data in entries.items():
        name = name.replace("\\", "/")
        if name.startswith("/") or ".." in Path(name).parts or not name:
            raise SecurityError(f"unsafe package path: {name}")
        if name in normalized:
            raise StateError(f"duplicate package path: {name}")
        normalized[name] = data
        manifest_files.append({"path": name, "sha256": sha256_bytes(data), "size": len(data)})
    manifest = {
        "schema": "web-bridge-package-manifest/v1",
        "files": sorted(manifest_files, key=lambda x: x["path"]),
    }
    manifest_bytes = (canonical_json(manifest) + "\n").encode("utf-8")
    normalized["MANIFEST.json"] = manifest_bytes
    fd, tmp_name = tempfile.mkstemp(prefix=f".{output.name}.", dir=output.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name in sorted(normalized):
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, normalized[name])
        os.replace(tmp, output)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise
    return {
        "path": str(output),
        "sha256": sha256_file(output),
        "manifest_sha256": sha256_bytes(manifest_bytes),
        "entries": len(normalized),
    }


def verify_deterministic_package(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path, "r") as archive:
        members = safe_zip_members(archive)
        names = {i.filename for i in members}
        if "MANIFEST.json" not in names:
            raise StateError("package manifest missing")
        manifest = strict_json_loads(archive.read("MANIFEST.json").decode("utf-8"))
        for item in manifest.get("files", []):
            data = archive.read(item["path"])
            if sha256_bytes(data) != item["sha256"] or len(data) != item["size"]:
                raise StateError(f"package member mismatch: {item['path']}")
        return {"sha256": sha256_file(path), "members": len(members), "verified": True}


class PackageBuilder:
    def __init__(self, config: BridgeConfig, store: Store, artifacts: ArtifactStore):
        self.config = config
        self.store = store
        self.artifacts = artifacts

    def build_state_package(self, project_id: str, output: Path) -> dict[str, Any]:
        project = self.store.project(project_id)
        with tempfile.TemporaryDirectory(prefix="web-bridge-state-") as td:
            backup_path = Path(td) / "bridge.sqlite3"
            target = sqlite3.connect(backup_path)
            try:
                self.store.connection.backup(target)
                target.execute("PRAGMA integrity_check")
            finally:
                target.close()
            entries: dict[str, bytes] = {
                "state/bridge.sqlite3": backup_path.read_bytes(),
                "state/metadata.json": (canonical_json({
                    "schema": "web-bridge-state-package/v1",
                    "project_id": project_id,
                    "project_root": project["root"],
                    "created_at": utcnow(),
                }) + "\n").encode("utf-8"),
            }
            for prefix in sorted(self.config.artifact_dir.iterdir()) if self.config.artifact_dir.exists() else []:
                if not prefix.is_dir():
                    continue
                for item in sorted(prefix.iterdir()):
                    if item.is_file():
                        digest = prefix.name + item.name
                        if HEX64_RE.fullmatch(digest):
                            data = item.read_bytes()
                            if sha256_bytes(data) != digest:
                                raise StateError(f"corrupt artifact blocks package: {digest}")
                            entries[f"artifacts/{digest}"] = data
            report = deterministic_zip(entries, output)
            digest = self.artifacts.put_bytes(output.read_bytes())
            package_id = self.store.record_package(project_id, "StatePackage", digest, report["manifest_sha256"], None)
            return {**report, "artifact_digest": digest, "package_id": package_id}

    def restore_state_package(self, package: Path, destination: Path) -> dict[str, Any]:
        destination.mkdir(parents=True, exist_ok=True)
        if any(destination.iterdir()):
            raise StateError("restore destination must be empty")
        verify_deterministic_package(package)
        with zipfile.ZipFile(package, "r") as archive:
            members = safe_zip_members(archive)
            for info in members:
                if info.filename == "MANIFEST.json":
                    continue
                target = resolve_contained(destination, info.filename, must_exist=False)
                target.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(target, archive.read(info.filename))
        db = destination / "state/bridge.sqlite3"
        conn = sqlite3.connect(db)
        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                raise StateError(f"restored SQLite integrity check: {result}")
        finally:
            conn.close()
        return {"restored": True, "destination": str(destination), "members": len(members)}

    def build_prebuilt_package(self, project_id: str, source_root: Path, output: Path) -> dict[str, Any]:
        project = self.store.project(project_id)
        source_root = resolve_contained(Path(project["root"]), source_root, must_exist=True)
        entries: dict[str, bytes] = {}
        for path in sorted(source_root.rglob("*")):
            if ".git" in path.parts or "__pycache__" in path.parts or path.name.endswith((".pyc", ".pyo")):
                continue
            if path.is_symlink():
                raise SecurityError(f"source symlink forbidden: {path}")
            if path.is_file():
                rel = path.relative_to(source_root).as_posix()
                entries[f"source/{rel}"] = path.read_bytes()
        git = GitAdapter(Path(project["root"]), self.config.environment_allowlist)
        source_manifest = git.source_manifest(tracked_only=True)
        entries["PREBUILT_PACKAGE.json"] = (canonical_json({
            "schema": "web-bridge-prebuilt-package/v1",
            "project_id": project_id,
            "source_root": str(source_root),
            "git_head": git.head(),
            "git_tree": git.tree(),
            "source_manifest_sha256": source_manifest["manifest_sha256"],
            "created_at": utcnow(),
        }) + "\n").encode("utf-8")
        entries["SOURCE_MANIFEST.json"] = (canonical_json(source_manifest) + "\n").encode("utf-8")
        report = deterministic_zip(entries, output)
        digest = self.artifacts.put_bytes(output.read_bytes())
        package_id = self.store.record_package(project_id, "PrebuiltPackage", digest, report["manifest_sha256"], git.head())
        return {**report, "artifact_digest": digest, "package_id": package_id}


def boot_id() -> str:
    path = Path("/proc/sys/kernel/random/boot_id")
    return path.read_text(encoding="utf-8").strip() if path.exists() else "unknown-boot"


def process_start_ticks(pid: int) -> int | None:
    path = Path(f"/proc/{pid}/stat")
    try:
        text = path.read_text(encoding="utf-8")
        close = text.rfind(")")
        rest = text[close + 2:].split()
        return int(rest[19])
    except (OSError, ValueError, IndexError):
        return None


def process_matches(pid: int | None, expected_boot: str | None, expected_ticks: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if expected_boot and expected_boot != boot_id():
        return False
    actual = process_start_ticks(pid)
    return actual is not None and expected_ticks is not None and actual == expected_ticks


class EffectExecutor:
    def __init__(self, request: EffectRequest):
        self.request = request
        self.project_root = Path(request.project_root).resolve(strict=True)
        self.state_dir = Path(request.state_dir).resolve()
        self.artifacts = ArtifactStore(self.state_dir / "artifacts")

    def _capture_process(self, argv: Sequence[str], cwd: Path, timeout: int, extra_env: Mapping[str, str] | None = None) -> tuple[int, str, str]:
        proc = subprocess.run(
            list(argv),
            cwd=cwd,
            shell=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            env=sanitized_environment(self.request.environment_allowlist, extra_env),
        )
        return proc.returncode, proc.stdout, proc.stderr

    def execute(self) -> EffectResult:
        started_at = utcnow()
        try:
            action = self.request.action
            payload = self.request.payload
            data: dict[str, Any] = {}
            exit_code: int | None = 0
            stdout = ""
            stderr = ""
            if action == "run_argv":
                reject_unknown(payload, {"argv", "cwd", "timeout_seconds", "environment"}, "run_argv payload")
                argv = validate_argv(payload.get("argv"), self.request.command_allowlist)
                cwd = resolve_contained(self.project_root, payload.get("cwd", "."), must_exist=True)
                timeout = int(payload.get("timeout_seconds", self.request.timeout_seconds))
                if not 1 <= timeout <= self.request.timeout_seconds:
                    raise SecurityError("requested timeout exceeds authorized timeout")
                additions = require_object(payload.get("environment", {}), "environment")
                exit_code, stdout, stderr = self._capture_process(argv, cwd, timeout, {str(k): str(v) for k, v in additions.items()})
                data = {"argv": argv, "cwd": str(cwd)}
            elif action in {"git_status", "git_diff", "git_checkpoint"}:
                git = GitAdapter(self.project_root, self.request.environment_allowlist)
                if action == "git_status":
                    reject_unknown(payload, set(), "git_status payload")
                    data = git.status()
                elif action == "git_diff":
                    reject_unknown(payload, {"staged"}, "git_diff payload")
                    stdout = git.diff(bool(payload.get("staged", False)))
                    data = {"staged": bool(payload.get("staged", False))}
                else:
                    reject_unknown(payload, {"checkpoint_branch", "protected_branches", "paths", "message"}, "git_checkpoint payload")
                    data = git.checkpoint(
                        str(payload["checkpoint_branch"]),
                        list(payload.get("protected_branches", ["main", "master"])),
                        list(payload["paths"]),
                        str(payload["message"]),
                    )
            elif action == "run_agent":
                reject_unknown(payload, {"adapter", "prompt", "cwd", "timeout_seconds", "environment"}, "run_agent payload")
                name = str(payload.get("adapter", ""))
                adapter = self.request.agent_adapters.get(name)
                if not isinstance(adapter, dict):
                    raise ContractError(f"unknown agent adapter: {name}")
                template = adapter.get("argv")
                if not isinstance(template, list) or not template or not all(isinstance(x, str) for x in template):
                    raise ContractError(f"agent adapter {name} has no argv template")
                cwd = resolve_contained(self.project_root, payload.get("cwd", "."), must_exist=True)
                prompt = str(payload.get("prompt", ""))
                if not prompt or len(prompt.encode("utf-8")) > 2_000_000:
                    raise ContractError("agent prompt must be 1..2,000,000 UTF-8 bytes")
                io_dir = self.state_dir / "effects" / self.request.effect_key / "agent"
                io_dir.mkdir(parents=True, exist_ok=True)
                prompt_file = io_dir / "prompt.md"
                output_file = io_dir / "output.txt"
                atomic_write(prompt_file, prompt.encode("utf-8"))
                replacements = {
                    "{prompt_file}": str(prompt_file),
                    "{output_file}": str(output_file),
                    "{worktree}": str(cwd),
                }
                argv = []
                for token in template:
                    rendered = token
                    for marker, value in replacements.items():
                        rendered = rendered.replace(marker, value)
                    argv.append(rendered)
                if Path(argv[0]).name.lower() in {"sh", "bash", "cmd", "powershell", "pwsh"}:
                    raise SecurityError("agent adapter may not invoke a shell")
                timeout = int(payload.get("timeout_seconds", self.request.timeout_seconds))
                exit_code, stdout, stderr = self._capture_process(
                    argv, cwd, timeout, {str(k): str(v) for k, v in require_object(payload.get("environment", {}), "environment").items()}
                )
                if output_file.exists():
                    stdout = output_file.read_text(encoding="utf-8", errors="replace")
                data = {"adapter": name, "argv0": argv[0], "cwd": str(cwd)}
            elif action in {"build_state_package", "build_prebuilt_package"}:
                config = BridgeConfig(
                    state_dir=self.state_dir,
                    artifact_dir=self.state_dir / "artifacts",
                    allowed_project_roots=(self.project_root,),
                    command_allowlist=tuple(self.request.command_allowlist),
                    environment_allowlist=tuple(self.request.environment_allowlist),
                    protected_branches=("main", "master"),
                    effect_timeout_seconds=self.request.timeout_seconds,
                    agent_adapters=self.request.agent_adapters,
                    web={},
                )
                store = Store(self.state_dir / "bridge.sqlite3")
                try:
                    builder = PackageBuilder(config, store, self.artifacts)
                    output = resolve_contained(self.project_root, payload.get("output", f"{action}.zip"), must_exist=False)
                    if action == "build_state_package":
                        reject_unknown(payload, {"output"}, "build_state_package payload")
                        data = builder.build_state_package(self.request.project_id, output)
                    else:
                        reject_unknown(payload, {"output", "source_root"}, "build_prebuilt_package payload")
                        source = resolve_contained(self.project_root, payload.get("source_root", "."), must_exist=True)
                        data = builder.build_prebuilt_package(self.request.project_id, source, output)
                finally:
                    store.close()
            elif action == "doctor":
                reject_unknown(payload, set(), "doctor payload")
                config = BridgeConfig(
                    state_dir=self.state_dir,
                    artifact_dir=self.state_dir / "artifacts",
                    allowed_project_roots=(self.project_root,),
                    command_allowlist=tuple(self.request.command_allowlist),
                    environment_allowlist=tuple(self.request.environment_allowlist),
                    protected_branches=("main", "master"),
                    effect_timeout_seconds=self.request.timeout_seconds,
                    agent_adapters=self.request.agent_adapters,
                    web={},
                )
                data = Doctor(config).run(project_root=self.project_root)
            else:
                raise ContractError(f"unsupported effect action: {action}")
            status = "SUCCEEDED" if exit_code in (0, None) else "FAILED"
            stdout_digest = self.artifacts.put_text(stdout) if stdout else None
            stderr_digest = self.artifacts.put_text(stderr) if stderr else None
            error = None if status == "SUCCEEDED" else {"code": "PROCESS_EXIT", "message": f"process exited {exit_code}"}
            return EffectResult(
                PROTOCOL_VERSION, self.request.effect_key, self.request.task_id, status,
                started_at, utcnow(), exit_code, stdout_digest, stderr_digest, data, error,
            )
        except subprocess.TimeoutExpired as exc:
            return EffectResult(
                PROTOCOL_VERSION, self.request.effect_key, self.request.task_id, "FAILED",
                started_at, utcnow(), None, None, None, {},
                {"code": "TIMEOUT", "message": str(exc)},
            )
        except BaseException as exc:
            return EffectResult(
                PROTOCOL_VERSION, self.request.effect_key, self.request.task_id, "FAILED",
                started_at, utcnow(), None, None, None, {},
                {"code": getattr(exc, "code", exc.__class__.__name__), "message": str(exc)},
            )


def run_effect_worker(request_path: Path) -> int:
    request_obj = strict_json_loads(request_path.read_text(encoding="utf-8"))
    request = EffectRequest.from_dict(request_obj)
    effect_root = request_path.parent
    started = {
        "effect_key": request.effect_key,
        "task_id": request.task_id,
        "pid": os.getpid(),
        "boot_id": boot_id(),
        "start_ticks": process_start_ticks(os.getpid()),
        "started_at": utcnow(),
    }
    atomic_json(effect_root / "started.json", started)
    result = EffectExecutor(request).execute()
    atomic_json(effect_root / "result.json", result.as_dict())
    return 0 if result.status == "SUCCEEDED" else 1


class RecoveryManager:
    def __init__(self, store: Store):
        self.store = store

    def ingest_result_file(self, effect: sqlite3.Row) -> str:
        path = Path(effect["result_path"])
        obj = strict_json_loads(path.read_text(encoding="utf-8"))
        result = EffectResult.from_dict(obj)
        if result.effect_key != effect["effect_key"] or result.task_id != effect["task_id"]:
            raise StateError("effect result identity mismatch")
        return self.store.complete_effect(result)

    def reconcile(self) -> list[dict[str, Any]]:
        observations: list[dict[str, Any]] = []
        for effect in self.store.pending_effects():
            result_path = Path(effect["result_path"])
            started_path = Path(effect["started_path"])
            if result_path.exists():
                message_id = self.ingest_result_file(effect)
                observations.append({"effect_key": effect["effect_key"], "decision": "INGESTED", "message_id": message_id})
                continue
            if started_path.exists():
                started = strict_json_loads(started_path.read_text(encoding="utf-8"))
                if started.get("effect_key") != effect["effect_key"] or started.get("task_id") != effect["task_id"]:
                    self.store.mark_ambiguous(effect["effect_key"], "started receipt identity mismatch")
                    observations.append({"effect_key": effect["effect_key"], "decision": "AMBIGUOUS_IDENTITY"})
                    continue
                self.store.mark_effect_running(effect["effect_key"], started)
                if process_matches(started.get("pid"), started.get("boot_id"), started.get("start_ticks")):
                    observations.append({"effect_key": effect["effect_key"], "decision": "STILL_RUNNING"})
                else:
                    self.store.mark_ambiguous(effect["effect_key"], "worker no longer observable after started receipt")
                    observations.append({"effect_key": effect["effect_key"], "decision": "AMBIGUOUS_NO_RESULT"})
            else:
                if effect["state"] == "PREPARED":
                    observations.append({"effect_key": effect["effect_key"], "decision": "SAFE_NOT_STARTED"})
                else:
                    self.store.mark_ambiguous(effect["effect_key"], "launch was authorized but no started receipt exists")
                    observations.append({"effect_key": effect["effect_key"], "decision": "AMBIGUOUS_LAUNCH_GAP"})
        return observations

class Transport(Protocol):
    def poll_commands(self, limit: int = 100) -> list[str]: ...
    def deliver(self, message_id: str, framed_result: str) -> None: ...
    def poll_ack_tokens(self) -> list[str]: ...


class SpoolTransport:
    """Deterministic filesystem transport used for production fallback and tests.

    Producers atomically place one UTF-8 command frame per file in ``inbox``.
    Results are atomically written to ``outbox/<message_id>.txt``. Acknowledgers
    place the exact ack token as a filename in ``acks``. Consumed command and
    ack files are renamed into durable processed directories, so a daemon crash
    cannot silently lose an input.
    """

    def __init__(self, root: Path):
        self.root = root
        self.inbox = root / "inbox"
        self.outbox = root / "outbox"
        self.acks = root / "acks"
        self.processed = root / "processed"
        self.acked = root / "acked"
        for path in (self.inbox, self.outbox, self.acks, self.processed, self.acked):
            path.mkdir(parents=True, exist_ok=True)

    def poll_commands(self, limit: int = 100) -> list[str]:
        commands: list[str] = []
        for path in sorted(self.inbox.glob("*.txt"))[:limit]:
            if path.is_symlink():
                raise SecurityError(f"spool symlink forbidden: {path}")
            data = path.read_text(encoding="utf-8")
            digest = sha256_bytes(data.encode("utf-8"))
            target = self.processed / f"{path.stem}.{digest[:16]}.txt"
            try:
                os.replace(path, target)
            except FileNotFoundError:
                continue
            commands.append(data)
        return commands

    def deliver(self, message_id: str, framed_result: str) -> None:
        require_id(message_id, "message_id")
        target = self.outbox / f"{message_id}.txt"
        data = framed_result.encode("utf-8")
        if target.exists():
            if target.read_bytes() != data:
                raise StateError(f"conflicting spool delivery: {message_id}")
            return
        atomic_write(target, data)

    def poll_ack_tokens(self) -> list[str]:
        tokens: list[str] = []
        for path in sorted(self.acks.iterdir()):
            if not path.is_file() or path.is_symlink():
                continue
            token = path.name
            require_id(token, "ack_token")
            target = self.acked / token
            try:
                os.replace(path, target)
            except FileNotFoundError:
                continue
            tokens.append(token)
        return tokens


class PlaywrightChatGPTTransport:
    """Optional live transport with explicit, machine-local selector authority.

    Core correctness never depends on this class. It can probe and deliver on a
    target machine with a logged-in persistent browser profile. Provider receipt
    is recorded as an observation only; it does not become ACKED until the exact
    bridge ack token is observed through an independently configured ack probe.
    """

    def __init__(self, profile: Mapping[str, Any], *, dry_run: bool = True):
        self.profile = dict(profile)
        self.dry_run = dry_run
        required = {"user_data_dir", "conversation_url", "composer_selector", "send_selector"}
        missing = required - set(self.profile)
        if missing:
            raise ContractError(f"selector profile missing: {sorted(missing)}")

    def probe(self) -> dict[str, Any]:
        try:
            import playwright.sync_api  # type: ignore
        except Exception as exc:
            return {"status": "YELLOW", "reason": f"Playwright unavailable: {exc}", "dry_run": self.dry_run}
        return {"status": "YELLOW" if self.dry_run else "GREEN", "reason": "live selector probe required", "dry_run": self.dry_run}

    def deliver(self, message_id: str, framed_result: str) -> None:
        if self.dry_run:
            raise StateError("Playwright transport is dry-run; no message sent")
        from playwright.sync_api import sync_playwright  # type: ignore
        user_data = Path(os.path.expanduser(str(self.profile["user_data_dir"]))).resolve()
        user_data.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(str(user_data), headless=bool(self.profile.get("headless", False)))
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(str(self.profile["conversation_url"]), wait_until="domcontentloaded")
                composer = page.locator(str(self.profile["composer_selector"])).first
                composer.wait_for(state="visible", timeout=int(self.profile.get("selector_timeout_ms", 30000)))
                composer.fill(framed_result)
                page.locator(str(self.profile["send_selector"])).first.click()
                page.wait_for_timeout(int(self.profile.get("post_send_wait_ms", 1500)))
            finally:
                context.close()

    def poll_commands(self, limit: int = 100) -> list[str]:
        raise StateError("live inbound browser polling is an empirical seam; use the bounded canary adapter")

    def poll_ack_tokens(self) -> list[str]:
        return []


class Doctor:
    def __init__(self, config: BridgeConfig):
        self.config = config

    @staticmethod
    def _probe_command(argv: Sequence[str], timeout: int = 10) -> dict[str, Any]:
        try:
            proc = subprocess.run(
                list(argv), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=timeout, shell=False, env=sanitized_environment(("PATH", "HOME", "LANG")),
            )
            return {"status": "GREEN" if proc.returncode == 0 else "YELLOW", "exit_code": proc.returncode, "output": proc.stdout[:1000]}
        except FileNotFoundError:
            return {"status": "YELLOW", "reason": "not installed"}
        except Exception as exc:
            return {"status": "YELLOW", "reason": str(exc)}

    def run(self, project_root: Path | None = None) -> dict[str, Any]:
        checks: dict[str, Any] = {}
        checks["python"] = {
            "status": "GREEN" if sys.version_info >= (3, 11) else "RED",
            "version": sys.version.split()[0],
            "required": ">=3.11 (3.12 target)",
        }
        try:
            self.config.state_dir.mkdir(parents=True, exist_ok=True)
            probe = self.config.state_dir / ".doctor-write"
            atomic_write(probe, b"ok")
            probe.unlink()
            checks["state_dir"] = {"status": "GREEN", "path": str(self.config.state_dir)}
        except Exception as exc:
            checks["state_dir"] = {"status": "RED", "reason": str(exc)}
        try:
            conn = sqlite3.connect(":memory:")
            sqlite_version = conn.execute("select sqlite_version()").fetchone()[0]
            conn.close()
            checks["sqlite"] = {"status": "GREEN", "version": sqlite_version}
        except Exception as exc:
            checks["sqlite"] = {"status": "RED", "reason": str(exc)}
        checks["git"] = self._probe_command(["git", "--version"])
        if project_root is not None:
            try:
                root = authorize_project_root(project_root, self.config.allowed_project_roots)
                checks["project"] = {"status": "GREEN", **GitAdapter(root, self.config.environment_allowlist).status()}
            except Exception as exc:
                checks["project"] = {"status": "RED", "reason": str(exc)}
        for name, adapter in self.config.agent_adapters.items():
            if not isinstance(adapter, dict) or not isinstance(adapter.get("probe"), list):
                checks[f"agent:{name}"] = {"status": "YELLOW", "reason": "probe argv not configured"}
            else:
                checks[f"agent:{name}"] = self._probe_command([str(x) for x in adapter["probe"]])
        web_transport = str(self.config.web.get("transport", "spool"))
        if web_transport == "playwright":
            try:
                checks["web"] = PlaywrightChatGPTTransport(self.config.web, dry_run=bool(self.config.web.get("dry_run", True))).probe()
            except Exception as exc:
                checks["web"] = {"status": "YELLOW", "reason": str(exc)}
        else:
            checks["web"] = {"status": "GREEN", "transport": "spool"}
        overall = "RED" if any(v.get("status") == "RED" for v in checks.values()) else (
            "YELLOW" if any(v.get("status") == "YELLOW" for v in checks.values()) else "GREEN"
        )
        return {"schema": "web-bridge-doctor/v1", "overall": overall, "checks": checks, "generated_at": utcnow()}


class Coordinator:
    def __init__(self, config: BridgeConfig, store: Store | None = None, artifacts: ArtifactStore | None = None):
        self.config = config
        self.config.state_dir.mkdir(parents=True, exist_ok=True)
        self.store = store or Store(config.database_path)
        self.artifacts = artifacts or ArtifactStore(config.artifact_dir)
        self.effects_dir = self.config.state_dir / "effects"
        self.effects_dir.mkdir(parents=True, exist_ok=True)

    def close(self) -> None:
        self.store.close()

    def register_project(self, project_id: str, root: Path, checkpoint_branch: str) -> None:
        root = authorize_project_root(root, self.config.allowed_project_roots)
        if checkpoint_branch in self.config.protected_branches:
            raise SecurityError("checkpoint branch may not be protected")
        self.store.register_project(project_id, root, checkpoint_branch, self.config.protected_branches)

    def _assert_preconditions(self, command: CommandEnvelope, project: sqlite3.Row) -> None:
        pre = command.preconditions
        reject_unknown(pre, {"expected_head", "expected_tree", "require_clean", "expected_branch"}, "precondition")
        if not pre:
            return
        git = GitAdapter(Path(project["root"]), self.config.environment_allowlist)
        status = git.status()
        if "expected_head" in pre and pre["expected_head"] != status["head"]:
            raise StateError(f"HEAD precondition failed: expected={pre['expected_head']} actual={status['head']}")
        if "expected_tree" in pre and pre["expected_tree"] != status["tree"]:
            raise StateError(f"tree precondition failed: expected={pre['expected_tree']} actual={status['tree']}")
        if "expected_branch" in pre and pre["expected_branch"] != status["branch"]:
            raise StateError(f"branch precondition failed: expected={pre['expected_branch']} actual={status['branch']}")
        if pre.get("require_clean") and not status["clean"]:
            raise StateError("clean worktree precondition failed")

    def dispatch_text(self, text: str) -> dict[str, Any]:
        command = CommandEnvelope.parse_frame(text)
        command.assert_not_expired()
        project = self.store.project(command.project_id)
        root = authorize_project_root(Path(project["root"]), self.config.allowed_project_roots)
        self._assert_preconditions(command, project)
        if command.action in MUTATING_ACTIONS:
            GitAdapter(root, self.config.environment_allowlist).assert_checkpoint_branch(
                project["checkpoint_branch"], json.loads(project["protected_branches_json"])
            )
        accepted = self.store.accept(command, self.effects_dir)
        if accepted["accepted"]:
            task = accepted["task"]
            request = EffectRequest(
                protocol_version=PROTOCOL_VERSION,
                effect_key=task["effect_key"],
                task_id=task["task_id"],
                project_id=task["project_id"],
                action=task["action"],
                payload=command.payload,
                project_root=str(root),
                state_dir=str(self.config.state_dir.resolve()),
                timeout_seconds=self.config.effect_timeout_seconds,
                command_allowlist=list(self.config.command_allowlist),
                environment_allowlist=list(self.config.environment_allowlist),
                agent_adapters=self.config.agent_adapters,
                created_at=utcnow(),
            )
            effect = self.store.effect(task["effect_key"])
            atomic_json(Path(effect["request_path"]), request.as_dict())
        return accepted

    def spawn_prepared(self, limit: int = 1) -> list[dict[str, Any]]:
        launched: list[dict[str, Any]] = []
        rows = list(self.store.connection.execute(
            "SELECT * FROM effects WHERE state='PREPARED' ORDER BY created_at LIMIT ?", (limit,)
        ))
        module = Path(__file__).resolve()
        for effect in rows:
            request_path = Path(effect["request_path"])
            if not request_path.exists():
                self.store.mark_ambiguous(effect["effect_key"], "authorized request file missing")
                continue
            with self.store.transaction() as tx:
                claimed = tx.execute(
                    "UPDATE effects SET state='LAUNCHING',updated_at=? WHERE effect_key=? AND state='PREPARED'",
                    (utcnow(), effect["effect_key"]),
                ).rowcount
                if claimed != 1:
                    continue
                tx.execute(
                    "UPDATE tasks SET state='RUNNING',updated_at=? WHERE task_id=? AND state='PREPARED'",
                    (utcnow(), effect["task_id"]),
                )
            try:
                proc = subprocess.Popen(
                    [sys.executable, str(module), "effect-worker", str(request_path)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                    cwd="/",
                    env=sanitized_environment(self.config.environment_allowlist, {"PYTHONUNBUFFERED": "1"} if "PYTHONUNBUFFERED" in self.config.environment_allowlist else None),
                )
            except BaseException:
                with self.store.transaction() as tx:
                    tx.execute("UPDATE effects SET state='PREPARED',updated_at=? WHERE effect_key=? AND state='LAUNCHING'", (utcnow(), effect["effect_key"]))
                    tx.execute("UPDATE tasks SET state='PREPARED',updated_at=? WHERE task_id=? AND state='RUNNING'", (utcnow(), effect["task_id"]))
                raise
            launched.append({"effect_key": effect["effect_key"], "pid": proc.pid})
        return launched

    def reconcile(self) -> list[dict[str, Any]]:
        observations = RecoveryManager(self.store).reconcile()
        for observation in observations:
            self.store.observe("RECOVERY_DECISION", observation)
        return observations

    def deliver_outbox(self, transport: Transport, limit: int = 100) -> list[str]:
        delivered: list[str] = []
        for row in self.store.outbox_pending(limit):
            payload = json.loads(row["payload_json"])
            framed = f"{RESULT_BEGIN}\n{canonical_json(payload)}\n{RESULT_END}"
            transport.deliver(row["message_id"], framed)
            self.store.mark_sent(row["message_id"])
            delivered.append(row["message_id"])
        for token in transport.poll_ack_tokens():
            self.store.acknowledge(token)
        return delivered

    def tick(self, transport: Transport | None = None) -> dict[str, Any]:
        recovery = self.reconcile()
        launched = self.spawn_prepared(limit=1)
        delivered = self.deliver_outbox(transport) if transport is not None else []
        return {"recovery": recovery, "launched": launched, "delivered": delivered, "at": utcnow()}


class BridgeDaemon:
    def __init__(self, coordinator: Coordinator, transport: Transport, poll_seconds: float = 1.0):
        self.coordinator = coordinator
        self.transport = transport
        self.poll_seconds = max(0.05, poll_seconds)
        self.stopping = False

    def stop(self, *_: Any) -> None:
        self.stopping = True

    def one_cycle(self) -> dict[str, Any]:
        accepted: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for raw in self.transport.poll_commands():
            try:
                accepted.append(self.coordinator.dispatch_text(raw))
            except Exception as exc:
                rejected.append({"code": getattr(exc, "code", exc.__class__.__name__), "message": str(exc)})
        tick = self.coordinator.tick(self.transport)
        return {"accepted": accepted, "rejected": rejected, **tick}

    def run(self) -> None:
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        while not self.stopping:
            self.one_cycle()
            time.sleep(self.poll_seconds)


def command_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/command-envelope-v1.json",
        "title": "Web Bridge Command Envelope V1",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "protocol_version", "command_id", "project_id", "conversation_id", "action",
            "payload", "idempotency_key", "issued_at", "deadline", "preconditions", "source",
        ],
        "properties": {
            "protocol_version": {"const": 1},
            "command_id": {"type": "string", "pattern": ID_RE.pattern},
            "project_id": {"type": "string", "pattern": ID_RE.pattern},
            "conversation_id": {"type": "string", "pattern": ID_RE.pattern},
            "action": {"enum": sorted(ALLOWED_ACTIONS)},
            "payload": {"type": "object"},
            "idempotency_key": {"type": "string", "pattern": ID_RE.pattern},
            "issued_at": {"type": "string", "format": "date-time"},
            "deadline": {"type": "string", "format": "date-time"},
            "preconditions": {"type": "object", "additionalProperties": False, "properties": {
                "expected_head": {"type": "string"}, "expected_tree": {"type": "string"},
                "expected_branch": {"type": "string"}, "require_clean": {"type": "boolean"},
            }},
            "source": {"type": "object"},
        },
    }


def effect_request_schema() -> dict[str, Any]:
    fields = [f.name for f in dataclasses.fields(EffectRequest)]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/effect-request-v1.json",
        "type": "object", "additionalProperties": False, "required": fields,
        "properties": {name: {} for name in fields} | {"protocol_version": {"const": 1}},
    }


def effect_result_schema() -> dict[str, Any]:
    fields = [f.name for f in dataclasses.fields(EffectResult)]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/effect-result-v1.json",
        "type": "object", "additionalProperties": False, "required": fields,
        "properties": {name: {} for name in fields} | {
            "protocol_version": {"const": 1}, "status": {"enum": ["SUCCEEDED", "FAILED", "CANCELLED"]},
        },
    }


def state_package_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/state-package-v1.json",
        "type": "object", "additionalProperties": False,
        "required": ["schema", "project_id", "project_root", "created_at"],
        "properties": {
            "schema": {"const": "web-bridge-state-package/v1"},
            "project_id": {"type": "string"}, "project_root": {"type": "string"},
            "created_at": {"type": "string", "format": "date-time"},
        },
    }


def prebuilt_package_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/prebuilt-package-v1.json",
        "type": "object", "additionalProperties": False,
        "required": ["schema", "project_id", "source_root", "git_head", "git_tree", "source_manifest_sha256", "created_at"],
        "properties": {
            "schema": {"const": "web-bridge-prebuilt-package/v1"},
            "project_id": {"type": "string"}, "source_root": {"type": "string"},
            "git_head": {"type": "string"}, "git_tree": {"type": "string"},
            "source_manifest_sha256": {"type": "string", "pattern": HEX64_RE.pattern},
            "created_at": {"type": "string", "format": "date-time"},
        },
    }


def export_schemas(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    documents = {
        "command-envelope-v1.json": command_schema(),
        "effect-request-v1.json": effect_request_schema(),
        "effect-result-v1.json": effect_result_schema(),
        "state-package-v1.json": state_package_schema(),
        "prebuilt-package-v1.json": prebuilt_package_schema(),
    }
    for name, document in documents.items():
        atomic_write(directory / name, (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8"), mode=0o644)


def load_config(path: str | None) -> BridgeConfig:
    return BridgeConfig.from_toml(Path(path)) if path else BridgeConfig.default()


def cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="web-bridge", description="Durable local Web Bridge Bootstrap V3.1")
    parser.add_argument("--config", help="TOML configuration path")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    register = sub.add_parser("register-project")
    register.add_argument("project_id")
    register.add_argument("root")
    register.add_argument("checkpoint_branch")
    dispatch = sub.add_parser("dispatch")
    dispatch.add_argument("file", nargs="?", default="-")
    sub.add_parser("tick")
    daemon = sub.add_parser("daemon")
    daemon.add_argument("--poll-seconds", type=float, default=1.0)
    doctor = sub.add_parser("doctor")
    doctor.add_argument("--project-root")
    sub.add_parser("recover")
    ack = sub.add_parser("ack")
    ack.add_argument("ack_token")
    status = sub.add_parser("status")
    status.add_argument("--project-id")
    schemas = sub.add_parser("export-schemas")
    schemas.add_argument("directory")
    worker = sub.add_parser("effect-worker")
    worker.add_argument("request_path")
    rotate = sub.add_parser("rotate-transport")
    rotate.add_argument("conversation_id")
    rotate.add_argument("provider")
    rotate.add_argument("locator", nargs="?")
    resolve = sub.add_parser("resolve-ambiguous")
    resolve.add_argument("effect_key")
    resolve.add_argument("result_file")
    return parser


def cli(argv: Sequence[str] | None = None) -> int:
    args = cli_parser().parse_args(argv)
    if args.command == "effect-worker":
        return run_effect_worker(Path(args.request_path))
    config = load_config(args.config)
    if args.command == "doctor":
        report = Doctor(config).run(Path(args.project_root).resolve() if args.project_root else None)
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report["overall"] != "RED" else 2
    if args.command == "export-schemas":
        export_schemas(Path(args.directory))
        return 0
    coordinator = Coordinator(config)
    try:
        if args.command == "init":
            print(canonical_json({"state_dir": str(config.state_dir), "database": str(config.database_path), "version": VERSION}))
        elif args.command == "register-project":
            coordinator.register_project(args.project_id, Path(args.root), args.checkpoint_branch)
            print(canonical_json({"registered": args.project_id}))
        elif args.command == "dispatch":
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
            print(json.dumps(coordinator.dispatch_text(text), indent=2, sort_keys=True))
        elif args.command == "tick":
            transport = SpoolTransport(config.state_dir / "spool")
            print(json.dumps(coordinator.tick(transport), indent=2, sort_keys=True))
        elif args.command == "daemon":
            BridgeDaemon(coordinator, SpoolTransport(config.state_dir / "spool"), args.poll_seconds).run()
        elif args.command == "recover":
            print(json.dumps(coordinator.reconcile(), indent=2, sort_keys=True))
        elif args.command == "ack":
            ok = coordinator.store.acknowledge(args.ack_token)
            print(canonical_json({"acknowledged": ok}))
            return 0 if ok else 1
        elif args.command == "status":
            if args.project_id:
                rows = coordinator.store.connection.execute("SELECT * FROM tasks WHERE project_id=? ORDER BY created_at", (args.project_id,))
            else:
                rows = coordinator.store.connection.execute("SELECT * FROM tasks ORDER BY created_at")
            print(json.dumps([dict(row) for row in rows], indent=2, sort_keys=True))
        elif args.command == "rotate-transport":
            session = coordinator.store.rotate_transport(args.conversation_id, args.provider, args.locator)
            print(canonical_json({"session_id": session}))
        elif args.command == "resolve-ambiguous":
            effect = coordinator.store.effect(args.effect_key)
            if coordinator.store.task(effect["task_id"])["state"] != "AMBIGUOUS":
                raise StateError("manual resolution is only valid for AMBIGUOUS tasks")
            obj = strict_json_loads(Path(args.result_file).read_text(encoding="utf-8"))
            result = EffectResult.from_dict(obj)
            message = coordinator.store.complete_effect(result)
            print(canonical_json({"resolved": True, "message_id": message}))
        return 0
    finally:
        coordinator.close()


if __name__ == "__main__":
    raise SystemExit(cli())
