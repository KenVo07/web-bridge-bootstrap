#!/usr/bin/env python3
"""Deterministically materialize the audited single-file runtime from source parts."""
from __future__ import annotations

import hashlib
import json
import py_compile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PARTS = [
    ROOT / "source_parts/00_contracts_state.py.inc",
    ROOT / "source_parts/01_effects_packages_recovery.py.inc",
    ROOT / "source_parts/02_transports_coordinator_cli.py.inc",
]
TARGET = ROOT / "web_bridge.py"


def main() -> int:
    missing = [str(p) for p in PARTS if not p.is_file()]
    if missing:
        raise SystemExit(f"missing source parts: {missing}")
    data = b"".join(p.read_bytes() for p in PARTS)
    TARGET.write_bytes(data)
    py_compile.compile(str(TARGET), doraise=True)
    report = {
        "schema": "web-bridge-materialization/v1",
        "target": TARGET.name,
        "sha256": hashlib.sha256(data).hexdigest(),
        "parts": [
            {"path": str(p.relative_to(ROOT)), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "size": p.stat().st_size}
            for p in PARTS
        ],
    }
    (ROOT / "factory/verification/MATERIALIZATION.json").parent.mkdir(parents=True, exist_ok=True)
    (ROOT / "factory/verification/MATERIALIZATION.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
