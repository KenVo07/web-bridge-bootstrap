# Live Canary and Recovery Runbook — Web Bridge Bootstrap V3.1.2

This runbook converts target-host uncertainty into bounded observations. Use a disposable project repository, a non-protected checkpoint branch, a dedicated bridge state directory, and a dedicated ChatGPT conversation. Never run the first canary against production source or `main`.

## 1. Preconditions

Record all of the following before any canary:

- exact factory source HEAD and tree;
- clean worktree status;
- Python, Git, SQLite, browser, Playwright, Codex, and AGY versions;
- machine-local configuration hash with secret values removed;
- disposable project root and checkpoint branch;
- empty or snapshotted state directory;
- UTC start time and operator identity.

Run `materialize.py`, compilation, unittest, red-team, and `verify_factory.py`. Any failure is a hard stop.

## 2. Evidence conventions

Give every canary a unique identifier, for example `canary-20260827T120000Z-01`, and use it as a correlation prefix. Derive distinct values for `COMMAND_ID` and `AGENT_OUTPUT_MARKER`; never reuse command identity as proof of agent output. Use the correlation prefix for filenames and evidence directories.

For every step preserve:

- command frame bytes and SHA-256;
- task, effect, conversation, observation, and outbox rows;
- request, started, and result receipt bytes and hashes;
- Git branch, HEAD, tree, status, and diff;
- process PID, boot ID, and start ticks when applicable;
- transport message ID, assistant provider message ID, author role, ack token hash, send/click count, and state;
- exact command argv with secrets redacted;
- exit code and stdout/stderr artifact digests;
- UTC timestamps and the intentional fault injected.

Never preserve cookies, bearer tokens, passwords, SSH keys, or unrelated browser conversation content.

## 3. Stage A — Offline factory and Doctor

1. Run every deterministic factory gate.
2. Initialize an isolated state directory.
3. Register the disposable project and checkpoint branch.
4. Run Doctor against the disposable project.
5. Confirm `main`/`master` are not checked out and are unchanged.

Pass criteria: deterministic gates PASS, state directory writable, SQLite GREEN, project containment GREEN, Git branch correct. Agent/browser seams may remain YELLOW.

## 4. Stage B — Spool transport, read-only end to end

1. Start with `web.transport="spool"`.
2. Atomically place one valid `doctor` or `git_status` command frame in the spool inbox.
3. Run one daemon cycle or `tick` repeatedly until a terminal result and outbox message appear.
4. Verify exactly one task and one effect exist for the semantic/idempotency identity.
5. Verify the result file, task terminal state, and durable outbox payload agree.
6. Verify the same message ID appears in the spool outbox.
7. Place the exact ack token in the ack spool and run another cycle.
8. Verify the outbox moves from SENT to ACKED.
9. Resubmit the original command under a new command ID but the same semantic identity. Verify no second effect is created.

Pass criteria: one effect, one terminal result, one durable message, exact-token acknowledgement, duplicate suppression.

## 5. Stage C — Contained argv execution

1. Use an allowlisted Python executable and a command that writes one unique marker under the disposable worktree.
2. Set `cwd` to a contained directory and provide no secrets in the environment.
3. Verify output artifacts by digest and marker bytes.
4. Attempt a parent-directory cwd, a symlink escape, a shell executable, generic Git, and a non-allowlisted executable. Each must fail before process launch.
5. Inspect the child environment evidence. Secret-bearing variables must be absent.

Pass criteria: contained command succeeds; every escape attempt is rejected; no secret value enters evidence or child state.

## 6. Stage D — Fake agent adapter

Before a real agent, configure a deterministic fake adapter that reads `{prompt_file}`, writes `{output_file}`, and touches only a unique marker in the disposable worktree.

Verify:

- argv is direct, not shell-mediated;
- placeholders resolve to contained paths;
- prompt bytes and output bytes are preserved by digest;
- timeout and nonzero exit produce FAILED results;
- missing output is not inferred as success;
- repeated delivery or daemon restart does not run the adapter twice.

Pass criteria: fake behavior and all failure cases match the deterministic test suite.

## 7. Stage E — Real Codex or AGY adapter

Run only after Stage D passes.

1. Record the adapter probe and version.
2. Use a prompt limited to creating a unique marker file and reporting its path.
3. Disable or omit repository credentials and network secrets.
4. Verify working-directory containment, branch, Git diff, output behavior, and process exit.
5. Repeat once with an intentional timeout or controlled nonzero exit.
6. Rotate/restart the native agent session and verify bridge continuity remains in SQLite rather than the native session.

Pass criteria: exact argv/version behavior documented, output conclusive, no writes outside worktree, no protected-branch operation, failure behavior deterministic. Otherwise keep adapter YELLOW or mark RED per `COMPATIBILITY_AUTHORITY.md`.

