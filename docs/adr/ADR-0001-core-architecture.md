# ADR-0001 — Durable Single-Daemon Architecture

- Status: Accepted for V0/V1 factory prebuild
- Date: 2026-08-27
- Scope: Web Bridge Bootstrap

## Decision

Use Python 3.12 and the standard library for a small local daemon with SQLite WAL state, a content-addressed artifact store, detached effect-runner processes, strict versioned JSON contracts, Git CLI adapters, endpoint adapters, and replaceable Web transports.

Correctness is owned by bridge state and local observations. Browser tabs and native local-agent conversation sessions are replaceable optimizations, never durable truth.

## Narrow component model

1. **Protocol boundary** — parses only explicit versioned command envelopes. Arbitrary prose is inert.
2. **SQLite store** — projects, runs, conversations, tasks, dispatches, effects, observations, checkpoints, packages, endpoint state, transport sessions, metrics, and durable Web outbox.
3. **Coordinator** — transactionally accepts/rejects dispatches, enforces one-active-task V0, preconditions, idempotency, and state transitions.
4. **Effect runner** — a small detached process executes one already-authorized command/agent effect and atomically writes a terminal result. Restart reconciliation consumes this evidence; it never blindly repeats an ambiguous mutation.
5. **Adapters** — Git, artifacts, agent launchers, usage probes, PrebuiltPackage, StatePackage, and Web transport.
6. **Transports** — JSONL spool/fake for deterministic operation and tests; ChatGPT Playwright adapter with disposable pages and a machine-local selector profile for live integration.
7. **CLI/Doctor** — a single operational surface and machine-readable readiness report.

No HTTP microservice estate, message broker, generic workflow engine, Kubernetes layer, local LLM supervisor, or permanent browser observer is introduced.

## Adversarial requirements resolved

### Full unattended autonomy vs arbitrary Web prose

Autonomy applies only after a command passes strict schema validation, project/worktree authorization, action policy, and source preconditions. Commands are argv arrays; shell execution is disabled unless explicitly enabled in machine-local config. Git merge and direct-main push are never authorized by the daemon.

### Daemon restart vs duplicate local mutations

The coordinator commits `PREPARED` plus a unique idempotency/effect key before launch. The detached effect runner writes an atomic result file. On restart, the daemon reconciles result file, process identity, Git state, and artifacts. A dead process without conclusive result becomes `AMBIGUOUS`; it is not automatically replayed.

### Browser reload/rotation vs same logical conversation

Logical conversation IDs are persisted independently from physical URL/page/session observations. The durable Web outbox records every result before transport delivery and tracks acknowledgement separately. Page replacement cannot create a second local effect.

### One active task vs future extension

All identities are scoped by project/run/task. A runtime slot record enforces one active task now; more slots can be added later without changing identity or journal schemas.

### Unknown custom wrappers and quota surfaces

Endpoint command templates and capability evidence are explicit config/state. An endpoint is unqualified until local probes pass. Usage `UNKNOWN` is first-class and cannot be promoted to known capacity. Deterministic routing falls back to AGY only when task policy permits; otherwise it asks Web for a decision.

### Source fidelity vs legitimate machine-local secrets

Source defines schemas, probes, config shape, migrations, tests, and expected capabilities. Credentials/browser profile/auth remain machine-local, but Doctor reports their required presence/readiness without exposing secrets.

## Alternatives rejected

- **Long-lived extension/MutationObserver as core transport:** rejected because of prior severe tab lag and hidden DOM coupling.
- **Browser tab as queue/state store:** rejected because reload/rotation would corrupt correctness.
- **Local agent session as continuation truth:** rejected because account exhaustion/crash requires endpoint-independent checkpoints.
- **In-process subprocess only:** rejected because daemon death would lose terminal observation.
- **Generic distributed agent platform:** rejected as unnecessary V0 architecture and a source of rewrite debt.
- **Node/TypeScript core:** viable, but Python 3.12 standard library gives SQLite, subprocess, TOML, hashing, ZIP, HTTP-free bootstrap, and Ubuntu 24.04 availability with a smaller dependency surface.

## Consequences

- Source-only verification can run without network or provider credentials.
- Live ChatGPT selectors, browser auth, wrapper syntax, PTY behavior, and quota probes remain bounded empirical seams.
- Detached effects improve recovery but require careful PID/start-time/result-file reconciliation and cancellation semantics.
- SQLite is local durable truth; StatePackages export local facts when GitHub alone is insufficient.
