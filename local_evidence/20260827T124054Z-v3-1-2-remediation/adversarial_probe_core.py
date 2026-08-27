"""Independent adversarial probe for V3.1.2 review items A-I.

Written against the public web_bridge API only; does not reuse repo test
assertions. Every check states the attack and the required fail-closed outcome.
"""
from __future__ import annotations

import datetime as dt, json, sys, tempfile, subprocess, dataclasses
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import web_bridge as wb

UTC = dt.timezone.utc
FINDINGS: list[tuple[str, str, str]] = []


def check(item: str, name: str, ok: bool, detail: str = "") -> None:
    FINDINGS.append((item, name, "PASS" if ok else "FAIL"))
    print(f"[{'PASS' if ok else 'FAIL'}] {item} {name} {detail}")


def git(root, *a):
    p = subprocess.run(["git", "-C", str(root), *a], text=True, capture_output=True)
    if p.returncode:
        raise AssertionError(p.stderr)
    return p.stdout.strip()


def init_git(root: Path, branch="factory/test"):
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init"); git(root, "config", "user.email", "a@b.invalid")
    git(root, "config", "user.name", "probe")
    (root / "README.md").write_text("seed\n")
    git(root, "add", "README.md"); git(root, "commit", "-m", "seed")
    git(root, "checkout", "-b", branch)


def cfg(base: Path, root: Path) -> wb.BridgeConfig:
    state = base / "state"
    return wb.BridgeConfig(
        state_dir=state, artifact_dir=state / "artifacts",
        allowed_project_roots=(root.resolve(),),
        command_allowlist=(Path(sys.executable).name, "python3", "python"),
        environment_allowlist=("PATH", "HOME", "LANG", "TMPDIR"),
        protected_branches=("main", "master"), effect_timeout_seconds=30,
        agent_adapters={}, web={"transport": "spool", "dry_run": True},
    )


