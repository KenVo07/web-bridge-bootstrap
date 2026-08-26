# Threat and Correctness Boundary

Web Bridge Bootstrap is a high-authority local tool. Its safety model is not a sandbox claim; it is explicit authorization and auditability.

## Trusted inputs

- Versioned source and migrations.
- Machine-local config owned by the operator.
- An authenticated dedicated browser profile, only after Doctor/preflight qualification.
- Structured Web command envelopes that pass schema, identity, policy, path, and source preconditions.

## Untrusted inputs

- Arbitrary Web prose and page DOM outside the configured message extraction surface.
- Agent stdout/stderr.
- Files created by an agent until observed and validated.
- Replayed browser messages.
- Custom wrapper behavior until locally qualified.
- Quota text/parsing until version-checked.

## Required controls

- No prose execution; strict envelope delimiters and protocol versions.
- Idempotency keys and unique effect keys.
- Worktree realpath containment and symlink-boundary checks.
- Structured argv execution; shell disabled by default.
- Git source preconditions and explicit branch policy.
- No automated merge, direct-main push, release, or cross-project mutation.
- Content-addressed artifacts and digests.
- Atomic effect result files and restart reconciliation.
- Output size caps and secret-redaction hooks.
- Fail-closed behavior for unknown schema, provider selectors, endpoint flags, and capacity.
