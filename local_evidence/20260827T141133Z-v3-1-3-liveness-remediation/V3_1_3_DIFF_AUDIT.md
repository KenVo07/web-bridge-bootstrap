# V3.1.3 Diff Audit against sealed V3.1.2

Base: `factory/remediation-v3-1-2-20260827` @ `e6aa727e925cebad878b2521e069e74dcc1f46df`
(tree `85ca466d79a314cb1c72c6ecb8a6aa40e00c2cbd`, verified before branching).
The V3.1.2 branch was not modified.

Scope: two narrow patches plus the version bump. No refactor.

## Patch 1 — daemon outbound liveness

### The defect

`BridgeDaemon.one_cycle()` called `Coordinator.tick()`, which ran
`reconcile()`, `spawn_prepared()` and `deliver_outbox()` with no exception
boundary. A fail-closed outbound refusal raised inside `transport.deliver()`
therefore escaped `one_cycle()` and could terminate `BridgeDaemon.run()`. This
was observed empirically during V3.1.2 qualification: 24 consecutive cycles were
fatal while an unrelated user turn made the newest outbound turn unprovable, and
inbound polling and recovery stopped along with delivery.

### The fix

A new typed error, `TransportDeliveryError(BridgeError)`, is raised **only**
where `deliver_outbox` calls `transport.deliver`, and only from a `BridgeError`
raised by that call:

```python
try:
    transport.deliver(row["message_id"], framed)
except BridgeError as exc:
    raise TransportDeliveryError(
        str(exc), message_id=..., cause_code=..., delivered=delivered) from exc
self.store.mark_sent(row["message_id"])
```

`tick()` splits the cycle exactly as specified and narrowly catches that one
class:

```python
recovery = self.reconcile()          # fail-hard
launched = self.spawn_prepared(1)    # fail-hard
try:
    delivered = self.deliver_outbox(transport)
except TransportDeliveryError as exc:
    delivered = list(exc.delivered)
    delivery_error = exc.as_dict()
    self.store.observe("DELIVERY_SUPPRESSED", delivery_error)
```

`delivery_error` is returned explicitly and flows out through `one_cycle`.

### What is deliberately **not** downgraded

| Fault | Behaviour |
|---|---|
| `reconcile()` failure | propagates, fail-hard |
| `spawn_prepared()` / launch failure | propagates, fail-hard |
| `store.mark_sent()` database fault | propagates, fail-hard |
| `store.observe()` database fault | propagates, fail-hard |
| Programming faults (`TypeError`, `AttributeError`, …) inside deliver | propagate as themselves |
| Non-`BridgeError` transport faults | propagate as themselves |

Only a `BridgeError` originating in `transport.deliver` is converted. The catch
is typed and scoped to one call site; `tick()` is not wrapped in a generic
`except`.

### Invariants preserved

Nothing is marked delivered, nothing is acknowledged, no effect is rerun, and
the durable outbox row is untouched — the same `message_id` is retried on a later
cycle once the browser is provable. Partial success within one pass is preserved
via `TransportDeliveryError.delivered`, so an earlier real delivery is never
discarded by a later refusal. Suppression is recorded as a `DELIVERY_SUPPRESSED`
observation so it is auditable and never resembles success.

### Regression coverage

`DaemonOutboundLivenessTests`, 10 tests, all covering the required points:

1. outbound ambiguity does not kill `one_cycle`;
2. outbox row remains durable and unACKed;
3. no duplicate effect;
4. the next cycle still polls and processes inbound;
5. the same durable result delivers once the browser is provable;
6. recovery failure still fails hard;
7. launch failure still fails hard;
8. database and programming faults are not downgraded;
9. a conflicting visible result still fails closed;
10. an exact already-visible result still yields zero clicks.

Plus two extra: suppression is never ACK-able and is observed; partial batch
success survives a later refusal.

## Patch 2 — current qualified example selector

`inbound_content_selector` example updated from
`[data-message-author-role='assistant'] [data-message-content-root='true']`
(which matched zero nodes against Chrome 146) to the empirically qualified
`[data-message-author-role='assistant'] div.markdown`, in
`config.example.toml` and in the one test that mirrored the example profile.

The surrounding guidance was strengthened rather than removed: ChatGPT selectors
are explicitly empirical, drift without notice, must be re-qualified before live
use and after any provider UI change, and a stale selector is a configuration
fault that must never be accommodated by loosening frame parsing. The same point
is added to `LIVE_CANARY_RUNBOOK.md`, and `FAILURE_RECOVERY_MATRIX.md` gains a
row for the new nonfatal delivery classification.

## Version

`3.1.2` → `3.1.3` in `source_parts/00_contracts_state.py.inc` and
`pyproject.toml`.

## Gates

materialize and py_compile clean; **94/94** unit tests (84 inherited + 10 new);
**15/15** red team; `factory_verification=PASS`. Counts are as observed; no prior
count was forced.
