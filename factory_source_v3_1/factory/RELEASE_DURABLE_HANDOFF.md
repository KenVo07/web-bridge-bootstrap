# Web Bridge Bootstrap V3.1.1 — Durable Release Handoff

## Release identity and authority

- Defective immutable baseline: `676f1a6347152140df59b742662f42e040e06f12`.
- Surgical remediation branch: `factory/remediation-v3-1-1-20260827`.
- The ordered files in `source_parts/` are runtime source authority. `materialize.py` deterministically generates `web_bridge.py` from them.
- `docs/FLASH_LOCAL_OWNER_PROMPT.md`, `docs/LIVE_CANARY_RUNBOOK.md`, `docs/COMPATIBILITY_AUTHORITY.md`, and `docs/FAILURE_RECOVERY_MATRIX.md` govern target-host qualification and compatibility changes.
- `factory/ACCEPTANCE_MATRIX.md` maps the deterministic Factory claims to executable evidence.

This handoff does not authorize changes to state ownership, idempotency/replay semantics, framing, acknowledgement semantics, protected-branch policy, or the other locked product properties.

## V3.1.1 adjudicated corrections

1. The state-machine invariant remains unchanged: `PREPARED -> SUCCEEDED` is forbidden. Normal successful ingestion follows a durable launch claim and `PREPARED -> RUNNING -> SUCCEEDED`. `AMBIGUOUS` may reach a matching terminal state when evidence resolves uncertainty. The former direct-success unit and red-team fixtures were corrected; the transition table was not weakened.
2. `CommandEnvelope.semantic_identity_projection()` explicitly removes retry-instance fields: top-level `command_id`, `issued_at`, and `deadline` are absent from the projection, and only `source.message_id` is removed from `source`. `source.provider`, every other source authority field, payload, preconditions, and `idempotency_key` remain identity-bearing.
3. The acceptance matrix and this handoff are required Factory inputs and are checked by the clean-copy static audit.

## V3.1.1 adversarial review closure

4. **Handoff source identity.** `docs/FLASH_LOCAL_OWNER_PROMPT.md` previously instructed the local owner to `git fetch`/`git checkout --detach origin/factory/pro-v3-1-20260827`, which resolves to the defective baseline `676f1a6347152140df59b742662f42e040e06f12`. A local owner following it would have qualified the exact bytes V3.1.1 corrects. The prompt now pins the remediation branch, checks out by exact commit rather than branch name, and refuses to continue unless HEAD is not the defective baseline, the baseline is an ancestor of HEAD, and the V3.1.1 contracts and factory version are present in the tree. The defective baseline and branch are still named as forensic context; they are no longer an acquisition target. `verify_factory.py` enforces this with the `stale_handoff_source_identity` field of the static audit, which flags any handoff line pairing a source-acquisition verb with the defective identity. `factory/pro-v3-1-20260827` was not moved, rewritten, or deleted.
5. **Doctor readiness scope.** Doctor is a local diagnostic and its `agent:<name>` and Playwright `web` checks were GREEN on nothing more than a `--version` exit code or a successful `import playwright` — with no field distinguishing that from qualified adapter compatibility. The probe information is retained (it is useful and correct within its scope) and is now explicitly scoped: every check carries `scope` (`EXECUTABLE_PROBE`, `DETERMINISTIC_LOCAL_TRANSPORT`), every agent and Playwright check carries `adapter_compatibility: YELLOW` with its promotion authority, and the report carries `overall_scope` plus a `real_adapter_compatibility` block fixed at YELLOW. Doctor cannot emit `REAL_ADAPTER_COMPATIBILITY: GREEN` in any configuration.
6. **Precondition acceptance claim.** `test_git_preconditions_are_enforced_before_acceptance` proves only that a matching precondition is accepted and a mismatched `expected_head` raises `StateError`. It does not prove the "before acceptance" half of its own name, it never exercises `expected_tree`, `expected_branch`, or `require_clean`, and it was mapped in the acceptance matrix under protected-branch policy, which it does not evidence at all (it dispatches the non-mutating `git_status`). The architecture-required behavior — `docs/FAILURE_RECOVERY_MATRIX.md` requires "No task/effect" — had no direct executable coverage. `test_failed_git_preconditions_leave_no_task_or_effect` now asserts, for each of the four precondition classes, that rejection leaves zero `tasks` rows, zero `effects` rows, and no effect request directory, and that the same intent is accepted once the preconditions hold. The implementation was already correct; only coverage and the matrix mapping were wrong.

These three corrections changed no locked property. State ownership, launch-claim and `PREPARED`/`RUNNING`/`AMBIGUOUS` semantics, semantic/idempotency identity, acknowledgement semantics, one-active-task capacity, framing, path/security boundary, protected-branch policy, and effect replay rules are byte-identical in behavior to the adjudicated V3.1.1 design.

## Reproduction from a clean checkout

Run in `factory_source_v3_1`:

```bash
python3 materialize.py
python3 -m py_compile \
  web_bridge.py \
  materialize.py \
  tests/test_web_bridge.py \
  run_red_team.py \
  verify_factory.py
python3 -m unittest discover -s tests -v
python3 run_red_team.py
python3 verify_factory.py \
  --json factory/verification/FACTORY_VERIFICATION.json
```

Acceptance requires all unit tests, all 12 red-team cases, and every clean-copy verifier gate to pass. The verifier report must contain `factory_verification: PASS` and `flash_readiness: PASS`, with no missing required files and exact materialization fidelity.

Generated files (`web_bridge.py`, bytecode caches, and `factory/verification/*.json`) are reproducible evidence and are not committed release inputs. Their hashes and time-varying reports are regenerated by the commands above.

## Required invariant readback

Before promotion, independently confirm:

- `SUCCEEDED` is absent from `TRANSITIONS["PREPARED"]`.
- `SUCCEEDED` is present in `TRANSITIONS["RUNNING"]`.
- commands with identical authority/intent but different `command_id`, timestamps, and `source.message_id` have the same semantic digest.
- changing `source.provider`, another source authority field, payload, or `idempotency_key` changes the semantic digest.
- both required Factory documents exist in the clean copy.
- the static audit reports `stale_handoff_source_identity` as empty, so no handoff document sends qualification to the defective baseline.
- a Doctor report with a GREEN `agent:<name>` check still reports `adapter_compatibility: YELLOW` and `real_adapter_compatibility.status: YELLOW`.
- a failed Git precondition leaves zero task rows and zero effect rows.

## Scope boundary after deterministic sealing

Factory/flash readiness means the source contracts and deterministic gates are suitable for local-owner qualification. It does not certify live Codex, AGY, or Playwright behavior. The local owner must preserve deterministic evidence, configure the dedicated profile and enabled adapters, and execute the ordered canaries in `docs/LIVE_CANARY_RUNBOOK.md`. Local release readiness remains forbidden while any enabled real adapter is YELLOW or NOT_TESTED.

This remediation branch must be pushed and remotely read back before handoff. It must not fast-forward or rewrite `factory/pro-v3-1-20260827` as part of this mission.
