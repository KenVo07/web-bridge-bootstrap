# V3.1.2 True Autonomous Supervisor Qualification

Live empirical qualification against operator-owned Chrome, 2026-08-27.
Source under test: `factory/remediation-v3-1-2-20260827` @ `e6aa727e925cebad878b2521e069e74dcc1f46df`.
The remediation branch was **not** modified during qualification.

## Host and browser ownership

| Property | Observed |
|---|---|
| Chrome | Google Chrome 146.0.7680.80, operator-launched |
| Profile | `~/.local/share/web-bridge/chatgpt-canary-profile` (dedicated) |
| CDP | `http://127.0.0.1:9222` (loopback, `connect_over_cdp`) |
| Browser launches / closes by bridge | 0 / 0 |
| `launchPersistentContext` | not present in V3.1.2 source |
| Cookie / storage reads | 0 |
| MutationObserver / page watcher | none installed |
| Page reloads | 1, deliberate, required by runbook step 13 |
| Agent endpoint | `codex-business-2` → codex-cli 0.146.0 |

## Selector qualification finding

The `inbound_content_selector` shipped as an example in `config.example.toml`
(`[data-message-author-role="assistant"] [data-message-content-root="true"]`)
matched **zero** nodes against current ChatGPT DOM. The assistant content node is
now `div.markdown`. The example config already states selectors must be
empirically qualified before live use, so this is stale example configuration,
not a source defect. Qualified selector used:
`[data-message-author-role="assistant"] div.markdown`.

No assistant disclosure control was present on any observed turn
(`inbound_disclosure_selector` → 0 matches), exercising the "zero matches, no
expansion needed" branch.

## Autonomous loop result

All three supervisor controls originated in ChatGPT **assistant** replies. The
harness synthesized no `WEB_BRIDGE_CONTROL_V1` or `WEB_BRIDGE_COMMAND_V1` frame
and never called `Store.acknowledge()`; both facts are verifiable in
`canary_harness.py`, and the recorded counters
`local_control_frames_synthesized=0`, `direct_store_acknowledge_calls=0` hold.

| Step | Observed |
|---|---|
| 1 | Operator sent one natural-language bootstrap turn |
| 2 | Assistant emitted control 1, `ack_token=null`, `run_agent` on `codex-business-2` |
| 3 | Daemon polled the assistant turn: `author_role=assistant`, uniquely scoped |
| 4 | Exactly one task and one effect created |
| 5 | `codex-business-2` executed exactly once, exit 0 |
| 6 | `web_stdout` = `WB-V312-AGENTOUT-6DF34898` — the actual agent output |
| 7 | Daemon delivered result 1 as a **user**-authored turn |
| 8 | Assistant emitted control 2: exact result-1 ACK + `git_status` command |
| 9 | Daemon ACKed (SENT→ACKED) *then* accepted exactly one second effect |
| 10 | Daemon delivered result 2 |
| 11 | Assistant emitted control 3: exact result-2 ACK, `command=null` |
| 12 | Daemon ACKed result 2 |
| 13 | Page reloaded, extra cycles run, zero additional clicks, zero new effects |

The `command_id` (`WB-V312-CMD-D567038C`) and the agent output marker
(`WB-V312-AGENTOUT-6DF34898`) are deliberately different strings. The marker was
found inside the Web-visible `web_stdout` field, whose SHA-256 matches its inline
content and whose `truncated` flag is false — so the Web-facing result carries
real `run_agent` output, not a command echo or a bare artifact digest.

## Final durable state

```
assistant_inbound_controls      = 3
tasks                           = 2
effects                         = 2
outbox                          = 2
acked_outbox                    = 2
duplicate_effects               = 0
duplicate_browser_result_clicks = 0
unresolved_ambiguous_effects    = 0
```

DOM corroboration after reload: 3 assistant turns each carrying exactly one
control frame; result 1 and result 2 each appear in exactly one user turn.

## Idempotency and replay

- Assistant re-emitted control 2 on a later cycle. The bridge recorded
  `duplicate=true` and created **no** second effect; the ACK re-applied
  idempotently. Same for control 3 across three extra post-reload cycles.
- Explicit redelivery test: `_outbound_state` for result 2 returned `EXACT`, and
  calling `deliver()` again produced **zero** additional clicks.

## Correction to a recorded field

`send_clicks_observed` and `user_turn_counts` in `CANARY_PHASE1.json` /
`CANARY_PHASE2.json` are derived from counting rendered user turns. ChatGPT
**virtualizes** older turns out of the DOM, so that count is not monotonic and
**undercounts** sends: it reports 1 where 2 results were genuinely delivered.
Those two fields are unreliable and are superseded by the per-message occurrence
counts in `STEP13_RELOAD_IDEMPOTENCY.json`, which count how many turns contain a
given durable `message_id`. That measure is exact for duplicate-click detection
and confirms one occurrence per result. The raw JSON is left unedited so the
original observation remains auditable.

## Two failure-closed events, both correct

1. **Delivery blocked by a stray marker.** The operator-pasted bootstrap prose
   contained a literal result BEGIN marker with no matching END. The newest user
   turn therefore failed `extract_single_frame`, and `_outbound_state` refused to
   classify it, blocking delivery. This is the architecture refusing to act on a
   DOM state it cannot prove. It was resolved by adding one clean user turn, not
   by loosening parsing. `BOOTSTRAP_INSTRUCTION_corrected.txt` names the markers
   instead of writing them literally; the file actually sent is preserved
   verbatim as `BOOTSTRAP_INSTRUCTION_as_sent.txt`.

2. **Partial frame during generation.** One cycle rejected
   `CONTRACT_ERROR: exactly one complete frame is required` while ChatGPT was
   still streaming its reply. The next cycle accepted the completed frame. A
   half-rendered control is correctly inert.

## Open source finding (not fixed here)

`Coordinator.tick()` is not exception-guarded inside `BridgeDaemon.one_cycle()`.
An **inbound** selector failure is caught and degrades gracefully — delivery is
suppressed for that cycle, matching invariant 12. An **outbound** ambiguity
raised by `transport.deliver()` instead propagates out of the entire cycle, so
inbound polling and recovery also stop, and keep stopping while the ambiguous
turn remains newest. Event 1 above is exactly this path: 24 consecutive cycles
were fatal rather than delivery-suppressed.

This fails in the safe direction and corrupts no state, so it is reported rather
than patched: the remediation branch is sealed and modifying it during
qualification was out of scope. Fixing it would not have unblocked this canary,
since delivery would still have correctly refused.

Recommended follow-up: wrap the `tick()` call in `one_cycle` the same way the
`poll_controls()` call already is, so an outbound ambiguity suppresses delivery
for the cycle without halting inbound processing and recovery.

## Protected branches

`main`, `factory/pro-v3-1-20260827`, `factory/remediation-v3-1-1-20260827`,
`implementation/codex-browser-v3-1-1-20260827`,
`release/web-bridge-v3-1-1-20260827` were not modified. No tag or release
pointer was created or moved. The canary ran against a disposable project at
`/tmp/wb-v312-canary/project` on branch `factory/canary`, left clean.
