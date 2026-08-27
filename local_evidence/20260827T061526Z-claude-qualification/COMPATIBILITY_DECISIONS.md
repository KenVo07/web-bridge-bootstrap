# Compatibility decisions — local qualification of V3.1.1

Source authority: HEAD `5f7a4c7b8a476ec822729a6920df3ff021ef7270`, tree `e91fe81cc837d8774109e90e12d2c5a5fa28e76b`.
Authority: `docs/COMPATIBILITY_AUTHORITY.md`. Scope rule applied throughout: an `EXECUTABLE_PROBE`
GREEN result is never `REAL_ADAPTER_COMPATIBILITY` GREEN.

## DECISION-001 — argv templates corrected for installed versions (machine-local only)

The shipped `config.example.toml` assumes flags that do not exist in the installed builds.

| Adapter | Example config assumed | Actually installed (verified) |
|---|---|---|
| codex | `codex exec --cwd {worktree} --output-last-message {output_file} -` | `--cwd` does not exist; the flag is `-C/--cd`. `-o/--output-last-message` is correct. |
| agy | `agy run --workspace {worktree} --prompt-file {prompt_file} --output {output_file}` | No `run` subcommand, no `--prompt-file`, no `--output`. Surface is `agy --print <PROMPT> --add-dir <DIR> --output-format text`; final output goes to stdout. |

