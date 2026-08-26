# Web Bridge Bootstrap

Web Bridge Bootstrap is a small, durable local control plane that removes the human copy/paste relay between a Web reasoning conversation and local development agents. It validates structured Web commands, journals local effects, runs authorized commands or agent endpoints, collects Git/test evidence, and returns compact results through a replaceable Web transport.

The V0 implementation targets Ubuntu 24.04, Python 3.12, one active task, ChatGPT Web as the first provider, and four local endpoint identities: `codex-plus`, `codex-business`, `codex-business-2`, and `agy`.

This factory branch is intentionally isolated. It must not be merged or pushed to `main` by automated factory tooling.

See `00_FACTORY_PACKAGE.md`, `docs/adr/ADR-0001-core-architecture.md`, and `LOCAL_OWNER_RUNBOOK.md`.
