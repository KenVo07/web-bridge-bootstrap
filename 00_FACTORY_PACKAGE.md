# Web Bridge Bootstrap — Factory Package V3.1

## Canonical identity

- Factory input: `WEB_BRIDGE_BOOTSTRAP_PRO_FACTORY_INPUT_V3_1_20260827_AEST.zip`
- Input SHA-256: `f452224ac0149fe747089e4f3f595a95b2fe73d30dcf945ad9c93e2ba74ab156`
- Canonical factory repository: `KenVo07/web-bridge-bootstrap`
- Original V3.1 factory branch: `factory/pro-v3-1-20260827` (head `676f1a6347152140df59b742662f42e040e06f12`)
- `main` mutation: forbidden

> **Superseded source identity.** The V3.1 branch above is a defective immutable baseline, preserved unmodified as forensic evidence. It must not be used as qualification source. The authoritative source of record is the V3.1.1 remediation branch `factory/remediation-v3-1-1-20260827`; establish source identity as directed by `factory_source_v3_1/docs/FLASH_LOCAL_OWNER_PROMPT.md` §2.

## Package purpose

This branch contains the source-first factory implementation of Web Bridge Bootstrap. Remote Git is canonical; ZIPs are derived transport only.

## Architecture in one paragraph

A single Python 3.12 local daemon owns protocol validation, durable SQLite state, idempotency, routing, observations, a Web outbox, and recovery. Mutating local work executes through a detached effect-runner that writes an atomic result file, allowing the daemon to reconcile after restart rather than blindly replay. Git, artifacts, agent endpoints, capacity probes, StatePackages, PrebuiltPackages, conversations, and Web transports are narrow adapters around that core. JSONL spool and fakes make source-only verification deterministic. The ChatGPT Web transport uses disposable pages and a dedicated browser profile, with selector/profile facts isolated as an empirical YELLOW seam.

## Factory progression

1. Remote durability gate and independent readback.
2. Input audit and adversarial architecture freeze.
3. Versioned contracts and state model.
4. GREEN core implementation.
5. YELLOW browser/launcher adapters and empirical probes.
6. Failure/replay tests, red-team, remediation, owner handoff, final remote seal.

The current phase and verified remote checkpoint are recorded in `FACTORY_STATUS.json`.
