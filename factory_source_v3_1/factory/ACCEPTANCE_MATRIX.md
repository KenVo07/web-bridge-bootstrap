# Web Bridge Bootstrap V3.1.1 — Acceptance Matrix

This matrix is the durable mapping from locked Factory properties to executable evidence. Test and red-team names below are exact symbols or report case names. Deterministic Factory PASS does not certify the target-host browser, ChatGPT, Codex, or AGY seams; those remain governed by `docs/LIVE_CANARY_RUNBOOK.md` and `docs/COMPATIBILITY_AUTHORITY.md`.

## Deterministic gate contract

| Gate | Executable authority | Acceptance |
| --- | --- | --- |
| Materialization | `python3 materialize.py` | `web_bridge.py` is the byte-for-byte concatenation of the three ordered `source_parts/*.inc` files and compiles. |
| Compilation | `python3 -m py_compile web_bridge.py materialize.py tests/test_web_bridge.py run_red_team.py verify_factory.py` | Every target compiles. |
| Unit/integration/failure/replay | `python3 -m unittest discover -s tests -v` | All discovered tests pass. |
| Adversarial red-team | `python3 run_red_team.py` | All 12 named cases pass and the generated report has zero failures. |
| Clean-copy Factory verification | `python3 verify_factory.py --json factory/verification/FACTORY_VERIFICATION.json` | Every verifier gate passes, materialized bytes match source parts, schemas match runtime actions, and all required source files exist. |

`verify_factory.py` copies the source to a temporary clean directory, omitting generated runtime and reports, and executes the first four gates there before its static audit. `web_bridge.py` and files in `factory/verification/` are generated evidence, not source authority.

## Locked property coverage

| Locked property | Unit/integration evidence | Adversarial evidence | Required outcome |
| --- | --- | --- | --- |
| Exactly one framed command; prose inert | `ContractTests.test_valid_single_frame_round_trip`, `test_arbitrary_prose_is_inert`, `test_multiple_or_nested_frames_are_rejected` | `prose_and_frame_injection` | Prose, prefixes, multiple frames, and nested frames cannot execute. |
| Strict JSON and command contract | `test_duplicate_json_keys_are_rejected`, `test_non_finite_numbers_and_unknown_fields_are_rejected`, `test_deadline_must_be_future_and_after_issue`, `test_runtime_schema_action_parity` | `json_parser_attacks`, `deadline_replay` | Duplicate keys, non-finite numbers, unknown fields, expired commands, and schema drift are rejected. |
| Retry-normalized semantic identity retains authority and intent | `test_semantic_digest_ignores_command_and_message_retry_metadata`, `test_semantic_digest_preserves_provider_and_source_authority`, `test_semantic_digest_preserves_payload_and_idempotency_intent`, `StoreAndRecoveryTests.test_durable_idempotency_and_semantic_deduplication` | `idempotency_and_active_capacity` | `command_id`, `issued_at`, `deadline`, and `source.message_id` do not split retries; `source.provider`, other source authority fields, payload, preconditions, and idempotency intent remain identity-bearing. |
| SQLite owns durable state and continuity | `test_migration_is_idempotent_and_wal_enabled`, `test_logical_conversation_survives_transport_rotation` | No separate red-team case; covered by unit/integration state assertions. | WAL is enabled and logical conversation identity is independent of browser/session rotation. |
| One active task and one durable effect authorization | `test_durable_idempotency_and_semantic_deduplication`, `test_one_active_task_capacity_is_enforced`, `CoordinatorTests.test_spawn_claim_prevents_duplicate_launch` | `idempotency_and_active_capacity` | Duplicate intent reuses its durable task/effect and a project cannot have two active tasks. |
| Launch authorization and terminal transitions | `test_prepared_without_receipt_is_safe_not_started`, `test_spawn_claim_prevents_duplicate_launch`, `test_synchronous_spawn_failure_returns_to_prepared`, `test_terminal_result_and_outbox_are_atomic_and_idempotent` | `launch_authorization_crash_window`, `outbox_false_ack` | `PREPARED -> SUCCEEDED` is forbidden. Normal success follows `PREPARED -> RUNNING -> SUCCEEDED`; synchronous pre-launch failure may return to PREPARED. |
| Uncertain effects are never replayed automatically | `test_launch_gap_is_ambiguous_and_never_replayed`, `test_dead_started_worker_is_ambiguous`, `test_late_matching_result_resolves_ambiguous`, `test_result_identity_mismatch_is_rejected` | `launch_authorization_crash_window`, `dead_worker_and_late_result`, `result_identity_tampering` | Launch gaps/dead workers become AMBIGUOUS; only matching terminal evidence resolves ambiguity. |
| Terminal result, outbox, and acknowledgement durability | `test_terminal_result_and_outbox_are_atomic_and_idempotent`, `test_sent_is_not_acked_and_ack_is_idempotent` | `outbox_false_ack` | Terminal state and outbox insertion are atomic; `SENT` is not `ACKED`; only the exact durable token acknowledges. |
| Contained argv execution and secret hygiene | `SecurityTests.test_shell_git_network_and_unlisted_exec_are_denied`, `test_path_escape_and_symlink_component_are_denied`, `test_environment_allowlist_and_secret_scrubbing` | `command_and_environment_escape`, `path_traversal_and_symlink` | Shell, Git/network escape, unlisted executables, path/symlink escape, and secret leakage are denied. |
| Protected-branch and checkpoint policy | `test_protected_and_wrong_git_branch_are_denied`, `CoordinatorTests.test_git_preconditions_are_enforced_before_acceptance`, `test_mutation_requires_checkpoint_branch` | `protected_branch_and_browser_false_success` | Mutating work requires the registered checkpoint branch; protected branches remain blocked. |
| Artifact and package integrity | `ArtifactPackageTransportTests.test_artifact_corruption_is_detected`, `test_deterministic_zip_and_manifest_verification`, `test_zip_slip_and_zip_symlink_are_rejected`, `test_state_package_round_trip`, `test_prebuilt_package_has_source_fidelity_manifest` | `artifact_and_package_tampering` | Artifacts are content-addressed; packages are deterministic and manifest-verified; unsafe ZIP entries are rejected. |
| Routing and transport truthfulness | `test_endpoint_capacity_and_idempotent_release`, `test_spool_transport_is_durable_and_delivery_idempotent`, `test_playwright_seam_defaults_to_dry_run_and_never_false_acks` | `protected_branch_and_browser_false_success`, `outbox_false_ack` | Capacity leases are durable, spool delivery is idempotent, and a dry/unobserved browser cannot claim delivery or acknowledgement. |
| Agent boundary and diagnostics | `EffectAdapterDoctorTests.test_run_argv_effect_captures_content_addressed_output`, `test_configured_agent_adapter_uses_files_without_shell`, `test_doctor_and_schema_export_are_machine_readable` | `command_and_environment_escape` covers the shared shell-free boundary. | Effects use argv/file contracts, output is content-addressed, and Doctor/schema output is machine-readable. |

## Empirical boundary

The deterministic verifier intentionally reports the ChatGPT Playwright profile/selectors, target-host Codex CLI behavior, and target-host AGY wrapper behavior as YELLOW. They become GREEN only with the live probes and canaries required by the committed runbook. A deterministic Factory PASS is not local release readiness and cannot convert an untested enabled adapter to GREEN.