def cmd_obj(*, command_id="cmd-1", conversation_id="conversation-1",
            idempotency_key="idem-1", argv=None, project_id="project-1"):
    issued = dt.datetime.now(UTC)
    return {
        "protocol_version": 1, "command_id": command_id, "project_id": project_id,
        "conversation_id": conversation_id, "action": "run_argv",
        "payload": {"argv": argv or [Path(sys.executable).name, "-c", "print('ok')"]},
        "idempotency_key": idempotency_key,
        "issued_at": issued.isoformat().replace("+00:00", "Z"),
        "deadline": (issued + dt.timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        "preconditions": {}, "source": {"provider": "chatgpt", "message_id": "m-1"},
    }


def control_frame(conversation_id, ack_token, command=None):
    body = {"protocol_version": 1, "conversation_id": conversation_id,
            "ack_token": ack_token, "command": command}
    return f"{wb.CONTROL_BEGIN}\n{wb.canonical_json(body)}\n{wb.CONTROL_END}"


# ---------------------------------------------------------------- A / B
def probe_ack_atomicity_and_isolation():
    with tempfile.TemporaryDirectory() as td:
        base = Path(td); root = base / "repo"; init_git(root)
        c = wb.Coordinator(cfg(base, root))
        c.register_project("project-1", root, "factory/test")
        # Drive one real command to terminal so an outbox row + ack token exists.
        c.dispatch_text(wb.CommandEnvelope.from_object(cmd_obj()).framed())
        c.tick(None)
        for _ in range(80):
            row = c.store.connection.execute(
                "SELECT * FROM outbox WHERE conversation_id='conversation-1'").fetchone()
            if row: break
            c.tick(None)
        assert row is not None, "no outbox produced"
        token = row["ack_token"]; mid = row["message_id"]
        state0 = row["state"]

        # I: real agent stdout must be Web-visible, not just a digest.
        env = json.loads(row["payload_json"])
        web_out = env["result"]["web_stdout"]
        check("I", "actual agent stdout in web_stdout", "ok" in web_out, repr(web_out.strip()[:40]))
        check("I", "full artifact digest preserved", bool(env["result"]["stdout_artifact"]))

        # SENT != ACKED: PENDING must not be ACK-able.
        check("A", "PENDING result is not ACK-able",
              c.store.acknowledge(token, "conversation-1") is False, f"(state={state0})")
        c.store.mark_sent(mid)

        # A: ACK bundled with a command for a DIFFERENT conversation must not
        # consume the ACK and must not dispatch the command.
        bad = control_frame("conversation-1", token,
                            cmd_obj(command_id="cmd-2", conversation_id="conversation-9",
                                    idempotency_key="idem-2"))
        raised = None
        try:
            c.process_control(wb.TransportControl("conversation-1", token,
                                                  json.loads(json.dumps(bad)) and bad,
                                                  "pm-2", "assistant"))
        except Exception as exc:
            raised = exc
        # SupervisorControl binds command.conversation_id == control conversation,
        # so the mismatch must be rejected somewhere before ACK mutation.
        st = c.store.connection.execute(
            "SELECT state FROM outbox WHERE ack_token=?", (token,)).fetchone()["state"]
        check("A", "cross-conversation bundled command rejected", raised is not None,
              type(raised).__name__ if raised else "")
        check("A", "prior result NOT acked by rejected control", st == "SENT", f"(state={st})")
        tasks_after = c.store.connection.execute("SELECT COUNT(*) n FROM tasks").fetchone()["n"]
        check("A", "no task created by rejected control", tasks_after == 1, f"(tasks={tasks_after})")

        # A: forged/invalid token must not dispatch the bundled command.
        forged = "ack-" + "0" * 32
        raised = None
        try:
            c.process_control(wb.TransportControl("conversation-1", forged, None, "pm-3", "assistant"))
        except Exception as exc:
            raised = exc
        check("A", "forged ACK token rejected", raised is not None, type(raised).__name__ if raised else "")

        # B: correct token but WRONG conversation scope must not ACK.
        raised = None
        try:
            c.process_control(wb.TransportControl("conversation-9", token, None, "pm-4", "assistant"))
        except Exception as exc:
            raised = exc
        st = c.store.connection.execute(
            "SELECT state FROM outbox WHERE ack_token=?", (token,)).fetchone()["state"]
        check("B", "wrong-conversation ACK rejected", raised is not None)
        check("B", "conversation A result unaffected by conversation B ACK", st == "SENT")

        # 7: user-authored content is never supervisor authority.
        raised = None
        try:
            c.process_control(wb.TransportControl("conversation-1", token, None, "pm-5", "user"))
        except wb.SecurityError as exc:
            raised = exc
        check("7", "user-authored control refused as authority", raised is not None)

        # Correct scoped ACK now succeeds, and is idempotent.
        r1 = c.process_control(wb.TransportControl("conversation-1", token, None, "pm-6", "assistant"))
        r2 = c.process_control(wb.TransportControl("conversation-1", token, None, "pm-6", "assistant"))
        st = c.store.connection.execute(
            "SELECT state FROM outbox WHERE ack_token=?", (token,)).fetchone()["state"]
        check("A", "correct scoped ACK consumed", r1["acknowledged"] is True and st == "ACKED")
        check("A", "repeated identical control is idempotent", r2["acknowledged"] is True and st == "ACKED")
        c.close()


# ---------------------------------------------------------------- C
def probe_v311_upgrade_safety():
    with tempfile.TemporaryDirectory() as td:
        base = Path(td); root = base / "repo"; init_git(root)
        configuration = cfg(base, root)
        c = wb.Coordinator(configuration)
        c.register_project("project-1", root, "factory/test")
        c.dispatch_text(wb.CommandEnvelope.from_object(cmd_obj()).framed())
        effect = c.store.connection.execute("SELECT * FROM effects").fetchone()

        # Old V3.1.1 request on disk: no web_output_max_bytes at all.
        rp = Path(effect["request_path"])
        req = json.loads(rp.read_text())
        req.pop("web_output_max_bytes", None)
        rp.write_text(wb.canonical_json(req))
        check("C/13", "V3.1.1 request without web_output_max_bytes still parses",
              wb.EffectRequest.from_dict(json.loads(rp.read_text())).web_output_max_bytes
              == wb.DEFAULT_WEB_OUTPUT_MAX_BYTES)

        # Old V3.1.1 terminal result on disk: no web_* fields, real artifacts.
        artifacts = wb.ArtifactStore(configuration.artifact_dir)
        payload = "AGENT-MARKER-XYZ\n" + ("x" * 50)
        digest = artifacts.put_text(payload)
        legacy = {
            "protocol_version": 1, "effect_key": effect["effect_key"],
            "task_id": effect["task_id"], "status": "SUCCEEDED",
            "started_at": wb.utcnow(), "finished_at": wb.utcnow(), "exit_code": 0,
            "stdout_artifact": digest, "stderr_artifact": None, "data": {}, "error": None,
        }
        Path(effect["result_path"]).write_text(wb.canonical_json(legacy))
        c.store.mark_effect_running(effect["effect_key"], {
            "pid": 1, "boot_id": "boot", "start_ticks": 1})
        rm = wb.RecoveryManager(c.store, configuration.launch_receipt_grace_seconds)
        eff = c.store.connection.execute("SELECT * FROM effects").fetchone()
        mid = rm.ingest_result_file(eff)
        env = json.loads(c.store.connection.execute(
            "SELECT payload_json FROM outbox WHERE message_id=?", (mid,)).fetchone()["payload_json"])
        res = env["result"]
        check("C", "legacy receipt ingestible without rerun", res["status"] == "SUCCEEDED")
        check("C", "full artifact digest preserved", res["stdout_artifact"] == digest)
        check("C", "deterministic bounded Web output derived",
              "AGENT-MARKER-XYZ" in res["web_stdout"]
              and res["web_stdout_sha256"] == wb.sha256_bytes(res["web_stdout"].encode()))
        n = c.store.connection.execute("SELECT COUNT(*) n FROM outbox").fetchone()["n"]
        mid2 = rm.ingest_result_file(eff)
        n2 = c.store.connection.execute("SELECT COUNT(*) n FROM outbox").fetchone()["n"]
        check("C", "completes/outboxes exactly once", n == 1 and n2 == 1 and mid2 == mid)

        # 14/18: partially extended result must be rejected (no silent half-upgrade).
        half = dict(legacy); half["web_stdout"] = "x"
        try:
            wb.EffectResult.from_dict(half); ok = False
        except wb.ContractError:
            ok = True
        check("18", "partially extended result rejected", ok)
        c.close()


# ---------------------------------------------------------------- F/G/17
def probe_disclosure_selector_and_bounds():
    logical = "conversation-1"
    frame = control_frame(logical, None, cmd_obj())
    # F: the disclosure UI label must never enter the control frame text. The
    # content selector reads only the content node, so simulate the snapshot the
    # transport builds AFTER clicking: text is content-only.
    snap = wb.BrowserMessageSnapshot(1, 1, 1, 1, 1, frame, "pm-1", "assistant")
    controls = wb.bounded_inbound_controls(snap, logical)
    check("F", "clean assistant control accepted", len(controls) == 1)

    polluted = wb.BrowserMessageSnapshot(
        1, 1, 1, 1, 1, "Show more\n" + frame + "\nShow less", "pm-1", "assistant")
    try:
        wb.bounded_inbound_controls(polluted, logical); ok = False
    except wb.ContractError:
        ok = True
    check("F", "disclosure text surrounding frame fails closed", ok)

    # G: ambiguous selector must raise, not return a half-trusted control.
    for label, s in [
        ("2 conversation matches", wb.BrowserMessageSnapshot(1, 2, 1, 1, 1, frame, "p", "assistant")),
        ("2 message matches", wb.BrowserMessageSnapshot(1, 1, 2, 1, 1, frame, "p", "assistant")),
        ("2 identity matches", wb.BrowserMessageSnapshot(1, 1, 1, 2, 1, frame, "p", "assistant")),
        ("2 content matches", wb.BrowserMessageSnapshot(1, 1, 1, 1, 2, frame, "p", "assistant")),
    ]:
        try:
            wb.bounded_inbound_controls(s, logical); ok = False
        except wb.StateError:
            ok = True
        check("G", f"ambiguity fails closed: {label}", ok)

    # 7: user-authored DOM turn is never supervisor authority.
    try:
        wb.bounded_inbound_controls(
            wb.BrowserMessageSnapshot(1, 1, 1, 1, 1, frame, "pm-1", "user"), logical)
        ok = False
    except wb.SecurityError:
        ok = True
    check("7", "user-role DOM turn refused", ok)

    # 10: control bound to a different conversation must be refused.
    try:
        wb.bounded_inbound_controls(
            wb.BrowserMessageSnapshot(1, 1, 1, 1, 1, control_frame("conversation-9", None, None)
                                      if False else control_frame("conversation-9", "ack-x"),
                                      "pm-1", "assistant"), logical)
        ok = False
    except wb.ContractError:
        ok = True
    check("10", "wrong logical conversation refused", ok)

    # 17: UTF-8-safe bounded output never splits a codepoint.
    text = "é" * 100
    inline, truncated, dg = wb.bounded_web_text(text, 15)
    check("17", "UTF-8-safe truncation",
          truncated and len(inline.encode()) <= 15 and inline == "é" * 7
          and dg == wb.sha256_bytes(inline.encode()), f"({len(inline.encode())} bytes)")


# ---------------------------------------------------------------- H
def probe_launch_grace():
    with tempfile.TemporaryDirectory() as td:
        base = Path(td); root = base / "repo"; init_git(root)
        configuration = cfg(base, root)
        c = wb.Coordinator(configuration)
        c.register_project("project-1", root, "factory/test")
        c.dispatch_text(wb.CommandEnvelope.from_object(cmd_obj()).framed())
        eff = c.store.connection.execute("SELECT * FROM effects").fetchone()
        # Authorize launch durably but produce no started receipt.
        c.store.connection.execute(
            "UPDATE effects SET state='LAUNCHING',updated_at=? WHERE effect_key=?",
            (wb.utcnow(), eff["effect_key"]))
        c.store.connection.commit()
        inside = wb.RecoveryManager(c.store, 60.0).reconcile()
        check("H", "inside grace -> AWAITING_START_RECEIPT",
              any(o.get("decision") == "AWAITING_START_RECEIPT" for o in inside), str(inside))
        # Deterministically age the launch past the grace window.
        past = (dt.datetime.now(UTC) - dt.timedelta(seconds=30)).isoformat().replace("+00:00", "Z")
        c.store.connection.execute(
            "UPDATE effects SET updated_at=? WHERE effect_key=?", (past, eff["effect_key"]))
        c.store.connection.commit()
        outside = wb.RecoveryManager(c.store, 5.0).reconcile()
        check("H", "after grace -> AMBIGUOUS_LAUNCH_GAP",
              any(o.get("decision") == "AMBIGUOUS_LAUNCH_GAP" for o in outside), str(outside))
        again = wb.RecoveryManager(c.store, 5.0).reconcile()
        check("H", "ambiguous is never automatically replayed",
              not any(o.get("decision") == "LAUNCHED" for o in again))
        c.close()


# ---------------------------------------------------------------- 20
def probe_transport_factory():
    with tempfile.TemporaryDirectory() as td:
        base = Path(td); root = base / "repo"; root.mkdir()
        cf = cfg(base, root)
        t = wb.create_transport(cf)
        check("20", "spool transport selected", isinstance(t, wb.SpoolTransport))
        bad = dataclasses.replace(cf, web={"transport": "carrier-pigeon"})
        try:
            wb.create_transport(bad); ok = False
        except wb.ContractError:
            ok = True
        check("20", "unknown transport fails closed", ok)
        # 16: non-loopback CDP must be refused.
        try:
            wb.PlaywrightChatGPTTransport({
                "cdp_endpoint": "http://10.0.0.5:9222", "conversation_url": "u",
                "conversation_selector": "s", "inbound_message_selector": "s",
                "inbound_identity_selector": "s", "inbound_content_selector": "s",
                "outbound_message_selector": "s", "outbound_identity_selector": "s",
                "outbound_content_selector": "s", "logical_conversation_id": "conversation-1",
                "composer_selector": "s", "send_selector": "s"}, dry_run=True)
            ok = False
        except wb.ContractError:
            ok = True
        check("16", "non-loopback CDP endpoint refused", ok)


for fn in (probe_ack_atomicity_and_isolation, probe_v311_upgrade_safety,
           probe_disclosure_selector_and_bounds, probe_launch_grace, probe_transport_factory):
    print(f"\n=== {fn.__name__} ===")
    fn()

fails = [f for f in FINDINGS if f[2] == "FAIL"]
print(f"\n==== ADVERSARIAL PROBE: {len(FINDINGS)-len(fails)}/{len(FINDINGS)} PASS ====")
for f in fails:
    print("FAILED:", f)
sys.exit(1 if fails else 0)
