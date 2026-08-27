#!/usr/bin/env python3
"""Deterministic clean-copy verifier for Web Bridge Bootstrap V3.1.2."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent
UTC = dt.timezone.utc


def now() -> str:
    return dt.datetime.now(UTC).isoformat().replace("+00:00", "Z")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run(argv: Sequence[str], cwd: Path, timeout: int = 300) -> dict[str, Any]:
    started = now()
    proc = subprocess.run(
        list(argv),
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        shell=False,
        env={
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": os.environ.get("HOME", str(cwd)),
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
            "PYTHONUNBUFFERED": "1",
        },
    )
    return {
        "argv": list(argv),
        "started_at": started,
        "finished_at": now(),
        "exit_code": proc.returncode,
        "output": proc.stdout[-30000:],
        "status": "PASS" if proc.returncode == 0 else "FAIL",
    }


def materialized_bytes(root: Path) -> bytes:
    parts = [
        root / "source_parts/00_contracts_state.py.inc",
        root / "source_parts/01_effects_packages_recovery.py.inc",
        root / "source_parts/02_transports_coordinator_cli.py.inc",
    ]
    return b"".join(path.read_bytes() for path in parts)


DEFECTIVE_BASELINE_HEAD = "676f1a6347152140df59b742662f42e040e06f12"
DEFECTIVE_BASELINE_BRANCH = "factory/pro-v3-1-20260827"
HANDOFF_DOCS = (
    "README.md",
    "docs/FLASH_LOCAL_OWNER_PROMPT.md",
    "docs/LIVE_CANARY_RUNBOOK.md",
    "docs/COMPATIBILITY_AUTHORITY.md",
    "docs/FAILURE_RECOVERY_MATRIX.md",
    "factory/ACCEPTANCE_MATRIX.md",
    "factory/RELEASE_DURABLE_HANDOFF.md",
)
SOURCE_ACQUISITION_VERBS = ("git checkout", "git fetch", "git clone", "git switch", "git reset")


def stale_handoff_identity(root: Path) -> list[str]:
    """Find handoff lines that would send a local owner to the defective V3.1 baseline.

    Naming the defective baseline as forensic context is required, so prose that merely
    mentions it is not a defect. What is a defect is a runnable instruction that acquires
    it as qualification source. Only lines that *begin* with a source-acquisition verb --
    a copy-pasteable command, not a sentence containing one -- are flagged.
    """
    hits: list[str] = []
    for rel in HANDOFF_DOCS:
        path = root / rel
        if not path.is_file():
            continue
        for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.strip().removeprefix("$ ").strip()
            acquires = any(line.startswith(verb) for verb in SOURCE_ACQUISITION_VERBS)
            targets_defect = DEFECTIVE_BASELINE_BRANCH in line or DEFECTIVE_BASELINE_HEAD in line
            if acquires and targets_defect:
                hits.append(f"{rel}:{lineno}: {line}")
    return hits


def static_audit(root: Path) -> dict[str, Any]:
    runtime = root / "web_bridge.py"
    data = runtime.read_bytes()
    text = data.decode("utf-8")
    expected = materialized_bytes(root)
    required_files = [
        "README.md",
        "config.example.toml",
        "pyproject.toml",
        "materialize.py",
        "tests/test_web_bridge.py",
        "run_red_team.py",
        "docs/FLASH_LOCAL_OWNER_PROMPT.md",
        "docs/LIVE_CANARY_RUNBOOK.md",
        "docs/COMPATIBILITY_AUTHORITY.md",
        "docs/FAILURE_RECOVERY_MATRIX.md",
        "factory/ACCEPTANCE_MATRIX.md",
        "factory/RELEASE_DURABLE_HANDOFF.md",
        "schemas/command-envelope-v1.json",
        "schemas/supervisor-control-v1.json",
        "schemas/effect-request-v1.json",
        "schemas/effect-result-v1.json",
        "schemas/state-package-v1.json",
        "schemas/prebuilt-package-v1.json",
    ]
    missing = [item for item in required_files if not (root / item).is_file()]
    forbidden = {
        "shell=True": "subprocess shell execution",
        "os.system(": "os.system execution",
        "eval(": "dynamic eval",
        "pickle.loads": "unsafe pickle deserialization",
    }
    forbidden_hits = {needle: reason for needle, reason in forbidden.items() if needle in text}
    required_snippets = [
        "<<<WEB_BRIDGE_COMMAND_V1>>>",
        "<<<WEB_BRIDGE_CONTROL_V1>>>",
        "AWAITING_START_RECEIPT",
        "AMBIGUOUS_LAUNCH_GAP",
        "one_active_task_per_project",
        "start_new_session=True",
        "shell=False",
        "protected branch mutation forbidden",
        "SENT",
        "ACKED",
        "PlaywrightChatGPTTransport",
        "create_transport",
        "web_stdout",
        "StatePackage",
        "PrebuiltPackage",
        "EXECUTABLE_PROBE",
        "REAL_ADAPTER_COMPATIBILITY",
        "adapter_compatibility",
    ]
    absent_snippets = [needle for needle in required_snippets if needle not in text]
    stale_source_identity = stale_handoff_identity(root)
    schemas: dict[str, Any] = {}
    schema_errors: list[str] = []
    for path in sorted((root / "schemas").glob("*.json")):
        try:
            schemas[path.name] = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            schema_errors.append(f"{path.name}: {exc}")
    command_actions = set(schemas.get("command-envelope-v1.json", {}).get("properties", {}).get("action", {}).get("enum", []))
    expected_actions = {
        "run_argv", "run_agent", "git_status", "git_diff", "git_checkpoint",
        "build_state_package", "build_prebuilt_package", "doctor",
    }
    return {
        "status": "PASS" if not (missing or forbidden_hits or absent_snippets or schema_errors or stale_source_identity or data != expected or command_actions != expected_actions) else "FAIL",
        "materialized_sha256": hashlib.sha256(data).hexdigest(),
        "parts_sha256": hashlib.sha256(expected).hexdigest(),
        "byte_exact_materialization": data == expected,
        "stale_handoff_source_identity": stale_source_identity,
        "missing_files": missing,
        "forbidden_hits": forbidden_hits,
        "absent_required_snippets": absent_snippets,
        "schema_errors": schema_errors,
        "command_action_parity": command_actions == expected_actions,
    }


def source_manifest(root: Path) -> dict[str, Any]:
    ignored_parts = {"__pycache__", ".git", ".pytest_cache"}
    ignored_names = {
        "web_bridge.py",
        "MATERIALIZATION.json",
        "FACTORY_VERIFICATION.json",
        "RED_TEAM_RESULTS.json",
        "SOURCE_MANIFEST.json",
    }
    files: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or any(part in ignored_parts for part in path.parts) or path.name in ignored_names or path.suffix in {".pyc", ".pyo"}:
            continue
        rel = path.relative_to(root).as_posix()
        files.append({"path": rel, "sha256": sha256(path), "size": path.stat().st_size})
    stable = {"schema": "web-bridge-factory-source-manifest/v1", "files": files}
    stable["manifest_sha256"] = hashlib.sha256(
        json.dumps(stable, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return stable


def verify(root: Path) -> dict[str, Any]:
    gates: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="web-bridge-clean-verify-") as td:
        clean = Path(td) / "factory_source_v3_1"
        shutil.copytree(
            root,
            clean,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", "web_bridge.py", "FACTORY_VERIFICATION.json", "RED_TEAM_RESULTS.json", "MATERIALIZATION.json"),
        )
        gates.append({"name": "materialize", **run([sys.executable, "materialize.py"], clean, 60)})
        compile_targets = [
            clean / "web_bridge.py", clean / "materialize.py", clean / "tests/test_web_bridge.py",
            clean / "run_red_team.py", clean / "verify_factory.py",
        ]
        compile_errors: list[str] = []
        for target in compile_targets:
            try:
                py_compile.compile(str(target), doraise=True)
            except Exception as exc:
                compile_errors.append(f"{target.name}: {exc}")
        gates.append({"name": "compile", "status": "PASS" if not compile_errors else "FAIL", "errors": compile_errors})
        gates.append({"name": "unit_integration_failure_replay", **run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], clean, 300)})
        gates.append({"name": "adversarial_red_team", **run([sys.executable, "run_red_team.py"], clean, 300)})
        static = static_audit(clean)
        gates.append({"name": "static_contract_source_fidelity", **static})
        generated_red = clean / "factory/verification/RED_TEAM_RESULTS.json"
        red_report: dict[str, Any] | None = None
        if generated_red.is_file():
            try:
                red_report = json.loads(generated_red.read_text(encoding="utf-8"))
            except Exception as exc:
                gates.append({"name": "red_team_report_parse", "status": "FAIL", "error": str(exc)})
            else:
                gates.append({
                    "name": "red_team_report_parse",
                    "status": "PASS" if red_report.get("status") == "PASS" and red_report.get("failed") == 0 else "FAIL",
                    "summary": {k: red_report.get(k) for k in ("status", "total", "passed", "failed")},
                })
        else:
            gates.append({"name": "red_team_report_parse", "status": "FAIL", "error": "report missing"})
    manifest = source_manifest(root)
    manifest_path = root / "factory/verification/SOURCE_MANIFEST.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    failures = [gate for gate in gates if gate.get("status") != "PASS"]
    yellow_seams = [
        {
            "seam": "ChatGPT role-scoped selectors and operator-owned Chrome CDP attachment",
            "status": "YELLOW",
            "authority": "docs/COMPATIBILITY_AUTHORITY.md",
            "probe": "docs/LIVE_CANARY_RUNBOOK.md",
        },
        {
            "seam": "Codex CLI argv and output behavior on target host",
            "status": "YELLOW",
            "authority": "machine-local config plus recorded Doctor/canary evidence",
        },
        {
            "seam": "AGY wrapper argv and output behavior on target host",
            "status": "YELLOW",
            "authority": "machine-local config plus recorded Doctor/canary evidence",
        },
    ]
    return {
        "schema": "web-bridge-factory-verification/v1",
        "factory_version": "3.1.2",
        "status": "PASS" if not failures else "FAIL",
        "factory_verification": "PASS" if not failures else "FAIL",
        "flash_readiness": "PASS" if not failures else "FAIL",
        "generated_at": now(),
        "python": sys.version,
        "platform": sys.platform,
        "source_manifest_sha256": manifest["manifest_sha256"],
        "gates": gates,
        "failures": [{"name": gate.get("name"), "status": gate.get("status")} for gate in failures],
        "yellow_empirical_seams": yellow_seams,
        "scope_statement": (
            "PASS certifies deterministic factory source, contracts, failure semantics, tests, red-team, and handoff. "
            "It does not fabricate empirical certification of unobserved Chrome CDP attachment, ChatGPT DOM, Codex CLI, or AGY behavior."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--json", dest="json_path", default=str(ROOT / "factory/verification/FACTORY_VERIFICATION.json"))
    args = parser.parse_args()
    root = Path(args.root).resolve()
    report = verify(root)
    output = Path(args.json_path)
    if not output.is_absolute():
        output = root / output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
