# V3.1.1 — Adversarial Review Closure

The V3.1.1 remediation was sealed at `77192ce6b86e6d32ed12129b57424cd4edfbe1ef` with three unreconciled adversarial-review challenges. All three were independently adjudicated against executable source, tests, and the Factory documents. All three were real, and all three were fixed narrowly. No locked property changed.

## Finding 1 — stale handoff target: CONFIRMED

`docs/FLASH_LOCAL_OWNER_PROMPT.md` §2 instructed `git fetch origin factory/pro-v3-1-20260827` and `git checkout --detach origin/factory/pro-v3-1-20260827`. That branch head is `676f1a6347152140df59b742662f42e040e06f12` — the defective baseline. A local owner following the prompt would have qualified the exact bytes V3.1.1 corrects, and would have found `PREPARED -> SUCCEEDED` fixtures and the over-broad semantic identity still present.

The prompt now names the remediation branch, checks out by exact commit (`FETCH_HEAD`) rather than by branch name, and refuses to proceed unless HEAD is not the defective baseline, the baseline is an ancestor of HEAD, and the V3.1.1 contracts and factory version are present in the tree. The defective identity remains documented as forensic context. `factory/pro-v3-1-20260827`, `implementation/codex-v3-1-20260827`, and `main` were not moved, rewritten, or deleted.

Regression evidence: `verify_factory.py` `stale_handoff_identity()`, surfaced as `stale_handoff_source_identity` in the `static_contract_source_fidelity` gate. It flags any handoff line that *begins* with a source-acquisition verb (`git checkout/fetch/clone/switch/reset`) and targets the defective branch or SHA. Prose naming the baseline is deliberately not flagged. Run against the pre-fix document the gate reports both offending lines; against the corrected document it reports none.

## Finding 2 — Doctor GREEN vs real adapter GREEN: CONFIRMED

`Doctor._probe_command` returned `status: GREEN` on any probe exiting `0`, and `PlaywrightChatGPTTransport.probe` returned `GREEN` whenever `import playwright` succeeded and `dry_run` was off — while its own `reason` still said a live selector probe was required. Nothing in the machine-readable output distinguished "the executable answered `--version`" from "this adapter is qualified", so a GREEN `agent:codex` check, or a GREEN `overall`, could be read as adapter certification.

The probe information is useful and correct within its scope, so it was not downgraded; the scope was made explicit instead. Every check now carries `scope` (`EXECUTABLE_PROBE` or `DETERMINISTIC_LOCAL_TRANSPORT`). Every `agent:<name>` and Playwright `web` check carries `adapter_compatibility: YELLOW` naming its promotion authority. The report carries `overall_scope` and a `real_adapter_compatibility` block fixed at YELLOW. Doctor cannot emit `REAL_ADAPTER_COMPATIBILITY: GREEN` in any configuration; promotion happens only through the recorded canaries in `docs/COMPATIBILITY_AUTHORITY.md` §6–§8.

Regression evidence: `EffectAdapterDoctorTests.test_doctor_probe_green_is_not_real_adapter_compatibility_green` (probe exits 0, check is GREEN, compatibility is still YELLOW, every check has a scope) and `test_doctor_playwright_seam_reports_probe_scope_only`.

## Finding 3 — precondition acceptance claim: CONFIRMED

`test_git_preconditions_are_enforced_before_acceptance` proves that a matching `expected_head`/`expected_branch` command is accepted and a mismatched `expected_head` raises `StateError`. It proves neither the "before acceptance" half of its own name — nothing asserted that no durable row was written — nor any behavior for `expected_tree`, `expected_branch`, or `require_clean`. `docs/FAILURE_RECOVERY_MATRIX.md` requires "No task/effect" for this row, and that requirement had no direct executable coverage. The acceptance matrix additionally mapped the test under protected-branch policy, which it cannot evidence: it dispatches the non-mutating `git_status` action.

The implementation was already correct — `Coordinator._assert_preconditions` runs before `Store.accept` — so only coverage and mapping were wrong. `CoordinatorTests.test_failed_git_preconditions_leave_no_task_or_effect` now asserts, for each of the four precondition classes, that rejection leaves zero `tasks` rows, zero `effects` rows, and no effect request directory, and that the same intent is accepted once every precondition holds. This matters because a durable row would consume the idempotency key and the one-active-task slot. The acceptance matrix now maps preconditions to their own row and no longer credits them to protected-branch policy.

## Scope

No change touched SQLite ownership, launch-claim semantics, `PREPARED`/`RUNNING`/`AMBIGUOUS` transitions, semantic or idempotency identity, acknowledgement semantics, one-active-task capacity, command framing, the path/security boundary, protected-branch policy, or effect replay rules. `PREPARED -> SUCCEEDED` remains forbidden and `source.provider` remains identity-bearing.
