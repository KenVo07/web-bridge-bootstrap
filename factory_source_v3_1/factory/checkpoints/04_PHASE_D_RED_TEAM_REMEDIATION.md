# Phase D — Failure Tests, Adversarial Red-Team, and Remediation

## Deterministic gates

- Python compilation of the materializer, materialized runtime, tests, red-team, and verifier.
- Unit/integration/failure/replay suite covering strict command framing, JSON parser abuse, durable deduplication, one-active-task capacity, effect/result identity, transactional outbox, acknowledgement, logical conversation rotation, path and environment security, Git branch policy, package integrity, routing, transport behavior, agent seams, and Doctor/schema output.
- Standalone adversarial red-team producing `factory/verification/RED_TEAM_RESULTS.json`.
- Clean-copy verifier that rematerializes the runtime, reruns all executable gates, audits source invariants, and writes a source manifest.

## Remediation applied

The launch boundary was challenged for a crash between `Popen` and the first worker receipt. The implementation now transactionally claims `effects.state=LAUNCHING` and `tasks.state=RUNNING` before process creation. A second launcher therefore cannot claim the same effect. A synchronous `Popen` failure rolls the claim back to `PREPARED`; a daemon/process loss after authorization but without a trustworthy start/result receipt reconciles to `AMBIGUOUS_LAUNCH_GAP` and is never replayed automatically.

No browser/provider response is treated as a bridge acknowledgement. `SENT` remains distinct from `ACKED`, and only the exact durable ack token advances the outbox.
