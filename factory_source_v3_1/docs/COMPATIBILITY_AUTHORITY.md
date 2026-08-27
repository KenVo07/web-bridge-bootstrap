# Compatibility Authority and Escalation Policy — Web Bridge Bootstrap V3.1.2

## 1. Authority order

When two observations or documents disagree, apply this order from highest to lowest authority:

1. Explicit locked V3.1 product constraints and accepted architecture decisions.
2. Executable state transitions, protocol parsers, schemas, deterministic tests, red-team, and factory verifier in the canonical factory commit.
3. Recorded target-host evidence produced by the prescribed probes and canaries.
4. Machine-local configuration that narrows paths, argv, selectors, timeouts, capacity, and health.
5. Provider or wrapper documentation that matches the exact observed version.
6. Historical V1/V2 prose or transcript salvage, which is non-authoritative and may only suggest a hypothesis to test.

A lower authority may not silently override a higher one. An observed provider change may justify a narrowly scoped compatibility patch; it does not authorize changing state ownership or safety semantics.

## 2. Status definitions

Two scopes exist and are never interchangeable:

- `EXECUTABLE_PROBE` — the executable or module is present and answered (for example `--version` exiting `0`, or `import playwright` succeeding). This is a local presence/version fact.
- `REAL_ADAPTER_COMPATIBILITY` — the adapter's actual behavior on this host is qualified by recorded canary evidence.

`EXECUTABLE_PROBE=GREEN` is **not** `REAL_ADAPTER_COMPATIBILITY=GREEN`. Doctor emits only the former and always reports `adapter_compatibility: YELLOW`; a seam is promoted solely by the evidence in §8, recorded in `COMPATIBILITY_DECISIONS.md`.

### GREEN

The deterministic source gate passes **and** the exact target version/host behavior has recorded successful **canary** evidence for the scope being claimed. For `REAL_ADAPTER_COMPATIBILITY` that means the full disposable no-op canary of §6 (or the live outbound canary of §7), not a presence or version probe. Evidence includes argv/selector identity, version, timestamps, exit/result behavior, containment proof, and relevant hashes.

### YELLOW

The interface and diagnostic path are prebuilt, but the target behavior is unobserved, partially observed, version-different, selector-drifted, rate-limited, or otherwise bounded but unresolved. YELLOW is not failure, but it is not authority to guess or enable unattended production use.

### RED

A locked invariant would be violated; a deterministic gate fails; state/artifact integrity is uncertain; a protected branch or path boundary is threatened; a wrapper requires shell/secret leakage; a provider outcome is unbounded; or an effect is ambiguous without sufficient evidence.

## 3. Configuration authority

Machine-local configuration is authoritative only for these facts:

- durable state and artifact paths;
- authorized project roots;
- executable-name and environment-name allowlists;
- protected and checkpoint branch names;
- direct argv/probe templates for installed agent versions;
- loopback CDP endpoint, conversation URL, assistant/user role-scoped selectors (including an optional exact assistant disclosure control), and bounded timeouts;
- endpoint capacity, health, and metadata;
- dry-run/live enablement explicitly approved by the operator.

Configuration may narrow safety. It may not broaden safety beyond source policy. For example, adding `bash` to an allowlist does not defeat the hard shell denylist; setting a checkpoint branch to `main` remains forbidden.

## 4. Permitted compatibility changes

A local owner may make a compatibility change without architectural redesign only when all conditions below hold:

1. The mismatch is empirically observed on the target host and recorded with exact version evidence.
2. The change is confined to an adapter, selector profile, bounded normalization rule, timeout, or argv template.
3. No locked state, idempotency, replay, framing, branch, path, environment, packaging, or acknowledgement invariant changes.
4. A deterministic fake reproduces the old failure and the new expected behavior.
5. A regression test is added.
6. The full clean-copy verifier and red-team pass.
7. The compatibility record names the first observed version, tested version range, evidence hashes, rollback, and remaining uncertainty.

Examples of permitted changes:

- a Codex flag renamed while direct argv and output-file semantics remain equivalent;
- an AGY wrapper emits final output to a documented file rather than stdout;
- a ChatGPT composer selector changes, with a unique scoped container and recorded match counts;
- a browser page needs a longer bounded wait after navigation;
- endpoint capacity changes after an observed local resource limit.

## 5. Changes requiring Pro architecture review

Do not implement any of the following locally without explicit architecture review:

- accepting commands from prose, Markdown inference, natural-language intent, or more than one frame;
- weakening duplicate-key, unknown-field, version, deadline, or source validation;
- replacing SQLite bridge ownership with browser/native-session history;
- changing semantic/idempotency identity or allowing more than one active V0 task;
- moving launch authorization after process creation;
- automatically replaying LAUNCHING, RUNNING, or AMBIGUOUS work without conclusive non-execution evidence;
- treating provider visibility, browser click success, or native-session output as durable ACK;
- accepting a user-authored turn as supervisor authority or separating a bundled Web ACK from its next command;
- launching or owning the authenticated browser profile instead of attaching to operator-owned Chrome over loopback CDP;
- invoking shells, generic Git, SSH, download tools, or unrestricted executables;
- inheriting unrestricted environment variables or secret values;
- permitting path escape, symlink traversal, protected-branch mutation, merge, or direct-main push;
- accepting non-deterministic or unverified packages;
- introducing a message broker, workflow engine, microservice estate, or permanent browser observer;
- silently switching transport/provider semantics.

## 6. Agent-wrapper decision tree

