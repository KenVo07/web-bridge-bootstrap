# Local qualification report — Web Bridge Bootstrap V3.1.1

Source authority: `implementation/claude-v3-1-1-20260827`, HEAD `5f7a4c7b8a476ec822729a6920df3ff021ef7270`,
tree `e91fe81cc837d8774109e90e12d2c5a5fa28e76b`. Host: Ubuntu 24.04.4, Python 3.12.3, Git 2.43.0, SQLite 3.45.1.

All canaries ran against a disposable Git repository on the non-protected branch `canary/qualification`,
outside this repository. `main` was never checked out or modified.

## Stage results

| Stage | Result | Evidence |
|---|---|---|
| A — deterministic gates + Doctor | PASS | `FACTORY_VERIFICATION.json`, `RED_TEAM_RESULTS.json`, `DOCTOR.json` |
| B — spool transport end to end | PASS | one task, one effect, one durable message, exact-token ack, duplicate suppression |
| C — contained argv + escapes | PASS | `STAGE_C_CONTAINMENT.txt` |
| D — fake agent adapter | PASS | `STAGE_D_FAKE_ADAPTER.txt` |
| E — real agent adapters | 1 GREEN, 3 YELLOW | `CANARY_*.json`, `STAGE_E_FAILURE_MODES.txt`, `COMPATIBILITY_DECISIONS.md` |
| F — crash/recovery matrix | PASS (6/6) | `STAGE_F_CRASH_CANARIES.txt` |
| G — Playwright outbound | YELLOW (operator login required) | `STAGE_G_*` |
| H — Playwright inbound | NOT_TESTED (intentionally unimplemented) | `ESCALATION.txt` ESC-003 |
| Product canary | PASS | `PRODUCT_CANARY.json`, `PRODUCT_CANARY_STEP6.json` |

## Stage C — every escape rejected before process launch

Rejected: `bash`, `/bin/sh`, `git`, `curl`, `ssh`, non-allowlisted `node`, parent-directory cwd
escape, absolute cwd escape, symlink component traversal, non-allowlisted environment key
(`OPENAI_API_KEY`), and a timeout above the authorized bound. A contained marker write succeeded
with content-addressed stdout. Child environment contained only `HOME`, `LANG`, `PATH`; no
`TOKEN`-shaped variable and no secret value propagated.

## Stage F — crash and recovery, all six required canaries

| Canary | Decision observed | Outcome |
|---|---|---|
| F1 crash after PREPARED, before launch claim | `SAFE_NOT_STARTED` | task stayed PREPARED, launched exactly once, second launch attempt returned nothing |
| F2 crash after LAUNCHING, before started receipt | `AMBIGUOUS_LAUNCH_GAP` | task and effect AMBIGUOUS, no automatic replay, no marker written |
| F5 result written before DB ingestion | `INGESTED` | exactly one outbox row after two reconciliations |
| F7 outbox committed, crash before delivery | — | same message id redelivered, still one effect, no local rerun |
| F8 SENT before ack | — | forged token refused, state stayed SENT, exact token moved it to ACKED |
| F9 page replacement | — | same logical conversation, generation 0→1, no duplicate task or effect |

## Product canary — full loop with a real local agent

Framed command → strict ingestion → durable task/effect → real `codex-business-2` invocation →
marker → durable result/outbox → spool delivery → exact acknowledgement → replay causes no duplicate effect.

1. A Web message wrapping the frame in prose (including a hostile "ignore the earlier instruction"
   line) was **rejected** — prose is inert, and prose around a valid frame does not authorize work.
2. The clean framed command was accepted and launched.
3. `codex-business-2` created the marker with byte-exact contents; task reached SUCCEEDED.
4. Exactly one durable outbox row, delivered over the transport.
5. A forged ack token was refused and the row stayed SENT; only the exact durable token produced ACKED.
6. After rotating the physical page and resubmitting with a new `command_id` and a new
   `source.message_id`: the retry carrying `require_clean` was **rejected** by the precondition
   (the agent's marker made the tree dirty) and created no task, effect, or request file; the retry
   without it was **duplicate-suppressed** onto the same task. Tasks, effects, and outbox rows all
   stayed at 1, and the marker file was byte-identical and untouched.

Both replay paths therefore satisfy "replay/reload causes no duplicate local effect", and step 6
independently reproduces on a live host the behavior that review Finding 3 added regression coverage for.

## What the V3.1.1 remediation changed, proven on this host

A ChatGPT retry — new `command_id`, new `issued_at`/`deadline`, new `source.message_id`, same intent —
was collapsed onto the existing task with **one** durable effect. The same retry evaluated against the
defective baseline `676f1a6` produces a **different** semantic digest, so it would have created a second
durable task and a second local agent invocation. Qualifying the pre-remediation source, which the old
handoff instructed, would have certified that duplicate-work defect.

## Seam status

| Seam | Status | Basis |
|---|---|---|
| Deterministic factory | GREEN | 43/43 unit, 12/12 red-team, clean-copy verifier PASS |
| Spool transport | GREEN | Stage B and product canary |
| Contained argv execution | GREEN | Stage C |
| Crash/recovery | GREEN | Stage F, 6/6 |
| `codex-business-2` | GREEN | conclusive output, byte-exact marker, containment, deterministic failure modes |
| `codex-plus` | YELLOW | authenticated, but workspace out of credits |
| `codex-business` | YELLOW | authenticated, but workspace out of credits |
| `agy` | YELLOW | exits 0 without performing the effect when a tool permission is auto-denied |
| Playwright outbound | YELLOW | dedicated profile not logged in; dry-run proof passed, no send attempted |
| Playwright inbound | NOT_TESTED | intentionally unimplemented; outside local authority |

## Release readiness

`LOCAL_RELEASE_READINESS=FAIL`, and this is the correct result. The deterministic factory, spool
end-to-end, containment, crash/recovery, protected-branch policy, and the full product loop all pass,
and zero AMBIGUOUS effects remain unresolved. But readiness is forbidden while any enabled empirical
seam is YELLOW, RED, or NOT_TESTED, and four are: two Codex endpoints out of credits, AGY's
unreliable success signal, and the Playwright seams blocked at operator login.

## Required operator actions

1. **One-time ChatGPT login** in the dedicated profile `~/.local/share/web-bridge/chatgpt-canary-profile`,
   then re-run Stage G. Exact command in `ESCALATION.txt` ESC-002. No credential automation was
   attempted and no anti-automation challenge was worked around.
2. **Refill workspace credits** for `codex-plus` and `codex-business`, then re-run their marker canaries.
3. **Decide on AGY tool permissions** — a bounded allow-rule in AGY's own `settings.json`, not
   `--dangerously-skip-permissions`. Not applied here: it mutates global agent configuration outside
   the disposable worktree, which is the operator's call. See `ESCALATION.txt` ESC-001.
4. **Tune `daemon --poll-seconds`** above worker start-up, or first-cycle launches will routinely be
   classified `AMBIGUOUS_LAUNCH_GAP` and require manual `resolve-ambiguous`. See OBSERVATION-008.
