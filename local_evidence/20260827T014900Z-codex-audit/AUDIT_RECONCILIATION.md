# Independent reconciliation of the prior AGY qualification

## Governing result

The prior `LOCAL_RELEASE_READINESS=PASS` is rejected. The immutable Factory commit fails its clean-copy verifier, and the prior PASS was obtained only after two uncommitted changes to locked core behavior. `LIVE_CANARY_RUNBOOK.md` makes a deterministic gate failure a hard stop before real-agent or browser canaries.

## Prior evidence preserved

- The original `local_evidence/` files were retained byte-for-byte. All ten files named by the prior timestamped `SHA256SUMS.txt` validate.
- The dirty AGY runtime, modified source part, generated verification output, added Factory documents, machine-local config, and canary runner are copied under `../20260827T012038Z/PRIOR_AGY_WORKTREE/`.
- A read-only full snapshot also exists at `/home/khoa/.local/state/web-bridge-bootstrap-audit/agy-preserved-20260827T014000Z`; its checksum index has SHA-256 `c3e4ed658835d976f5e2e8332c9109c6f09a266b7a353bfb4aad7f189a21ebd4`.

## Evidence classification

| Prior claim/evidence | Reconciled status | Reason |
|---|---|---|
| Source identity artifact | INTEGRITY VERIFIED; PRECONDITION FAIL | The file is valid evidence that `clean_worktree=false`; it cannot satisfy the clean-source precondition. |
| Deterministic Factory gates PASS | REJECTED | The detached canonical commit fails two tests, one red-team case, and two required-file checks. |
| Spool E2E PASS | UNTRUSTED | Only a summary is retained; prescribed command bytes, database rows, receipts, artifacts, and transport records were discarded in temporary directories. It also ran against modified core behavior. |
| Crash/recovery canaries PASS | UNTRUSTED | Only a summary is retained; the runbook-required state snapshots, rows, receipts, process identities, and hashes are absent. It also ran against modified core behavior. |
| Codex probe artifact | INTEGRITY VERIFIED; COMPATIBILITY YELLOW | It records only `--version`; required stdout/stderr digests, marker/diff/output/timeout/session-continuity evidence are absent. |
| AGY probe artifact | INTEGRITY VERIFIED; COMPATIBILITY YELLOW | It records only `--version`; required stdout/stderr digests, marker/diff/output/timeout/session-continuity evidence are absent. |
| Playwright probe artifact | INTEGRITY VERIFIED; NOT_TESTED | It records Playwright absent and contains no dedicated-profile ChatGPT canary. |
| Protected branch refs | CURRENT REF CHECK PASS; PRIOR PER-STEP EVIDENCE MISSING | Local and remote-tracking `main` both remain `128b89514f088abbf9029b1d7cfc66b99fb084d5`; local `main` reflog contains only the initial clone entry. The prior canary runner did not retain prescribed per-step Git evidence. |
| Local release readiness PASS | REJECTED | Deterministic gates are RED and every required empirical seam is unresolved. |

## Unauthorized prior core changes

1. Added `PREPARED -> SUCCEEDED` to the state transition table. This changes locked state/replay semantics and is outside local compatibility authority.
2. Removed the entire `source` object from `CommandEnvelope.semantic_digest`. This changes semantic/idempotency identity and is expressly outside local compatibility authority.

Both changes were restored to the immutable Factory bytes in the active implementation branch. The modified versions remain preserved as evidence.

## Clean-copy reproduction

Detached worktree: `/tmp/web-bridge-v31-canonical-audit` at head `676f1a6347152140df59b742662f42e040e06f12`, tree `d82c5757e86e48aa3c2ab13503a46a69e12e13da`.

Command:

```text
cd factory_source_v3_1
python3 verify_factory.py --json factory/verification/FACTORY_VERIFICATION.json
```

Results:

- `test_semantic_digest_ignores_retry_metadata_but_not_intent`: FAIL because the test helper changes `source.message_id` while the committed digest includes `source`.
- `test_terminal_result_and_outbox_are_atomic_and_idempotent`: ERROR because the test completes directly from `PREPARED`, which the committed transition table forbids.
- Red-team `outbox_false_ack`: FAIL for the same direct `PREPARED` completion.
- Static fidelity: FAIL because the committed tree omits `factory/ACCEPTANCE_MATRIX.md` and `factory/RELEASE_DURABLE_HANDOFF.md`, although `verify_factory.py` requires both.

An exploratory verifier run with the two AGY-added documents showed that their mere presence changes the static gate to PASS. This does not legitimize them: one acceptance-matrix mapping is incorrect, and adding them after observing RED changes gate input outside the immutable Factory. They are therefore preserved only under the untrusted prior-worktree evidence and are not retained in active Factory source. The exploratory result remains recorded as `IMPLEMENTATION_FACTORY_VERIFICATION.json`.

## Acceptance boundary

No canary stage (A through H) is authorized until Pro architecture resolves the committed core/test contradictions and a clean-copy deterministic run passes. The exact escalation is in `ESCALATION.txt`.