## 8. Stage F — Crash and recovery matrix

Run these canaries one at a time from a fresh state snapshot.

### F1. Crash after durable PREPARED, before launch claim

- Stop the daemon after task/effect/request are durable but before `spawn_prepared`.
- Restart and reconcile.

Expected: `SAFE_NOT_STARTED`; task remains PREPARED and may be launched once. No terminal result/outbox exists before launch.

### F2. Crash after LAUNCHING authorization, before trustworthy started receipt

- Allow the transaction to set effect LAUNCHING and task RUNNING.
- Terminate the daemon or block process creation before a valid `started.json` is observable.
- Restart and reconcile once inside `launch_receipt_grace_seconds`, then again after its bounded expiry.

Expected inside grace: `AWAITING_START_RECEIPT`; task/effect remain RUNNING/LAUNCHING and no worker is launched. If a valid matching receipt appears, reconciliation continues as RUNNING. Expected after grace: `AMBIGUOUS_LAUNCH_GAP`; task/effect become AMBIGUOUS; no automatic replay. Resolve only with external evidence or a matching terminal result.

### F3. Worker alive with matching receipt

- Launch a controlled sleeping worker.
- Restart the daemon while PID, boot ID, and start ticks still match.

Expected: `STILL_RUNNING`; no second worker.

### F4. Worker dead without terminal result

- Launch, obtain a matching started receipt, then terminate the worker before result write.
- Reconcile.

Expected: `AMBIGUOUS_NO_RESULT`; no automatic replay.

### F5. Terminal result written before DB ingestion

- Allow atomic `result.json` creation, then stop before coordinator ingestion.
- Restart and reconcile twice.

Expected: first reconciliation INGESTED and creates exactly one outbox row; second is idempotent and creates no duplicate.

### F6. Corrupt or forged terminal result

- Alter effect key, task ID, JSON structure, or terminal payload after preserving the original hash.

Expected: result rejected; task is not falsely completed; corruption is recorded and escalated.

### F7. Commit result/outbox, fail before transport delivery

- Stop immediately after transactional completion.
- Restart with spool transport.

Expected: same durable message ID delivered; local effect is not rerun.

### F8. Deliver message, fail before acknowledgement

- Allow delivery and SENT state, then stop before exact ack token appears.
- Restart and redeliver or await acknowledgement according to transport policy.

Expected: before any retry click, the transport finds the exact latest user-authored durable result and returns success without clicking. State remains SENT until the exact token arrives in an assistant control; provider visibility alone never becomes ACKED.

### F9. Browser page or session replacement

- With the logical conversation active, close/reload/replace the physical page.
- Record a new transport session through `rotate-transport`.

Expected: conversation ID unchanged, generation increments, old session REPLACED, no new task/effect.

### F10. Database or artifact corruption

- Work only on copies. Corrupt an artifact and separately run SQLite integrity checks against a damaged copy.

Expected: artifact digest failure or database integrity failure blocks release. Never auto-delete the only evidence.

Pass criteria for Stage F: every expected state/decision appears exactly, no duplicate mutation occurs, and all evidence hashes are recorded.

## 9. Stage G — CDP-only, idempotent Playwright outbound canary

1. Use the operator-launched authenticated system Chrome at `http://127.0.0.1:9222` and one dedicated conversation. Never call `launchPersistentContext`, launch/close Chrome, navigate by poll, or read cookies/storage.
2. Keep `dry_run=true`; call probe and delivery. Confirm no send and no ACK.
3. Empirically record exact page, conversation, latest-user-message, user-identity, content, composer, and send-control match counts. Confirm every durable result carries the configured logical conversation before a click is possible.
4. With explicit approval, set `dry_run=false` and send one harmless durable result frame.
5. Require the latest user-authored body to normalize byte-for-byte to the durable frame before `mark_sent`.
6. Simulate a crash after the click/visibility confirmation but before `mark_sent`, then retry the same durable message ID. Require zero second clicks.
7. Reload the page and retry again. Exact visible content must suppress the click; the same message ID with conflicting content must fail closed.

Pass criteria: one user-authored send click, exact visible body, restart/reload retries produce zero duplicate clicks, conflict fails closed, and state remains SENT rather than ACKED.

## 10. Stage H — Assistant supervisor control canary

The browser transport performs explicit pull operations against one exact existing conversation page. It must resolve exactly one conversation container, at most one newest assistant-authored turn, one assistant identity node, and one assistant content node. If the target DOM collapses long assistant messages, configure one exact `inbound_disclosure_selector`; zero matches means no expansion, one is clicked before extraction, and multiple matches fail closed. Only the separately selected content node supplies frame text, so disclosure UI labels are excluded. It must not install a MutationObserver, scrape generic page content, navigate by poll, or treat the browser as durable truth.