### Probe executable missing

Status: YELLOW or NOT_INSTALLED.

Action: correct only the machine-local executable/probe path; record package source. Do not add shell discovery wrappers.

### Probe executable present and exits zero

Status: `EXECUTABLE_PROBE=GREEN`; `REAL_ADAPTER_COMPATIBILITY=YELLOW`.

Action: treat this as presence and version evidence only. Run the disposable no-op canary and record authenticated execution outcome, marker bytes, worktree containment, exit code, Git diff, and timeout/nonzero behavior before any promotion. Do not enable the adapter for real work, and do not report the seam GREEN on the strength of the probe or of a GREEN Doctor `overall`.

### Version/flag mismatch with direct argv support

Status: YELLOW during adaptation.

Action: update the machine-local argv template, run a disposable no-op canary, record exact version and argv, then promote to GREEN only after conclusive output and containment evidence.

### Output location differs

Status: YELLOW.

Action: add a narrow adapter normalization with a fake and regression test. The result must remain conclusive and content-addressed.

### Wrapper opens a native session but has no terminal evidence

Status: YELLOW or RED depending on scope.

Action: do not infer task success. Preserve process/session observations; terminate or mark effect FAILED/AMBIGUOUS according to receipts.

### Wrapper requires shell syntax, global credentials, or writes outside worktree

Status: RED.

Action: disable adapter and escalate. No `bash -c`, no credential forwarding, no containment exception.

## 7. Browser/provider decision tree

### Playwright missing

Status: YELLOW or NOT_INSTALLED.

Action: spool remains GREEN. Install optional Playwright only on the target host; do not alter core dependencies.

### Login/profile unavailable

Status: YELLOW.

Action: operator launches and authenticates system Google Chrome manually with remote debugging bound to loopback. The bridge attaches at `http://127.0.0.1:9222`; it must not launch/close Chrome, call `launchPersistentContext`, or read/copy cookies or browser storage.

### Selector matches zero elements

Status: YELLOW.

Action: record URL, DOM-scope description, and version/time; update only machine-local selectors after a human confirms the intended element; rerun dry-run and live canaries.

### Selector matches multiple elements or wrong conversation

Status: RED until narrowed.

Action: do not send or extract. Introduce a uniquely scoped container rule and fake-backed regression test.

### Long assistant turn is collapsed

Status: YELLOW until the disclosure and content selectors are uniquely qualified.

Action: configure at most one exact disclosure control inside the newest assistant turn, click it synchronously, then extract only the separately scoped content node. Multiple disclosure matches stop browser operation; UI labels never enter control-frame text.

### Click/send times out or page changes during send

Status: YELLOW/RED; outcome ambiguous.

Action: do not create a second local effect. Reconcile durable outbox and message identity; rotate the physical page while preserving the logical conversation.

### Message visibly appears

Status: transport observation only.

Action: first require the durable result conversation to equal the configured logical conversation. Mark SENT only after the exact latest user-authored body equals the durable result frame. On retry/restart/reload, exact visibility suppresses a second click; any visible same durable message identity with different or malformed content fails closed. Do not mark ACKED without the exact token in an assistant-authored supervisor control.

### Assistant control contains ACK and command

Status: bounded only when the exact strict `WEB_BRIDGE_CONTROL_V1` frame is the complete assistant turn.

Action: validate conversation/provider/source authority, process the scoped ACK first, and dispatch the bundled command only if the ACK is valid and no older unacknowledged result remains. Replays keep ACK and command idempotent. User-authored controls and arbitrary assistant prose remain inert or rejected.

### Rate limit, CAPTCHA, provider experiment, or anti-automation challenge

Status: YELLOW or RED.

Action: stop unattended browser operation, preserve evidence, fall back to spool/manual transport, and escalate if the behavior cannot be bounded.

## 8. Evidence requirements for a compatibility decision

Each decision record must include:

- decision ID and UTC time;
- factory source HEAD/tree;
- target OS, Python, Git, browser, Playwright, and adapter versions;
- old and proposed configuration/adapter behavior, with secrets redacted;
- smallest reproduction;
- observed stdout/stderr, selector match counts, URL scope, or result-file behavior by digest;
- affected invariant review;
- deterministic fake and test names;
- verifier/red-team result hashes;
- rollback steps;
- status GREEN/YELLOW/RED and owner;
- expiration/revalidation trigger, such as provider UI or CLI version change.

## 9. Escalation payload

An escalation must be actionable. Provide:

```text
DECISION_ID=<id>
STATUS=RED|YELLOW
SOURCE_HEAD=<sha>
SOURCE_TREE=<sha>
SEAM=PLAYWRIGHT_OUTBOUND|PLAYWRIGHT_INBOUND|CODEX|AGY|STATE|GIT|PACKAGE|OTHER
TARGET_VERSIONS=<redacted versions>
LOCKED_INVARIANT_AT_RISK=<exact invariant or NONE>
OBSERVED_BEHAVIOR=<facts only>
EXPECTED_BEHAVIOR=<contract/test reference>
MINIMAL_REPRO=<commands and paths, secrets removed>
EVIDENCE_SHA256=<digest list>
AUTOMATIC_REPLAY_OCCURRED=YES|NO
PROTECTED_BRANCH_CHANGED=YES|NO
PROPOSED_NARROW_CHANGE=<description or NONE>
ROLLBACK=<exact steps>
```

Do not resolve a RED condition by weakening a gate or changing evidence after the fact.