Neither CLI accepts a prompt *file path*. The bridge's adapter contract is file-based and
`EffectExecutor._capture_process` does not pipe stdin, so the prompt is delivered by embedding
`{prompt_file}` inside a literal instruction token ("Read the file at {prompt_file} and follow its
instructions exactly."). Token-internal substitution is supported by the existing renderer, so this
is a machine-local argv change only — no shell, no source change, no new placeholder.

AGY writes to stdout rather than an output file. The bridge already handles this: it uses the
output file when present and otherwise falls back to captured stdout. No adapter change needed.

Status: permitted machine-local change under `COMPATIBILITY_AUTHORITY.md` §4.

## DECISION-002 — codex-plus: YELLOW (capacity exhausted)

Probe `codex-plus --version` -> `codex-cli 0.146.0`, exit 0. `login status` -> "Logged in using ChatGPT".
Marker canary: exit 1 after 14.7s. Provider error: *"Your workspace is out of credits."*

Adapter behavior was otherwise correct and conclusive: direct argv, `shell=False`, no writes outside
the worktree, git HEAD/branch/diff unchanged, no protected-branch operation, and the bridge recorded
a conclusive FAILED result with no automatic replay.

Status: **YELLOW — capacity exhausted**, matching `docs/FAILURE_RECOVERY_MATRIX.md` row
"Endpoint health not GREEN or capacity exhausted -> Capacity/YELLOW". Not RED: no invariant was
threatened and the failure was bounded and conclusive. Revalidation trigger: workspace credits refilled.

## DECISION-003 — codex-business: YELLOW (capacity exhausted)

Identical to DECISION-002. Probe exit 0, authenticated, marker canary exit 1 after 14.8s with
"Your workspace is out of credits." Containment and failure semantics correct.

Status: **YELLOW — capacity exhausted.** Revalidation trigger: workspace credits refilled.

## DECISION-004 — codex-business-2: GREEN

Probe `codex-business-2 --version` -> `codex-cli 0.146.0`, exit 0. Wrapper performs a preflight
account attestation and fails closed if the account cannot be proven. `login status` -> "Logged in using ChatGPT".

Exact argv (`shell=False`, kernel shebang resolution only — the bridge never invokes a shell):

```
/home/khoa/.local/bin/codex-business-2 exec --cd {worktree}
  --output-last-message {output_file} --sandbox workspace-write --skip-git-repo-check <instruction>
```

Marker canary evidence:

- effect status SUCCEEDED, exit code 0, 31.3s
- marker file created, contents byte-exact
- output file written; stdout content-addressed, sha256 `c2c9331638ebf62b205b7105819d4ba4e580a262cd2a4b10d847dfec6378b077`
- cwd containment held; nothing written outside the disposable worktree; home directory unchanged
- git HEAD unchanged, diff empty, branch stayed `canary/qualification`, no protected-branch operation
- bounded timeout -> conclusive FAILED (`TIMEOUT`), never inferred success
- invalid flag -> conclusive FAILED (`PROCESS_EXIT`, exit 2)
- each invocation opens a fresh native session (distinct session ids observed); bridge continuity
  remained in SQLite, not in the native session

Full product loop re-run on this adapter succeeded end to end.

Status: **GREEN**, per `COMPATIBILITY_AUTHORITY.md` §6 ("promote to GREEN only after conclusive
output and containment evidence"). Revalidation trigger: codex-cli version change away from 0.146.0.

## DECISION-005 — agy: YELLOW (exit code is not conclusive evidence of effect)

Probe `agy --version` -> `1.1.21` (`1.1.22` after a later self-update), exit 0.

The first marker canary **succeeded**: marker created, bytes exact, containment held, git clean,
stdout captured correctly via the documented stdout fallback.

The product-loop run of the same prompt **exited 0 while doing nothing**. Captured stderr:

> `jetski: no output produced — a tool required the "command" permission that headless mode cannot
> prompt for, so it was auto-denied. Add an allow-rule under permissions.allow in settings.json
> (e.g. command(<target>)). Alternatively, re-run with --dangerously-skip-permissions.`

So AGY, in non-interactive `--print` mode, may auto-deny the tool it needs, perform no work, and
**still exit 0**. Exit code 0 from this adapter is therefore not conclusive evidence that the
requested effect occurred, and the outcome is not reproducible run to run.

The bridge behaved correctly throughout — it recorded exactly what the process reported and never
fabricated evidence — but the adapter cannot be promoted while its success signal is unreliable.

Two remediations exist and **neither was applied**:

1. Add an allow-rule to AGY's own `settings.json`. This mutates the operator's global agent
   configuration outside the disposable worktree; it is the operator's decision, not this
   qualification's.
2. `--dangerously-skip-permissions`, which auto-approves every tool including command execution.
   Bounded by the bridge's cwd containment, but it grants the agent broad tool authority and is a
   safety decision requiring explicit operator approval.

Status: **YELLOW — partially observed, not reproducible.** Escalated; see `ESCALATION.txt`.
Revalidation trigger: a bounded permission allow-rule approved by the operator, then a repeated
marker canary that succeeds consistently.

## DECISION-006 — Playwright outbound: YELLOW (blocked at operator login)

Python Playwright 1.62.0 installed into a dedicated venv (the host had only the Node package).
Browsers already cached. A dedicated persistent Chrome profile was created at
`~/.local/share/web-bridge/chatgpt-canary-profile`; no profile data is included in this bundle.

Dry-run proof (required before any live send) **passed**:

- `dry_run=true` delivery refused with `StateError`, no message sent
- `poll_ack_tokens()` returned `[]` — never fabricates an acknowledgement
- `poll_commands()` refused: inbound browser polling is not claimed by the core
- an incomplete selector profile was rejected by contract

Live state: headless navigation hit a Cloudflare interstitial ("Just a moment..."), which per
`COMPATIBILITY_AUTHORITY.md` §7 is an anti-automation challenge and must not be worked around.
Headed navigation loaded ChatGPT normally and showed **"Log in / Sign up"** — the dedicated profile
is not authenticated. Composer and send selectors matched **0** elements, as expected when logged out.

Status: **YELLOW — blocked at the operator login boundary.** No send was attempted, so no outbound
delivery, visible-marker, or exact-ack evidence exists. This is the documented human action boundary,
not a failure.

## DECISION-007 — Playwright inbound: NOT_TESTED (intentionally unimplemented)

`PlaywrightChatGPTTransport.poll_commands()` deliberately raises rather than scraping the DOM. The
factory does not claim inbound as GREEN, and Stage H requires a bounded adapter with scoped
container, exact frame extraction, stable message identity, reload determinism, and fake-backed
regression tests. No such implementation exists in this source, and building one is explicitly
outside local authority.

Status: **NOT_TESTED.** No inbound adapter was written. Escalated; see `ESCALATION.txt`.

## OBSERVATION-008 — launch-gap race under aggressive polling (no invariant violated)

Reconciling inside the window between `Popen` returning and the worker writing `started.json`
(tens of milliseconds) classifies a perfectly healthy launch as `AMBIGUOUS_LAUNCH_GAP`. Once
AMBIGUOUS, `Store.pending_effects()` (states `PREPARED`/`LAUNCHING`/`RUNNING`) excludes the effect
from automatic reconciliation, so a valid matching `result.json` on disk is never auto-ingested and
the operator must run `resolve-ambiguous`.

This is the locked design, not a defect: it fails safe (never replays) and matches
`FAILURE_RECOVERY_MATRIX.md` row "Operator requests manual AMBIGUOUS resolution". It was verified
on-host: a forged result (mismatched `task_id`) was **rejected**, and the matching result resolved
AMBIGUOUS -> SUCCEEDED creating exactly one outbox message.

Operational note for the local owner, not a source change: `daemon --poll-seconds` must sit above
worker start-up, or first-cycle launches will routinely require manual resolution. Left to the
operator because tuning is machine-local and changing launch-claim semantics is outside authority.

## OBSERVATION-009 — `tick` does not ingest commands

The `tick` CLI subcommand calls `Coordinator.tick()`, which reconciles, launches, and delivers but
never polls the inbox; only `BridgeDaemon.one_cycle()` polls. `LIVE_CANARY_RUNBOOK.md` §4 says
"Run one daemon cycle or `tick` repeatedly", which reads as if `tick` alone advances a command to
terminal. It does not. All qualification used the daemon cycle. Documentation nit only; no
invariant is affected and no source change was made.
