# V3.1.1 — Architecture-Adjudicated Surgical Remediation

The immutable V3.1 baseline exposed two defective fixtures and an over-broad semantic-identity assumption. V3.1.1 corrects the fixtures to traverse the durable launch/RUNNING boundary before successful terminal ingestion, while keeping `PREPARED -> SUCCEEDED` forbidden. It also makes semantic identity an explicit projection: retry-instance IDs and timestamps are ignored, but provider and other source authority, payload, preconditions, and idempotency intent remain binding.

The release is sealed with an executable acceptance matrix and durable handoff. No state ownership, replay, framing, acknowledgement, protected-branch, package, transport, or empirical compatibility invariant is relaxed.
