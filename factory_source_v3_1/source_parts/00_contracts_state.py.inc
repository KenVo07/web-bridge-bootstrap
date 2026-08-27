#!/usr/bin/env python3
"""Web Bridge Bootstrap V3.1.3.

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

VERSION = "3.1.3"
PROTOCOL_VERSION = 1
COMMAND_BEGIN = "<<<WEB_BRIDGE_COMMAND_V1>>>"
COMMAND_END = "<<<END_WEB_BRIDGE_COMMAND_V1>>>"
CONTROL_BEGIN = "<<<WEB_BRIDGE_CONTROL_V1>>>"
CONTROL_END = "<<<END_WEB_BRIDGE_CONTROL_V1>>>"
RESULT_BEGIN = "<<<WEB_BRIDGE_RESULT_V1>>>"
RESULT_END = "<<<END_WEB_BRIDGE_RESULT_V1>>>"
UTC = dt.timezone.utc
ACTIVE_TASK_STATES = ("PREPARED", "RUNNING", "AMBIGUOUS")
TERMINAL_TASK_STATES = ("SUCCEEDED", "FAILED", "CANCELLED")
# Doctor reports local diagnostics only. An executable-presence/version probe is a
# strictly weaker claim than qualified compatibility of the real adapter, which needs
# recorded target-host canary evidence. The two scopes are never conflated.
EXECUTABLE_PROBE_SCOPE = "EXECUTABLE_PROBE"
REAL_ADAPTER_COMPATIBILITY_SCOPE = "REAL_ADAPTER_COMPATIBILITY"
DETERMINISTIC_LOCAL_SCOPE = "DETERMINISTIC_LOCAL_TRANSPORT"
COMPATIBILITY_AUTHORITY_DOC = "docs/COMPATIBILITY_AUTHORITY.md"
LIVE_CANARY_RUNBOOK_DOC = "docs/LIVE_CANARY_RUNBOOK.md"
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
DEFAULT_WEB_OUTPUT_MAX_BYTES = 16_384
MAX_WEB_OUTPUT_MAX_BYTES = 262_144
DEFAULT_LAUNCH_RECEIPT_GRACE_SECONDS = 5.0
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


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


class TransportDeliveryError(BridgeError):
    """One outbound delivery attempt failed fail-closed and stays retryable.

    Raised only when ``transport.deliver`` itself refuses to act because the
    outbound browser state could not be proven: nothing was delivered, nothing
    was marked sent, and the durable outbox row is untouched. It is deliberately
    never raised for database, integrity, recovery, launch, or programming
    faults, so a daemon may treat exactly this class as a nonfatal per-cycle
    delivery error without downgrading anything else.

    ``delivered`` carries the message IDs already delivered and marked sent in
    the same pass, so a partial success is never lost by the failure.
    """

    code = "TRANSPORT_DELIVERY_ERROR"

    def __init__(
        self,
        message: str,
        *,
        message_id: str,
        cause_code: str,
        delivered: Sequence[str] = (),
    ):
        super().__init__(message)
        self.message_id = message_id
        self.cause_code = cause_code
        self.delivered = list(delivered)

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "cause_code": self.cause_code,
            "message_id": self.message_id,
            "message": str(self),
        }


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
class SupervisorControl:
    protocol_version: int
    conversation_id: str
    ack_token: str | None
    command: CommandEnvelope | None

    @classmethod
    def parse_frame(cls, text: str) -> "SupervisorControl":
        body = extract_single_frame(text, CONTROL_BEGIN, CONTROL_END)
        obj = strict_json_loads(body)
        if not isinstance(obj, dict):
            raise ContractError("supervisor control must be an object")
        return cls.from_object(obj)

    @classmethod
    def from_object(cls, obj: Mapping[str, Any]) -> "SupervisorControl":
        allowed = {"protocol_version", "conversation_id", "ack_token", "command"}
        reject_unknown(obj, allowed, "supervisor control")
        missing = allowed - set(obj)
        if missing:
            raise ContractError(f"missing supervisor control fields: {sorted(missing)}")
        if obj["protocol_version"] != PROTOCOL_VERSION:
            raise ContractError("unsupported supervisor control protocol_version")
        conversation_id = require_id(obj["conversation_id"], "conversation_id")
        raw_ack = obj["ack_token"]
        ack_token = None if raw_ack is None else require_id(raw_ack, "ack_token")
        raw_command = obj["command"]
        command = None
        if raw_command is not None:
            command = CommandEnvelope.from_object(require_object(raw_command, "command"))
            if command.conversation_id != conversation_id:
                raise ContractError("embedded command conversation_id does not match control conversation_id")
            if command.source.get("provider") != "chatgpt":
                raise ContractError("embedded command source.provider must be chatgpt")
        if ack_token is None and command is None:
            raise ContractError("supervisor control requires ack_token or command")
        return cls(PROTOCOL_VERSION, conversation_id, ack_token, command)

    def as_dict(self) -> dict[str, Any]:
        return {
            "protocol_version": self.protocol_version,
            "conversation_id": self.conversation_id,
            "ack_token": self.ack_token,
            "command": self.command.as_dict() if self.command is not None else None,
        }

    def framed(self) -> str:
        return f"{CONTROL_BEGIN}\n{canonical_json(self.as_dict())}\n{CONTROL_END}"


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
    web_output_max_bytes: int = DEFAULT_WEB_OUTPUT_MAX_BYTES

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, obj: Mapping[str, Any]) -> "EffectRequest":
        allowed = {f.name for f in dataclasses.fields(cls)}
        reject_unknown(obj, allowed, "effect request")
        missing = allowed - {"web_output_max_bytes"} - set(obj)
        if missing:
            raise ContractError(f"missing effect request fields: {sorted(missing)}")
        if obj["protocol_version"] != PROTOCOL_VERSION:
            raise ContractError("unsupported effect request protocol")
        timeout = obj["timeout_seconds"]
        if not isinstance(timeout, int) or not 1 <= timeout <= 86400:
            raise ContractError("timeout_seconds outside 1..86400")
        web_output_max_bytes = obj.get("web_output_max_bytes", DEFAULT_WEB_OUTPUT_MAX_BYTES)
        if (
            not isinstance(web_output_max_bytes, int)
            or isinstance(web_output_max_bytes, bool)
            or not 1 <= web_output_max_bytes <= MAX_WEB_OUTPUT_MAX_BYTES
        ):
            raise ContractError(f"web_output_max_bytes outside 1..{MAX_WEB_OUTPUT_MAX_BYTES}")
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
            web_output_max_bytes=web_output_max_bytes,
        )


def bounded_web_text(text: str, max_bytes: int) -> tuple[str, bool, str]:
    if not isinstance(text, str):
        raise ContractError("Web-visible output must be text")
    if (
        not isinstance(max_bytes, int)
        or isinstance(max_bytes, bool)
        or not 1 <= max_bytes <= MAX_WEB_OUTPUT_MAX_BYTES
    ):
        raise ContractError(f"web output ceiling outside 1..{MAX_WEB_OUTPUT_MAX_BYTES}")
    full = text.encode("utf-8")
    truncated = len(full) > max_bytes
    inline = full[:max_bytes].decode("utf-8", errors="ignore") if truncated else text
    inline_bytes = inline.encode("utf-8")
    return inline, truncated, sha256_bytes(inline_bytes)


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
    web_stdout: str = ""
    web_stdout_truncated: bool = False
    web_stdout_sha256: str = EMPTY_SHA256
    web_stderr: str = ""
    web_stderr_truncated: bool = False
    web_stderr_sha256: str = EMPTY_SHA256

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, obj: Mapping[str, Any]) -> "EffectResult":
        allowed = {f.name for f in dataclasses.fields(cls)}
        reject_unknown(obj, allowed, "effect result")
        web_fields = {
            "web_stdout", "web_stdout_truncated", "web_stdout_sha256",
            "web_stderr", "web_stderr_truncated", "web_stderr_sha256",
        }
        present_web_fields = web_fields & set(obj)
        if present_web_fields and present_web_fields != web_fields:
            missing_web_fields = web_fields - present_web_fields
            raise ContractError(f"missing effect result Web fields: {sorted(missing_web_fields)}")
        missing = allowed - web_fields - set(obj)
        if missing:
            raise ContractError(f"missing effect result fields: {sorted(missing)}")
        if obj["protocol_version"] != PROTOCOL_VERSION:
            raise ContractError("unsupported effect result protocol")
        if obj["status"] not in {"SUCCEEDED", "FAILED", "CANCELLED"}:
            raise ContractError("invalid terminal result status")
        normalized = dict(obj)
        if not present_web_fields:
            normalized.update({
                "web_stdout": "",
                "web_stdout_truncated": False,
                "web_stdout_sha256": EMPTY_SHA256,
                "web_stderr": "",
                "web_stderr_truncated": False,
                "web_stderr_sha256": EMPTY_SHA256,
            })
        for prefix in ("stdout", "stderr"):
            inline = normalized[f"web_{prefix}"]
            truncated = normalized[f"web_{prefix}_truncated"]
            digest = normalized[f"web_{prefix}_sha256"]
            if not isinstance(inline, str) or len(inline.encode("utf-8")) > MAX_WEB_OUTPUT_MAX_BYTES:
                raise ContractError(f"web_{prefix} exceeds bounded UTF-8 ceiling")
            if not isinstance(truncated, bool):
                raise ContractError(f"web_{prefix}_truncated must be boolean")
            if not isinstance(digest, str) or not HEX64_RE.fullmatch(digest):
                raise ContractError(f"web_{prefix}_sha256 must be a SHA-256 digest")
            if sha256_bytes(inline.encode("utf-8")) != digest:
                raise ContractError(f"web_{prefix}_sha256 does not match inline content")
        return cls(**normalized)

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
    launch_receipt_grace_seconds: float = DEFAULT_LAUNCH_RECEIPT_GRACE_SECONDS
    web_output_max_bytes: int = DEFAULT_WEB_OUTPUT_MAX_BYTES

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
            launch_receipt_grace_seconds=DEFAULT_LAUNCH_RECEIPT_GRACE_SECONDS,
            web_output_max_bytes=DEFAULT_WEB_OUTPUT_MAX_BYTES,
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
        launch_grace = float(bridge.get(
            "launch_receipt_grace_seconds", DEFAULT_LAUNCH_RECEIPT_GRACE_SECONDS
        ))
        if not 0.05 <= launch_grace <= 60:
            raise ContractError("launch_receipt_grace_seconds outside 0.05..60")
        web_output_max_bytes = int(bridge.get("web_output_max_bytes", DEFAULT_WEB_OUTPUT_MAX_BYTES))
        if not 1 <= web_output_max_bytes <= MAX_WEB_OUTPUT_MAX_BYTES:
            raise ContractError(f"web_output_max_bytes outside 1..{MAX_WEB_OUTPUT_MAX_BYTES}")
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
            launch_receipt_grace_seconds=launch_grace,
            web_output_max_bytes=web_output_max_bytes,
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

    def find_duplicate(self, command: CommandEnvelope) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT * FROM tasks WHERE project_id=? AND (idempotency_key=? OR semantic_digest=?)",
            (command.project_id, command.idempotency_key, command.semantic_digest),
        ).fetchone()

    def has_unacknowledged_result(self, conversation_id: str) -> bool:
        require_id(conversation_id, "conversation_id")
        return self.connection.execute(
            "SELECT 1 FROM outbox WHERE conversation_id=? AND state IN ('PENDING','SENT') LIMIT 1",
            (conversation_id,),
        ).fetchone() is not None

    def mark_sent(self, message_id: str) -> None:
        with self.transaction() as tx:
            tx.execute(
                "UPDATE outbox SET state=CASE WHEN state='ACKED' THEN state ELSE 'SENT' END,"
                "attempts=attempts+1,sent_at=COALESCE(sent_at,?) WHERE message_id=?",
                (utcnow(), message_id),
            )

    def acknowledgement_conversation(self, ack_token: str) -> str | None:
        require_id(ack_token, "ack_token")
        row = self.connection.execute(
            "SELECT conversation_id FROM outbox WHERE ack_token=?", (ack_token,)
        ).fetchone()
        return str(row["conversation_id"]) if row is not None else None

    def acknowledge(self, ack_token: str, conversation_id: str) -> bool:
        require_id(ack_token, "ack_token")
        require_id(conversation_id, "conversation_id")
        with self.transaction() as tx:
            row = tx.execute(
                "SELECT message_id,state FROM outbox WHERE ack_token=? AND conversation_id=?",
                (ack_token, conversation_id),
            ).fetchone()
            if row is None:
                return False
            if row["state"] not in {"SENT", "ACKED"}:
                return False
            if row["state"] != "ACKED":
                tx.execute(
                    "UPDATE outbox SET state='ACKED',acked_at=? WHERE ack_token=? AND conversation_id=?",
                    (utcnow(), ack_token, conversation_id),
                )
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
