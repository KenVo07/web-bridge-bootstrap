# Failure and Recovery Matrix — Web Bridge Bootstrap V3.1.2

The bridge prefers explicit ambiguity over unsafe replay. “Automatic replay” below means repeating the local mutation, not redelivering an already durable outbox message.

| Failure or observation | Durable/observable evidence | Automatic action | Required operator/local-owner action | Mutation replay policy | Resulting state or gate |
|---|---|---|---|---|---|
| Arbitrary assistant prose or legacy command frame without a supervisor-control frame | Exact assistant body | Treat as inert | None | Never | No task/effect |
| Non-whitespace outside one control frame, nested frame, or multiple control frames | Raw bounded assistant-turn bytes and parser error | Reject | Correct supervisor output; never normalize permissively | Never | No task/effect |
| Control is user-authored or assistant identity/content selectors are ambiguous | Role attribute and selector counts | Reject before parsing/dispatch | Narrow/repair machine-local selectors | Never | No task/effect; security gate |
| Control conversation/provider differs from configured authority | Control and embedded command fields | Reject | Correct the supervisor contract | Never | No task/effect |
| Duplicate JSON key, NaN/Infinity, unknown field, unsupported version/action | Parser error with field/reason | Reject | Correct producer contract | Never | No task/effect |
| Expired deadline or deadline not after issue time | Envelope timestamps | Reject | Issue a new intentional command with new evidence | Never reuse expired command | No task/effect |
| Unknown project or unauthorized project root | Project lookup/path evidence | Reject | Register/narrow root correctly | Never | No task/effect |
| Git HEAD/tree/branch/cleanliness precondition fails | Actual Git status and expected values | Reject before acceptance | Rebase/reissue command or restore expected source | Never under failed precondition | No task/effect |
| Mutating command on wrong/protected branch | Current and configured branch | Reject before acceptance | Check out authorized checkpoint branch | Never on protected branch | No task/effect; security gate |
| Duplicate command ID, idempotency key, or semantic intent | Existing task row and semantic digest | Return existing task/result | Inspect existing status | Never create second effect | Existing task retained |
| Another V0 task is PREPARED/RUNNING/AMBIGUOUS | Partial unique index and active row | Reject with capacity error | Wait, resolve, or cancel according to evidence | Never bypass one-active-task rule | Existing active state retained |
| Daemon stops before acceptance transaction commits | No task/effect row | Poll input again | None | Safe because no durable intent | No task/effect |
| Daemon stops after PREPARED/request durability but before launch claim | Task/effect PREPARED, request file, no started/result | Reconcile as `SAFE_NOT_STARTED`; launcher may claim once | Observe next launch | At most once; safe to launch | PREPARED |
| Two launchers race for one PREPARED effect | Conditional transaction on effect state | One claims LAUNCHING; others skip | None | Only winner may launch | LAUNCHING/RUNNING |
| `Popen` raises synchronously | No child; exception is conclusive | Transactionally return effect/task to PREPARED | Correct local executable/config and retry | Safe after conclusive non-launch | PREPARED |
| LAUNCHING has no receipt but is inside bounded launch grace | Persisted effect `updated_at`; no valid started/result receipt | Reconcile `AWAITING_START_RECEIPT`; do not launch or mark terminal | Wait only until configured grace expires | **Never automatically replay** | LAUNCHING/RUNNING |
| Crash after LAUNCHING authorization; grace expires without trustworthy receipt | Persisted effect `updated_at`; no valid started/result receipt | Reconcile `AMBIGUOUS_LAUNCH_GAP` | Find external evidence or provide matching terminal result; otherwise cancel with audit | **Never automatically replay** | AMBIGUOUS |
| Valid started receipt; PID, boot ID, and start ticks still match | `started.json` plus `/proc` observation | Reconcile `STILL_RUNNING` | Monitor bounded timeout/result | Never while matching process lives | RUNNING |
| Valid started receipt; worker no longer matches; no result | Started receipt, dead/mismatched process, no result | Reconcile `AMBIGUOUS_NO_RESULT` | Inspect side effects/Git/artifacts; resolve with evidence | **Never automatically replay** | AMBIGUOUS |
| Started receipt identity differs from effect/task | Receipt bytes and expected IDs | Mark ambiguous; reject receipt | Preserve possible tampering/corruption evidence | Never | AMBIGUOUS / security investigation |
| Atomic result file exists but DB not updated | Matching terminal `result.json` | Ingest exactly once; complete task and outbox transaction | None unless result invalid | Do not rerun effect | Terminal task + PENDING outbox |
| Complete V3.1.1 request/result receipt is present during upgrade | Exact legacy fields and verified stdout/stderr artifact digests | Default the new request ceiling; derive bounded UTF-8 Web fields from the unchanged full artifacts; ingest once | Preserve original receipt/artifacts and record upgraded durable result | Do not rerun effect | Terminal task + bounded PENDING outbox |
| Result file is invalid JSON, unknown schema, nonterminal, or identity-forged | Result bytes/hash and validation error | Reject; do not complete task | Preserve evidence; determine corruption/tampering | Never until resolved | RUNNING/AMBIGUOUS; release blocked |
| Matching late result arrives for AMBIGUOUS effect | Terminal result identity matches durable effect/task | Resolve AMBIGUOUS and create outbox once | Verify side effects against result | Do not rerun effect | SUCCEEDED/FAILED/CANCELLED |
| Conflicting second terminal result arrives | Existing terminal result and new bytes | Reject conflict | Investigate corruption or duplicate worker | Never | Existing terminal state retained; release blocked |
| DB transaction fails before terminal result/outbox commit | Result file may exist; no partial committed pair | Roll back; restart reconciliation ingests result | Verify DB integrity | Do not rerun effect | Prior state until ingestion |
| Terminal task/outbox committed; daemon stops before delivery | Task/result/outbox row durable | Redeliver same message ID | None | Redelivery only; no local mutation | PENDING/SENT outbox |
| Transport delivery raises before completion | Outbox PENDING or prior SENT | Retry bounded delivery of same message ID | Repair transport or fall back to spool | Redelivery only | PENDING/SENT |
| Provider shows message but no exact bridge ack token | Transport observation only | Keep SENT; may redeliver according to policy | Supply/observe exact ack token | No local mutation replay | SENT |
| Forged/unknown ACK or exact token observed in another conversation | Scoped ACK lookup misses | Reject the whole control; do not dispatch its bundled command | Investigate producer if repeated | None | SENT/PENDING unchanged; no next task |
| Valid scoped ACK plus next command | One assistant control; prior SENT row; embedded command | ACK first, then accept command if no older outstanding result remains | None | Command semantic/idempotency replay rules apply | Prior ACKED; one next task/effect |
| Exact ack token repeated | Existing ACKED row | Idempotently retain ACKED | None | None | ACKED |
| Browser page reload/replacement | Logical conversation row plus new physical session observation | Rotate transport session; increment generation; replace old session | Re-probe selectors if needed | Never create a second effect | Same logical conversation |
| Browser selector matches zero elements | Probe evidence | Do not send/extract | Update machine-local selector only after human confirmation | None | YELLOW |
| Browser selector matches multiple/wrong conversation, assistant, or user elements | Match counts, role attributes, and scope | Stop browser operation | Narrow scope, add fake/regression test, rerun gates | None | RED until resolved |
| Assistant disclosure selector matches multiple controls | Bounded newest assistant turn and disclosure match count | Stop browser operation before content extraction | Qualify one exact disclosure selector or leave it unset when messages are not collapsed | None | RED until resolved |
| Exact durable user-authored result is already latest and visible | Durable frame and normalized body equality | Return delivery success without clicking | None | Redelivery is click-free | PENDING/SENT may advance to SENT; never ACKED by visibility |
| Same durable result message ID is visible with conflicting content | Durable frame and observed user body | Fail closed before click | Preserve DOM/hash evidence and investigate | Never overwrite or duplicate-click | RED; outbox remains PENDING/SENT |
| Durable result conversation differs from configured browser conversation | Durable frame and configured logical ID | Reject before composer interaction | Repair routing/configuration; never send cross-conversation | Never click | PENDING/SENT unchanged; RED |
| Browser click/send timeout or provider challenge | UI/timeout observation; durable outbox | Preserve same message ID; no success inference | Re-probe; retry only when exact-visibility check can classify safely | Never rerun effect | YELLOW/RED; outbox not ACKED |
| Codex/AGY executable missing | Doctor/probe result | Do not launch | Correct local path or mark NOT_INSTALLED | None | YELLOW/NOT_INSTALLED |
| Agent flags/output location changed but direct bounded behavior exists | Version, argv, output evidence | Fail current effect conclusively if needed | Narrow adapter/config update + fake + regression + full verifier | New intentional task only after fix | YELLOW -> GREEN after evidence |
| Agent wrapper requires shell, unrestricted secrets, or writes outside worktree | Probe/canary evidence | Disable adapter | Escalate; choose safe wrapper | Never bypass boundary | RED |
| Agent process times out or exits nonzero with conclusive evidence | Exit/timeout and artifacts | Write FAILED terminal result | Inspect result; issue new command only if intentional | No automatic replay | FAILED |
| Agent stdout/stderr exceeds Web inline ceiling | Full content-addressed artifact plus bounded inline bytes/digest/truncation flag | Preserve full artifact; send only UTF-8-safe bounded inline text | Retrieve artifact locally if more detail is needed | None | Terminal result remains bounded and auditable |
| Agent/native session remains open without conclusive result | Process/session observation | Do not infer success | Terminate/inspect; classify RUNNING or AMBIGUOUS | Never automatically replay | RUNNING/AMBIGUOUS |
| Endpoint health not GREEN or capacity exhausted | Endpoint/lease rows | Reject or defer acquisition | Repair endpoint/release valid lease | No task bypass | Capacity/YELLOW |
| Daemon stops with active endpoint lease | Lease + task/effect evidence | Reconcile task first; release only when ownership conclusion is safe | Audit endpoint use | Never use lease release as mutation proof | Task-dependent |
| Artifact digest mismatch | Artifact path, expected digest, actual bytes | Block read/package/release | Preserve corrupt bytes; restore from verified source | Never trust corrupt artifact | RED |
| Package has zip-slip, duplicate, symlink, missing manifest, or digest mismatch | ZIP metadata/manifest error | Reject extraction/package | Rebuild from canonical source | Never install/restore | RED |
| StatePackage restore destination nonempty | Destination listing | Reject | Use empty isolated destination | None | Restore blocked |
| Restored SQLite integrity check fails | `PRAGMA integrity_check` | Block activation | Preserve package; restore another verified copy | Never migrate corrupt state automatically | RED |
| Source manifest HEAD/tree/file hash mismatch | Git/source manifest evidence | Block release | Return to canonical commit and rebuild | None | RED |
| SQLite integrity check fails in active state | Database copy and integrity output | Stop daemon/adapters | Snapshot files, recover from verified StatePackage, investigate storage | Never continue mutations | RED |
| Disk full or atomic rename/fsync fails | OS error; temp/final path state | Fail current operation without claiming success | Free space; verify target and DB/artifact integrity | Retry only after conclusive non-commit or reconciliation | FAILED/AMBIGUOUS depending launch |
| Host reboot changes boot ID while a worker was RUNNING | Started receipt boot ID differs | Process identity no longer trusted | Reconcile side effects/result evidence | Never automatically replay | AMBIGUOUS unless result exists |
| Operator requests manual AMBIGUOUS resolution | Audit request plus evidence-backed terminal result | Accept only matching terminal result through resolution command | Attach evidence and rationale | Never edit rows directly; no replay | Terminal or remains AMBIGUOUS |
| Factory verifier/red-team fails | Gate output and report | Block packaging/release | Fix source, add regression, rerun clean-copy gates | N/A | Factory FAIL |
| Empirical seam untested | Missing target-host evidence | Keep disabled/dry-run/spool | Run prescribed probe/canary | N/A | YELLOW, not GREEN |

## Manual ambiguity resolution rule

A task may leave AMBIGUOUS only through a matching terminal result whose `effect_key` and `task_id` agree with durable state, or through an explicitly audited cancellation decision that preserves evidence. Direct database edits are forbidden. A new intentional task may be issued only after the prior ambiguity is resolved and its effect is proven not to require replay.
