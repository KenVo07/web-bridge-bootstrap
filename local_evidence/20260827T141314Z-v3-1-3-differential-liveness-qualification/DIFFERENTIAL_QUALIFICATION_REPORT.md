# V3.1.3 Differential Liveness Qualification

Source under test: `factory/remediation-v3-1-3-20260827` @ `8d6214f91db54b4e0d954df2f575c2bfb39cef5e`.
The remediation branch was not modified by this qualification.

## Scope, and what is inherited rather than repeated

The full ChatGPT autonomous bootstrap was **not** rerun. The accepted V3.1.2
evidence at `implementation/claude-operational-v3-1-2-20260827` @
`689f1f00b05f3b453e95b7a29a2fc54c481ec0dc` remains the authority for assistant
control authorship, automatic ACK, ACK-plus-next-command chaining, the real
`codex-business-2` invocation, Web-visible agent stdout, browser delivery
idempotency, and the end-to-end supervisor loop.

That evidence stays applicable because V3.1.3 changes no protocol, no contract,
no state machine, no ACK rule and no browser classification logic. It changes
only what a daemon cycle does *after* `transport.deliver` has already refused —
a path that, in V3.1.2, ended the cycle. Every behaviour the V3.1.2 canary
proved is reachable through unchanged code.

**No local-agent call was consumed.** The fresh effect used is `git_status`.

## Cycle A — live outbound ambiguity must not kill the cycle

Run against operator-owned Chrome over loopback CDP with the real
`PlaywrightChatGPTTransport`, deliberately configured with an ambiguous outbound
selector (one matching every user turn) so it reproduces the exact fail-closed
class observed in V3.1.2. The transport refuses before touching the composer, so
nothing was filled, nothing was clicked, and no turn was added.

```json
{"code": "TRANSPORT_DELIVERY_ERROR",
 "cause_code": "STATE_ERROR",
 "message": "expected at most one outbound user message match; got 4",
 "message_id": "msg-03c4a4137f9a4c1a81f87f67a2db6634"}
```

| Check | Result |
|---|---|
| Cycle survived the refusal | PASS |
| Error is the structured transport class | PASS |
| Cause is the observed selector-ambiguity class | PASS |
| Nothing marked delivered | PASS |
| Durable result preserved, unACKed (`PENDING`) | PASS |
| No duplicate effect (1 task, 1 effect) | PASS |
| No conversation turn added | PASS |
| Next cycle still polls inbound and survives | PASS |
| Still exactly one effect after repeated cycles | PASS |

## Cycle B — provable browser delivers the same durable result

Run live on a **copy** of the qualified V3.1.2 canary state, with one outbox row
reset to `PENDING` purely as a fixture. The result it delivers is already exactly
visible in the conversation, so the correct behaviour is delivery with zero
clicks and no new turn. The original canary state was never modified and was
re-read afterwards to confirm both rows still `ACKED`.

| Check | Result |
|---|---|
| No delivery error once provable | PASS |
| The *same* durable message delivered (`msg-74dcc05b…`) | PASS |
| Outbox advanced `PENDING` → `SENT` | PASS |
| Exact visible result caused zero clicks (turns 8 → 8) | PASS |
| No duplicate effect | PASS |
| Inbound processing still ran | PASS |

## Restart / retry

A fresh `Coordinator` and transport were constructed over the same durable state,
simulating a daemon restart. The cycle survived, added no conversation turn, and
created no duplicate effect. Inbound processing re-observed the assistant's final
control and re-applied its ACK idempotently, taking the row to `ACKED`, so
nothing remained to deliver.

## Fixture correction worth recording

Cycle A initially produced no `delivery_error` at all. The cause was the fixture,
not the source: the live conversation's newest assistant turn belongs to a
different logical conversation, so the inbound poll raised first and — correctly,
per invariant 12 — suppressed delivery before the outbound path was reached. The
fixture was corrected with an inbound selector matching zero assistant turns so
the outbound path under test is actually exercised. This incidentally re-confirms
that inbound failure still suppresses delivery for the cycle.

## Result

19 of 19 differential checks PASS. Full transcript in
`DIFFERENTIAL_LIVENESS.json`; harness in `differential_liveness_harness.py`.

Browser ownership was honoured throughout: 0 launches, 0 closes, 0 composer
fills, 0 send clicks, 0 new conversation turns, no cookie or storage access, no
observer installed, loopback CDP only.
