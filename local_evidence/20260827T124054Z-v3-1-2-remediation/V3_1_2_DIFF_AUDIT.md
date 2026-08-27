# V3.1.2 Diff Audit against V3.1.1 BASE_HEAD

Base: `75408a0ae4a8fad0ebb91b1d9ee5a7f198d6dd2b` (tree `d3a8b979…`)
Scope: 17 files, +1980 / -313. No file was deleted or renamed; no V3.1.1
evidence directory was touched. This is an operational closure of the Web
supervisor loop, not a factory rewrite.

## What changed, by locked concern

### Supervisor control protocol (items 1-4, 7)
`SupervisorControl` (`WEB_BRIDGE_CONTROL_V1`) is a new strict frame carrying
`{protocol_version, conversation_id, ack_token, command}`. All four keys are
required, unknown keys are rejected, and an embedded command must both match the
control's `conversation_id` and declare `source.provider == "chatgpt"`. A control
with neither an ACK nor a command is rejected. `TransportControl` carries one
causally-ordered observation (ACK before command) plus `author_role`.

### True assistant-role inbound authority (items 7, 8)
`InboundBrowserSnapshot` became `BrowserMessageSnapshot` with an `author_role`
field (the old name is kept as an alias for import compatibility).
`_validate_browser_snapshot` enforces exactly-one page / conversation / message /
identity / content match and, for supervisor inbound, `author_role == "assistant"`.
User-authored content raises `SecurityError` in both the DOM seam and
`Coordinator.process_control`, so it can never become supervisor authority.

### Assistant disclosure (item 9)
Optional `inbound_disclosure_selector`. Zero matches: no expansion. Exactly one:
clicked synchronously before the content node is read. More than one: `StateError`,
fail closed. Because the frame text is read from the *content* selector rather
than the message subtree, disclosure UI labels cannot enter the control frame —
and a frame arriving wrapped in surrounding prose is rejected regardless.

### Scoped acknowledgement (items 5, 6)
`Store.acknowledge(ack_token, conversation_id)` now matches on both columns, and
refuses any row not in `SENT`/`ACKED` — so a `PENDING` result cannot be ACKed and
`SENT != ACKED` holds. `acknowledgement_conversation()` resolves the durable
conversation for a token. Spool ACK files may carry a logical conversation ID in
the body; V3.1.1 empty ACK files stay upgrade-compatible by rebinding to the
durable outbox conversation.

### ACK atomicity (review item A)
`Coordinator.process_control` parses the *entire* control — including the bundled
command — before mutating any ACK state, and validates the command's
conversation against the control's before calling `acknowledge`. A wrong-conversation
or forged token therefore raises before the ACK is consumed and before the bundled
command dispatches. Repeated identical controls are idempotent.

### Conversation-bound, idempotent browser delivery (items 10-12)
`deliver()` re-parses the framed result and refuses it unless `message_id` matches
the durable delivery identity and `conversation_id` matches the configured logical
conversation — both checked before the composer is touched. `_outbound_state`
then classifies the visible turn: `EXACT` returns without a click; a visible frame
with the same `message_id` but different or malformed content raises `StateError`.
Any outbound selector ambiguity raises rather than proceeding on half-trusted DOM.

### Delivery suppression on selector failure (item 12, review item G)
`BridgeDaemon.one_cycle` catches a `poll_controls` failure and calls
`coordinator.tick(None)`, which skips `deliver_outbox` entirely. The durable
result stays `PENDING` and is redelivered on a later healthy cycle.

### Bounded Web-visible output (items 16, 17, 19, I)
Six new `EffectResult` fields — `web_stdout`, `web_stdout_truncated`,
`web_stdout_sha256` and the `stderr` equivalents. `bounded_web_text` truncates on
a UTF-8 boundary (decoding with `errors="ignore"` after the byte cut, so a
codepoint is never split) and digests the inline bytes. The outbox envelope
embeds the full result, so the Web-facing message carries real `run_agent` stdout
rather than only an artifact SHA. `EffectRequest.web_output_max_bytes` is
configurable and bounded to 1..262144.

### V3.1.1 in-flight and receipt compatibility (items 13-15, 18, review item C)
`EffectRequest.web_output_max_bytes` is optional on ingest, so an older in-flight
request stays readable. `EffectResult` accepts the six Web fields as all-present
or all-absent — a partial set is rejected, preventing a silent half-upgrade — and
verifies each digest against its inline content. `RecoveryManager._backfill_legacy_web_output`
upgrades a complete V3.1.1 terminal receipt by deriving bounded output from the
*existing verified artifacts*, without rerunning the effect and without altering
`stdout_artifact`/`stderr_artifact`.

### Launch receipt grace (item 19, review item H)
`RecoveryManager` takes `launch_receipt_grace_seconds` (config-bounded 0.05..60,
default 5.0). A launch-authorized effect with no started receipt reports
`AWAITING_START_RECEIPT` inside the grace window and only becomes
`AMBIGUOUS_LAUNCH_GAP` after it. Ambiguity is still never automatically replayed,
so no duplicate process launch is possible either side of the boundary.

### Configured transport factory (item 20)
`create_transport(config)` returns `SpoolTransport` for `spool`, the CDP transport
for `playwright`, and raises `ContractError` for anything else. `tick` and `daemon`
both route through it instead of hardcoding the spool. The Playwright transport
now *requires* a loopback `cdp_endpoint` of exactly `http://127.0.0.1:9222`, and
`launch_persistent_context` was removed outright — the authenticated-profile launch
path no longer exists in the source.

### Documentation and verifier honesty (items 21, 22)
README, `config.example.toml`, `COMPATIBILITY_AUTHORITY.md`,
`FAILURE_RECOVERY_MATRIX.md`, `LIVE_CANARY_RUNBOOK.md` and `ACCEPTANCE_MATRIX.md`
were updated for operator-owned Chrome CDP, assistant-role inbound, disclosure,
scoped ACK, idempotent delivery, upgrade receipts, conversation mismatch and
launch recovery. `verify_factory.py` wording was corrected so it no longer reads
as an empirical claim of browser compatibility; the browser seam is reported
YELLOW pending live evidence.

## Locked invariants re-checked

All 21 remain intact. Specifically re-verified by independent probe:
PREPARED → SUCCEEDED is still refused (a probe that attempted the shortcut was
rejected with `result cannot resolve task in PREPARED`); durable authorization
still precedes execution; missing evidence becomes AMBIGUOUS and is never
replayed; UI visibility is never ACK authority; ACK is exact-token and
conversation-scoped; argv stays shell-free and allowlisted; protected-branch
mutation stays denied.

## Independent adversarial probe

Review items A-I were exercised by two probes written against the public API,
not by rereading the project's own assertions: 33/33 and 12/12 PASS. Transcript
in `ADVERSARIAL_REVIEW.txt`, sources alongside it.

One residual note, not a defect: in the spool transport an ACK file is renamed
into `acked/` at poll time, before the coordinator validates it. Bundled
ACK+command controls only exist on the browser path, where nothing is consumed
from disk, so the "invalid ACK must not consume the ACK" invariant is unaffected
where it is specified to apply.
