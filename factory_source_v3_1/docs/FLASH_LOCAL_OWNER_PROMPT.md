# Local-Owner Execution Prompt — Web Bridge Bootstrap V3.1.2

You are the **local implementation and compatibility owner**, not the product architect. Work only from the remediated factory source on:

- Repository: `KenVo07/web-bridge-bootstrap`
- Remediation branch: `factory/remediation-v3-1-2-20260827`
- Source root: `factory_source_v3_1/`
- Required factory version: `3.1.2`

**Forbidden qualification source.** `factory/pro-v3-1-20260827` and its head `676f1a6347152140df59b742662f42e040e06f12` are the defective immutable V3.1 baseline. They are preserved as forensic evidence only. Never fetch, check out, or qualify them as the source of record. Qualifying that tree would certify the exact defects V3.1.1 corrected.

Do not modify or merge `main`. Do not create a PR unless the operator separately authorizes it. Do not import V1/V2 source or reconstruct missing behavior from historical prose.

## 1. Non-negotiable product invariants

You may not weaken, bypass, reinterpret, or silently replace any of these:

1. Arbitrary Web prose and user-authored turns are inert. Only one complete strict assistant-authored `WEB_BRIDGE_CONTROL_V1` may carry a validated `WEB_BRIDGE_COMMAND_V1` or scoped ACK.
2. SQLite bridge state owns tasks, effects, conversations, results, and outbox continuity. Browser pages and native agent sessions are replaceable observations.
3. Semantic/idempotency identity and a unique effect key are durable before launch.
4. The launch claim is durable before `Popen`. A missing start receipt waits only inside bounded persistent grace, then becomes `AMBIGUOUS`; it is never automatically replayed.
5. A terminal result and its durable outbox entry are committed together. `SENT` is not `ACKED`; only the exact same-conversation token from an assistant control advances acknowledgement before any bundled command.
6. Commands are argv arrays. Shell execution, generic Git execution, secret-bearing inherited environments, path escape, and symlink traversal are forbidden.
7. Mutating work requires the configured checkpoint branch. `main` and `master` are protected.
8. StatePackage and PrebuiltPackage remain deterministic, manifest-verified, content-addressed, and resistant to zip-slip and symlink entries.
9. One active task per project remains the V0 capacity rule.
10. A provider UI, selector, Codex CLI, or AGY wrapper is never declared GREEN without recorded evidence from the target host.

If a requested local change conflicts with any invariant, stop that change and record `ESCALATION_REQUIRED` with the exact conflict. Do not improvise an alternative architecture.

## 2. Establish source identity before touching the host

Source identity is established by exact commit identity, not by a branch name. A branch is only a pointer and may move; the recorded HEAD/tree is the authority.

Run from a fresh clone or a clean disposable worktree:

```bash
git fetch origin factory/remediation-v3-1-2-20260827
git checkout --detach FETCH_HEAD
git rev-parse HEAD
git rev-parse 'HEAD^{tree}'
git status --porcelain=v1 --untracked-files=all
```

Then refuse to continue unless every check below holds:

```bash
# 1. The defective V3.1 baseline must not be the qualification source.
test "$(git rev-parse HEAD)" != "676f1a6347152140df59b742662f42e040e06f12" || exit 1

# 2. The remediation must be an ancestor of, or equal to, the checked-out source.
git merge-base --is-ancestor 676f1a6347152140df59b742662f42e040e06f12 HEAD || exit 1

# 3. The V3.1.2 factory contracts must be present in this tree.
test -f factory_source_v3_1/factory/ACCEPTANCE_MATRIX.md || exit 1
test -f factory_source_v3_1/factory/RELEASE_DURABLE_HANDOFF.md || exit 1
grep -q '"factory_version": "3.1.2"' factory_source_v3_1/verify_factory.py || exit 1
```

Record HEAD, tree, branch, and the outcome of each check in `local_evidence/SOURCE_IDENTITY.json`. The worktree must be clean. Do not continue if the branch cannot be fetched, any check above fails, or the source identity cannot be recorded.

## 3. Run the factory gates without modification

```bash
cd factory_source_v3_1
python3 materialize.py
python3 -m py_compile web_bridge.py materialize.py tests/test_web_bridge.py run_red_team.py verify_factory.py
python3 -m unittest discover -s tests -v
python3 run_red_team.py
python3 verify_factory.py --json factory/verification/FACTORY_VERIFICATION.json
python3 web_bridge.py export-schemas /tmp/web-bridge-schemas
```

Required result:

- compilation: PASS
- unittest suite: PASS
- red-team: PASS with zero failed cases
- factory verifier: PASS
- checked-in and generated command action sets: identical

Copy stdout/stderr and generated verification JSON into a timestamped `local_evidence/<UTC timestamp>/` directory. A failed deterministic gate is RED. Do not begin browser or real-agent work while any deterministic gate is RED.

## 4. Create machine-local configuration safely

Copy `config.example.toml` outside the repository or to an ignored machine-local path. Set:

