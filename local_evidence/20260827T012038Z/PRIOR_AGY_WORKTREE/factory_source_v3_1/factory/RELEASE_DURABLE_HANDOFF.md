# Release and Durable Handoff — Web Bridge Bootstrap V3.1

## Handoff principles

1. Remote canonical source is the sole source of truth.
2. Deterministic factory gates verify architecture, security invariants, state transitions, and recovery policies.
3. Target-host empirical seams (ChatGPT Playwright selectors, Codex CLI, AGY wrapper) are governed by `docs/COMPATIBILITY_AUTHORITY.md` and qualified by `docs/LIVE_CANARY_RUNBOOK.md`.
4. No empirical certification is fabricated; unobserved seams remain `YELLOW` or `NOT_INSTALLED`.
5. Local qualification generates verifiable evidence bundles with SHA-256 digests.