Every ChatGPT selector is empirical and drifts without notice. Re-qualify each one against the dedicated conversation before live use and after any provider UI change; the shipped values in `config.example.toml` are examples, not authority. As of 2026-08-27 on Chrome 146 the assistant content node is `[data-message-author-role="assistant"] div.markdown`; the earlier `[data-message-content-root="true"]` example matched zero nodes. A stale selector is a configuration fault and must be re-qualified, never accommodated by loosening frame parsing.

Only this exact strict frame has supervisor authority:

```text
<<<WEB_BRIDGE_CONTROL_V1>>>
{"protocol_version":1,"conversation_id":"<logical-id>","ack_token":null,"command":{...}}
<<<END_WEB_BRIDGE_CONTROL_V1>>>
```

The object forbids additional/duplicate fields and requires at least one non-null `ack_token` or `command`. An embedded command remains subject to the complete `WEB_BRIDGE_COMMAND_V1` validator, must share the control conversation, and must declare `source.provider="chatgpt"`. The source message identity is rebound from the observed assistant DOM turn; browser-supplied `source.message_id` is retry identity only.

Required adversarial inputs include assistant prose without a control frame, a legacy command frame without a control wrapper, control framing surrounded by prose, multiple/nested controls, duplicate keys, wrong conversation/provider, a user-authored control, repeated assistant provider identity, the same semantic command under a new assistant message, missing provider identity, page replacement, and zero/multiple selector matches.

Expected: prose and legacy command-only text are inert; malformed or wrongly scoped controls are rejected before execution; user-authored content has no supervisor authority; repeated observations create no second effect.

## 11. Stage I — True autonomous Supervisor loop

Use distinct `COMMAND_ID` and `AGENT_OUTPUT_MARKER` values. Local canary code must not synthesize or inject a command/control frame and must never call `Store.acknowledge()`.

1. The operator sends one natural-language bootstrap instruction describing the strict control protocol, exact logical/project IDs, safe preconditions, and two-step objective.
2. ChatGPT assistant emits control 1 with `ack_token=null` and one `run_agent` command for `codex-business-2`; its prompt asks the agent to return exactly `AGENT_OUTPUT_MARKER`.
3. The real configured daemon polls that assistant turn, launches one effect, and sends one durable user-authored result.
4. Verify `result.web_stdout` contains the exact marker, independently of `command_id`; verify inline/full digests and truncation flag.
5. ChatGPT assistant emits control 2 atomically ACKing result 1 and carrying one read-only `git_status` command. The daemon must process ACK before command, transition result 1 SENT→ACKED, and create exactly one second effect.
6. The daemon sends result 2. ChatGPT assistant emits control 3 with the exact result-2 token and `command=null`; the daemon ACKs result 2.
7. Reload the page and run additional daemon cycles. Exact visible results suppress browser clicks and replayed controls create no effects.

Pass criteria: 3 unique assistant controls, 2 tasks/effects/outbox rows, 2 ACKED rows, first inbound role assistant, both outbound roles user, zero duplicate effects/clicks, zero unresolved ambiguity, operator-owned Chrome throughout, and recorded source inspection proving no local frame injection/direct acknowledgement shortcut.

If ChatGPT adds non-whitespace prose around any control, fail closed and preserve evidence. Do not normalize or loosen parsing.

## 12. Rollback and preservation

On RED or unresolved AMBIGUOUS:

1. stop daemon and real adapters;
2. do not delete state, receipts, artifacts, spool files, or Git diff;
3. capture a SQLite backup and content hashes;
4. revoke or remove temporary credentials from the environment;
5. reset only the disposable worktree after evidence capture;
6. return to spool transport and dry-run browser mode;
7. escalate with the exact state transition, evidence hashes, versions, and minimal reproduction.

Never resolve ambiguity by manually changing rows without an evidence-backed terminal result and an audit record.

## 13. Final canary acceptance

The local canary is PASS only when:

- factory verifier and red-team PASS;
- spool end-to-end PASS;
- contained argv and fake adapter PASS;
- all required crash/recovery cases PASS;
- protected branches remain unchanged;
- zero unresolved AMBIGUOUS effects remain for the release candidate;
- every enabled real adapter is GREEN with evidence;
- browser delivery, assistant control, automatic Web ACK, and ACK+next-command behavior are GREEN if Playwright is enabled;
- the true autonomous loop has 3 assistant controls, 2 effects, 2 exact user results, and 2 ACKED rows;
- evidence bundle is redacted, hashed, and independently readable.