- `state_dir` and `artifact_dir` to private, durable local storage;
- the smallest possible `allowed_project_roots`;
- only required executable names in `command_allowlist`;
- only required non-secret names in `environment_allowlist`;
- the actual non-protected checkpoint branch;
- direct argv templates and probe argv for each locally installed agent;
- Web transport `spool` initially;
- Playwright `dry_run=true` until the outbound canary is approved.

Never place cookies, API keys, passwords, bearer tokens, SSH keys, or browser storage exports in Git or evidence bundles. Record secret **names and presence**, never secret values.

## 5. Run Doctor and classify each seam

```bash
python3 web_bridge.py --config <machine-config.toml> doctor --project-root <disposable-project-root> \
  > local_evidence/<timestamp>/DOCTOR.json
```

Classification rules:

- **GREEN**: deterministic gate passed and the exact target-host probe has recorded successful evidence.
- **YELLOW**: source and diagnostics are prebuilt, but the target behavior has not yet been observed or has a bounded compatibility mismatch.
- **RED**: invariant violation, corrupt state/artifact, failed factory gate, unsafe branch/path/environment, unbounded provider behavior, or ambiguous effect requiring evidence.

A YELLOW seam does not authorize guessing. Follow the corresponding decision tree below.

### Doctor status scope

Doctor reports **two different kinds of claim**, and they must never be conflated:

| Scope in `DOCTOR.json` | What a GREEN value means | What it does **not** mean |
| --- | --- | --- |
| `EXECUTABLE_PROBE` | The configured executable exists on `PATH`, ran with `shell=False`, and exited `0` (typically a `--version` probe). For the Playwright seam it means only that the module imported. | Nothing about authentication, output semantics, worktree containment, timeout behavior, or session continuity. |
| `DETERMINISTIC_LOCAL_TRANSPORT` | A locally owned, test-covered facility (Python, state dir, SQLite, spool transport) is usable. | Nothing about any remote provider. |
| `REAL_ADAPTER_COMPATIBILITY` | Reserved for recorded live-canary evidence. | — |

Every `agent:<name>` and Playwright `web` check therefore carries an explicit `adapter_compatibility` field. **Doctor always reports that field as `YELLOW`.** Doctor cannot emit `REAL_ADAPTER_COMPATIBILITY=GREEN`; only the recorded canary evidence required by `docs/COMPATIBILITY_AUTHORITY.md` §6–§8 promotes a seam, and that promotion is recorded in `COMPATIBILITY_DECISIONS.md`, never inferred from Doctor.

Consequently `overall: "GREEN"` in `DOCTOR.json` is an `EXECUTABLE_PROBE`-scoped statement (the report also carries `overall_scope`). It is not local release readiness and must never be reported as adapter compatibility.

## 6. Codex and AGY compatibility probes

For each configured adapter:

1. Run the configured `probe` argv directly with `shell=False` semantics. Record executable path, version output, exit code, UTC time, and host package source.
2. Inspect the configured argv template. It may substitute only `{worktree}`, `{prompt_file}`, and `{output_file}`. It may not invoke a shell.
3. Create a disposable Git repository on a disposable non-protected branch.
4. Use a no-op prompt that asks the agent only to write a unique marker file under that repository and report the path. Do not permit network credentials, merges, pushes, or edits outside the worktree.
5. Verify the process exit code, output-file behavior, marker bytes, working directory containment, and Git diff.
6. Delete the disposable repository after preserving redacted evidence.

Decision tree:

- Probe missing/executable not found: keep YELLOW; correct only the machine-local probe/argv path.
- CLI flags differ but behavior is otherwise observable: update only the machine-local argv template; rerun the full no-op canary.
- Output is emitted to a different documented file or stdout: adapt only the source-known adapter boundary, add a deterministic fake test for the new behavior, rerun all gates, and record the exact version range.
- Wrapper requires shell syntax, hidden global state, unrestricted credentials, or writes outside the worktree: RED and escalate. Do not wrap it in `bash -c`.
- Agent exits without conclusive output: effect result is FAILED or AMBIGUOUS according to evidence; never infer success from an open native session.

Store `CODEX_PROBE.json` and/or `AGY_PROBE.json`, redacted command arrays, stdout/stderr hashes, and canary Git diffs under the timestamped evidence directory.

## 7. Browser and ChatGPT compatibility probes

Use operator-launched authenticated system Google Chrome attached only through loopback CDP at `http://127.0.0.1:9222`. Never launch/close Chrome, invoke `launchPersistentContext`, or read/copy cookies or browser storage.

