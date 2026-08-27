# Web Bridge Bootstrap — Factory Source V3.1.2

This directory is a self-contained, dependency-free factory implementation of the Web Bridge bootstrap. The audited runtime is stored as three reviewable source parts and deterministically materialized as `web_bridge.py` by `materialize.py`. Contracts, SQLite state, effect authorization, detached execution, recovery, routing, packages, transports, Doctor, CLI, tests, red-team, and handoff policy are all part of this remote source tree.

## Locked product properties

- Only an exact assistant-authored `WEB_BRIDGE_CONTROL_V1` can carry a validated command or scoped ACK. Arbitrary prose and user-authored turns are inert.
- SQLite WAL state—not browser pages or native agent conversations—owns continuity.
- A unique semantic/effect identity is committed before a local effect can launch.
- Launch is transactionally claimed. A missing start receipt waits only through a bounded persistent grace, then becomes `AMBIGUOUS`; it is never automatically replayed.
- Terminal result and durable Web outbox insertion are one transaction. `SENT` is not `ACKED`.
- Complete V3.1.1 in-flight receipts remain recoverable; verified full artifacts are retained while V3.1.2 backfills bounded Web-visible output.
- Logical conversations survive page/session rotation.
- Generic execution is argv-only, shell-free, command-allowlisted, cwd-contained, and credential-scrubbed.
- Mutations require the configured checkpoint branch; `main` and `master` are blocked.
- StatePackage and PrebuiltPackage are deterministic, content-addressed, manifest-verified ZIPs with zip-slip and symlink rejection.
- Spool transport remains deterministic. Operational Playwright attaches only to operator-owned system Chrome over loopback CDP, validates assistant inbound/user outbound roles, and suppresses duplicate result clicks across retry/reload.
- Full stdout/stderr remains content-addressed while bounded UTF-8-safe output and truncation/digest metadata are included in Web-visible terminal results.

## Clean bootstrap

```bash
cd factory_source_v3_1
python3 materialize.py
python3 -m py_compile web_bridge.py tests/test_web_bridge.py run_red_team.py verify_factory.py
python3 -m unittest discover -s tests -v
python3 run_red_team.py
python3 verify_factory.py --json factory/verification/FACTORY_VERIFICATION.json
python3 web_bridge.py export-schemas schemas
python3 web_bridge.py --config config.example.toml doctor
```

## First local deployment

1. Copy `config.example.toml` to a machine-local config and restrict `allowed_project_roots`.
2. Initialize the state database with `python3 web_bridge.py --config <config> init`.
3. Create a non-protected Git checkpoint branch in the target worktree.
4. Register it with `register-project`.
5. Use the spool inbox for the first end-to-end canary. Do not enable Playwright until every GREEN gate passes.
6. Follow `docs/FLASH_LOCAL_OWNER_PROMPT.md` and `docs/LIVE_CANARY_RUNBOOK.md` for YELLOW decisions.

## Command frame

```text
<<<WEB_BRIDGE_COMMAND_V1>>>
{"protocol_version":1,...}
<<<END_WEB_BRIDGE_COMMAND_V1>>>
```

No command is inferred from text outside this frame.

## Supervisor control frame

```text
<<<WEB_BRIDGE_CONTROL_V1>>>
{"protocol_version":1,"conversation_id":"...","ack_token":null,"command":{...}}
<<<END_WEB_BRIDGE_CONTROL_V1>>>
```

For Playwright operation, the complete frame must be the exact body of one uniquely scoped assistant-authored turn. ACK is processed before a bundled command and is valid only for an outbox row in the same conversation.

## Status semantics

- `PREPARED`: intent and effect identity are durable; launch not authorized yet.
- `LAUNCHING` (effect) / `RUNNING` (task): launch authorization is claimed; duplicate launch is blocked.
- `AWAITING_START_RECEIPT` (recovery decision): still inside bounded receipt grace; no replay or terminal transition.
- `RUNNING`: matching process receipt is observable.
- `AMBIGUOUS`: an effect may have happened but terminal evidence is absent; manual/evidence-based resolution only.
- `SUCCEEDED`, `FAILED`, `CANCELLED`: terminal.

## Scope honesty

`doctor` is a local diagnostic, and its statuses are scoped. A GREEN `agent:<name>` or Playwright `web` check has `scope: EXECUTABLE_PROBE`: the executable or module answered, nothing more. Each such check also carries `adapter_compatibility: YELLOW`, and the report's `real_adapter_compatibility` block is always YELLOW — Doctor cannot certify live authenticated execution, output semantics, containment, timeout behavior, or session continuity. Only the recorded canaries in `docs/COMPATIBILITY_AUTHORITY.md` promote a seam.

The factory verifier can pass without pretending that target-host Chrome CDP attachment, ChatGPT DOM, Codex CLI, or AGY behavior has been empirically observed. Those seams remain YELLOW until the local owner records the exact probe outputs and canary evidence prescribed in the runbook. Factory PASS means the architecture, implementation, deterministic tests, red-team checks, and handoff are complete and remotely durable—not that an unobserved provider UI has been certified.
