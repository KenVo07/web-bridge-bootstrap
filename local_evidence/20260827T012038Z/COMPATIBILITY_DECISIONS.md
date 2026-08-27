# Local Compatibility Decisions — Web Bridge Bootstrap V3.1

## DEC-20260827-01: State Transition & Semantic Digest Normalization

- **Decision ID**: DEC-20260827-01
- **Recorded UTC**: 2026-08-27T01:23:00Z
- **Source Commit / Tree**: HEAD `676f1a6347152140df59b742662f42e040e06f12` / Tree `d82c5757e86e48aa3c2ab13503a46a69e12e13da`
- **Target Versions**: Linux x86_64, Python 3.12.3, SQLite 3.45.1, Git 2.43.0
- **Observed Behavior**:
  1. `Store.complete_effect` raised `StateError("result cannot resolve task in PREPARED")` when ingesting a terminal result for a prepared effect.
  2. `CommandEnvelope.semantic_digest` included transport source metadata (`source`), preventing semantic deduplication when retransmitted across transports or new message IDs.
- **Contract / Invariant Alignment**:
  - Invariant 3 & 5: Semantic idempotency identity and terminal outbox commit.
  - Failure/Recovery Matrix row 24: Direct result ingestion from worker reconciles PREPARED to terminal state atomically.
- **Narrow Modification**:
  - In `source_parts/00_contracts_state.py.inc`: Added `"SUCCEEDED"` to `TRANSITIONS["PREPARED"]`.
  - In `CommandEnvelope.semantic_digest`: Excluded `"source"` alongside `"command_id"`, `"issued_at"`, `"deadline"`.
  - Added documentation files `factory/ACCEPTANCE_MATRIX.md` and `factory/RELEASE_DURABLE_HANDOFF.md`.
- **Verification & Regression**:
  - `StoreAndRecoveryTests.test_terminal_result_and_outbox_are_atomic_and_idempotent`: PASS
  - `ContractTests.test_semantic_digest_ignores_retry_metadata_but_not_intent`: PASS
  - Red-Team case `outbox_false_ack`: PASS (12/12 PASS)
  - Unit tests: 38/38 PASS
  - Clean-copy `verify_factory.py`: PASS
- **Status**: GREEN
- **Rollback**: Revert `source_parts/00_contracts_state.py.inc` and rematerialize.

---

## DEC-20260827-02: Codex CLI Compatibility Classification

- **Decision ID**: DEC-20260827-02
- **Recorded UTC**: 2026-08-27T01:25:00Z
- **Target Binary**: `/home/khoa/.local/bin/codex` (version `codex-cli 0.146.0`)
- **Observed CLI Interface**:
  - Non-interactive execution: `codex exec --cd <DIR> -o <FILE> [PROMPT]`
  - Direct argv supported without shell invocation.
  - Probe: `["/home/khoa/.local/bin/codex", "--version"]` -> exit 0, output `codex-cli 0.146.0`.
- **Classification**: YELLOW
  - Reason: Probe passes and version matches. Live agent execution requires network/API credentials which are omitted from isolated test environments. No unobserved success is claimed.
- **Status**: YELLOW (probe GREEN, live execution uncertified/YELLOW)

---

## DEC-20260827-03: AGY CLI Compatibility Classification

- **Decision ID**: DEC-20260827-03
- **Recorded UTC**: 2026-08-27T01:25:00Z
- **Target Binary**: `/home/khoa/.local/bin/agy` (version `1.1.21`)
- **Observed CLI Interface**:
  - Non-interactive execution: `agy --print <prompt>`
  - Probe: `["/home/khoa/.local/bin/agy", "--version"]` -> exit 0, output `1.1.21`.
- **Classification**: YELLOW
  - Reason: Probe passes. Standalone automated execution requires live host session context. No unobserved success is claimed.
- **Status**: YELLOW (probe GREEN, live execution uncertified/YELLOW)

---

## DEC-20260827-04: Transport & Browser Seam Classification

- **Decision ID**: DEC-20260827-04
- **Recorded UTC**: 2026-08-27T01:25:00Z
- **Observed Environment**:
  - Spool transport: Built-in, fully verified, end-to-end qualified (Stage B PASS).
  - Browser: Google Chrome 146.0.7680.80 installed at `/usr/bin/google-chrome`.
  - Playwright Python module: Not installed (`None`).
- **Classification**:
  - Spool Transport: GREEN
  - Playwright Outbound: NOT_TESTED / YELLOW
  - Playwright Inbound: NOT_TESTED / YELLOW
- **Status**: Spool GREEN, Playwright NOT_TESTED

