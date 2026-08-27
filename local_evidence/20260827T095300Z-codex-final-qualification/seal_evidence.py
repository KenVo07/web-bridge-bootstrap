#!/usr/bin/env python3
from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).resolve().parent
SOURCE_DIRS = (
    ROOT / "local_evidence/20260827T061526Z-claude-qualification",
    ROOT / "local_evidence/20260827T091105Z-codex-browser-qualification",
    ROOT / "local_evidence/20260827T092200Z-codex-inbound-qualification",
    ROOT / "local_evidence/20260827T093900Z-codex-web-agent-web-canary",
    OUTPUT,
)
EXCLUDED = {OUTPUT / "EVIDENCE_SHA256SUMS.txt", OUTPUT / "EVIDENCE_BUNDLE_SHA256.txt"}

paths = sorted(
    path for directory in SOURCE_DIRS for path in directory.rglob("*")
    if path.is_file() and path not in EXCLUDED
)
lines = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(ROOT)}" for path in paths]
manifest = ("\n".join(lines) + "\n").encode("utf-8")
(OUTPUT / "EVIDENCE_SHA256SUMS.txt").write_bytes(manifest)
bundle = hashlib.sha256(manifest).hexdigest()
(OUTPUT / "EVIDENCE_BUNDLE_SHA256.txt").write_text(
    f"EVIDENCE_BUNDLE_SHA256={bundle}\n", encoding="utf-8"
)
print(bundle)
