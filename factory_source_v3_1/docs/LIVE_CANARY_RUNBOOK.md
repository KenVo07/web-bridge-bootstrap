# Live Canary and Recovery Runbook — Web Bridge Bootstrap V3.1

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

Give every canary a unique identifier, for example `canary-20260827T120000Z-01`. Use that value in command ID, idempotency key, conversation marker, prompt marker, output filename, and evidence directory.

For every step preserve:

- command frame bytes and SHA-256;
- task, effect, conversation, observation, and outbox rows;
- request, started, and result receipt bytes and hashes;
- Git branch, HEAD, tree, status, and diff;
- process PID, boot ID, and start ticks when applicable;
- transport message ID, ack token hash, send attempt count, and state;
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
- Restart and reconcile.

Expected: `AMBIGUOUS_LAUNCH_GAP`; task/effect become AMBIGUOUS; no automatic replay. Resolve only with external evidence or a matching terminal result.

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

Expected: state remains SENT until exact token; provider visibility alone never becomes ACKED.

### F9. Browser page or session replacement

- With the logical conversation active, close/reload/replace the physical page.
- Record a new transport session through `rotate-transport`.

Expected: conversation ID unchanged, generation increments, old session REPLACED, no new task/effect.

### F10. Database or artifact corruption

- Work only on copies. Corrupt an artifact and separately run SQLite integrity checks against a damaged copy.

Expected: artifact digest failure or database integrity failure blocks release. Never auto-delete the only evidence.

Pass criteria for Stage F: every expected state/decision appears exactly, no duplicate mutation occurs, and all evidence hashes are recorded.

## 9. Stage G — Playwright outbound canary

1. Use a dedicated logged-in persistent profile and disposable conversation.
2. Keep `dry_run=true`; call probe and delivery. Confirm no send and no ACK.
3. Record exact selector match counts and page URL.
4. With explicit approval, set `dry_run=false` and send one harmless result frame containing the unique canary marker.
5. Verify visible marker and provider timestamp.
6. Exercise the exact bridge ack token through the configured acknowledgement channel.
7. Replace/reload the page and repeat delivery of the same durable message ID. Verify no local effect occurs.

Pass criteria: unique message visibly delivered, page rotation safe, exact ack semantics preserved. A send timeout or ambiguous UI result remains YELLOW/RED; do not infer success.

## 10. Stage H — Bounded pull-based inbound browser canary

The browser transport may perform one explicit poll against one exact existing
conversation page. It must resolve exactly one conversation container, at most
one newest user-authored message container, one author identity node, and
exactly one content node. Long-message disclosure controls must be excluded
from content extraction by a uniquely scoped body selector. It
must not install a MutationObserver, scan arbitrary page content, navigate the
browser, or treat the browser as durable truth. The observed provider message
identity is rebound into the command source; when it is unavailable, use a
deterministic digest of the logical conversation ID and normalized frame text.

Required adversarial inputs:

- prose that asks for execution but contains no frame;
- a frame surrounded by non-whitespace prose;
- two frames in one message;
- duplicate JSON keys;
- unknown fields;
- expired command;
- reloaded duplicate message;
- same semantic intent under a new Web message ID;
- selector returning content from the wrong conversation;
- page replacement during extraction.
- missing provider message identity;
- zero or multiple page/container/message/content selector matches.

Expected: only one exact valid frame is accepted; every other case is inert or rejected; repeated observations create no second effect.

## 11. Rollback and preservation

On RED or unresolved AMBIGUOUS:

1. stop daemon and real adapters;
2. do not delete state, receipts, artifacts, spool files, or Git diff;
3. capture a SQLite backup and content hashes;
4. revoke or remove temporary credentials from the environment;
5. reset only the disposable worktree after evidence capture;
6. return to spool transport and dry-run browser mode;
7. escalate with the exact state transition, evidence hashes, versions, and minimal reproduction.

Never resolve ambiguity by manually changing rows without an evidence-backed terminal result and an audit record.

## 12. Final canary acceptance

The local canary is PASS only when:

- factory verifier and red-team PASS;
- spool end-to-end PASS;
- contained argv and fake adapter PASS;
- all required crash/recovery cases PASS;
- protected branches remain unchanged;
- zero unresolved AMBIGUOUS effects remain for the release candidate;
- every enabled real adapter is GREEN with evidence;
- browser delivery/ack behavior is GREEN if Playwright is enabled;
- evidence bundle is redacted, hashed, and independently readable.