1. Keep the production transport set to `spool` while validating deterministic end-to-end behavior.
2. Install the optional Playwright dependency only on the target host.
3. Configure a machine-local selector profile with the exact conversation URL, composer selector, send selector, and timeout.
4. Run `Doctor`. `web.status=YELLOW` is expected until a live selector canary succeeds.
5. With `dry_run=true`, verify that no message is sent and no false acknowledgement is produced.
6. With explicit operator approval, set `dry_run=false` and deliver one harmless, uniquely identified result frame to a disposable ChatGPT conversation.
7. Record page URL before/after, selector match counts, send click outcome, visible unique marker, provider timestamp, and screenshot hash. Do not record cookies or unrelated conversation content.
8. Require exact latest user-authored result equality before SENT, then retry across reload and prove zero duplicate clicks. Do not mark ACKED from visibility; the exact token must arrive in an assistant-authored control.

Inbound browser polling is a bounded pull seam, not broad DOM scraping or prompt interpretation. Enable it only for an explicit poll against an exact existing conversation page and only after all of the following are observed and documented:

- a uniquely scoped container for the target conversation;
- exact extraction of one complete assistant-authored supervisor-control frame;
- stable message identity or a content digest preventing duplicate ingestion;
- deterministic behavior across reload and page replacement;
- proof that text outside the frame is ignored;
- a fake-backed regression test for every observed selector/normalization rule.

The poll must reject zero or multiple page/container matches and multiple
message/identity/content matches. A zero-match newest-message selector is inert. It may
read only that one assistant-authored content node, must never install a permanent
observer, and must bind the stable provider message ID when present. If that ID
is absent, derive a deterministic identity from the logical conversation and
normalized frame content; never invent a random identity.

Selector drift, login challenge, rate limit, CAPTCHA, provider experiment, or ambiguous send result keeps the seam YELLOW or RED. Rotate/reopen the page and preserve the logical conversation ID; do not create a second local effect.

## 8. Execute crash/recovery canaries in the prescribed order

Follow `docs/LIVE_CANARY_RUNBOOK.md`. At minimum, demonstrate:

1. crash after PREPARED but before launch -> restart reports `SAFE_NOT_STARTED` and launches at most once;
2. loss after LAUNCHING but before a trustworthy start/result receipt -> inside grace `AWAITING_START_RECEIPT`, after expiry `AMBIGUOUS_LAUNCH_GAP`, no automatic replay;
3. result file written before DB ingestion -> restart ingests exactly once;
4. outbox committed before delivery -> restart redelivers the same message ID without another local effect;
5. message SENT before ACK -> state remains SENT until the exact same-conversation token appears in an assistant control;
6. browser page replacement -> same logical conversation, no duplicate task/effect.

Use only disposable repositories and non-protected branches. Preserve state database copies, result/started receipts, task/effect rows, and outbox rows for each canary.

## 9. Permitted compatibility edits

You may change only:

- machine-local paths, bounded timeouts, selector strings, and the locked loopback CDP endpoint;
- machine-local direct argv/probe templates;
- explicit endpoint capacity/health metadata;
- a narrowly scoped adapter implementation when an observed target version requires it, accompanied by a fake, regression test, compatibility record, and full verifier rerun;
- documentation and redacted evidence.

You may not change the state machine, effect identity, replay policy, framing, branch policy, acknowledgement semantics, or security boundary without Pro architecture review.

## 10. Required local completion evidence

Create a redacted bundle containing:

- `SOURCE_IDENTITY.json`
- `ENVIRONMENT.md` with OS, Python, Git, browser, Playwright, Codex, and AGY versions
- `DOCTOR.json`
- `FACTORY_VERIFICATION.json`
- `RED_TEAM_RESULTS.json`
- `CODEX_PROBE.json` and/or `AGY_PROBE.json`
- `PLAYWRIGHT_PROBE.json`
- `CANARY_RESULTS.json`
- `COMPATIBILITY_DECISIONS.md`
- hashes of all evidence files

Do not include secrets, browser profile data, repository credentials, or unrelated user content.

## 11. Completion report format

Report exactly:

```text
SOURCE_HEAD=<40-char SHA>
SOURCE_TREE=<40-char SHA>
DETERMINISTIC_FACTORY_GATES=PASS|FAIL
SPOOL_E2E=PASS|FAIL
CODEX_COMPATIBILITY=GREEN|YELLOW|RED|NOT_INSTALLED
AGY_COMPATIBILITY=GREEN|YELLOW|RED|NOT_INSTALLED
PLAYWRIGHT_OUTBOUND=GREEN|YELLOW|RED|NOT_TESTED
PLAYWRIGHT_INBOUND=GREEN|YELLOW|RED|NOT_TESTED
CRASH_RECOVERY_CANARIES=PASS|FAIL
PROTECTED_BRANCH_UNCHANGED=PASS|FAIL
UNRESOLVED_AMBIGUOUS_EFFECTS=<integer>
LOCAL_RELEASE_READINESS=PASS|FAIL
EVIDENCE_BUNDLE_SHA256=<64-char digest>
```

`LOCAL_RELEASE_READINESS=PASS` is forbidden unless deterministic gates, spool end-to-end, protected-branch checks, and all required crash/recovery canaries pass, and every enabled real adapter is GREEN. Unused adapters may remain `NOT_INSTALLED`; untested enabled adapters may not be represented as GREEN.
