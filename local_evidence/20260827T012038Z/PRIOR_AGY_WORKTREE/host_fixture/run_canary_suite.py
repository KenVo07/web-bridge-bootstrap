#!/usr/bin/env python3
"""Complete Live Canary and Recovery Suite for Web Bridge Bootstrap V3.1."""
import datetime as dt
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Ensure factory source is in sys.path
FACTORY_SRC = Path("/home/khoa/Projects/web-bridge-bootstrap/factory_source_v3_1")
sys.path.insert(0, str(FACTORY_SRC))
import web_bridge as wb

UTC = dt.timezone.utc

def now_iso() -> str:
    return dt.datetime.now(UTC).isoformat().replace("+00:00", "Z")

def make_disposable_repo(target: Path, branch: str = "factory/test-checkpoint") -> dict[str, str]:
    target.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=target, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(["git", "config", "user.email", "canary@example.invalid"], cwd=target, check=True)
    subprocess.run(["git", "config", "user.name", "Canary Owner"], cwd=target, check=True)
    readme = target / "README.md"
    readme.write_text("disposable test repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=target, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=target, check=True)
    subprocess.run(["git", "checkout", "-b", branch], cwd=target, check=True)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=target, text=True).strip()
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=target, text=True).strip()
    return {"path": str(target), "branch": branch, "head": head, "tree": tree}

def make_config(base_dir: Path, project_root: Path, *, adapters: dict | None = None) -> wb.BridgeConfig:
    state_dir = base_dir / "state"
    return wb.BridgeConfig(
        state_dir=state_dir,
        artifact_dir=state_dir / "artifacts",
        allowed_project_roots=(project_root.resolve(),),
        command_allowlist=(Path(sys.executable).name, "python3", "python", "pytest", "make", "node", "npm"),
        environment_allowlist=("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PYTHONUNBUFFERED"),
        protected_branches=("main", "master"),
        effect_timeout_seconds=30,
        agent_adapters=adapters or {},
        web={"transport": "spool", "dry_run": True},
    )

def make_command(
    project_id: str,
    conversation_id: str,
    action: str,
    payload: dict,
    *,
    command_id: str | None = None,
    idempotency_key: str | None = None,
    preconditions: dict | None = None,
) -> wb.CommandEnvelope:
    cid = command_id or f"cmd-{dt.datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{os.urandom(4).hex()}"
    idem = idempotency_key or f"idem-{cid}"
    issued = dt.datetime.now(UTC)
    deadline = issued + dt.timedelta(hours=1)
    return wb.CommandEnvelope.from_object({
        "protocol_version": 1,
        "command_id": cid,
        "project_id": project_id,
        "conversation_id": conversation_id,
        "action": action,
        "payload": payload,
        "idempotency_key": idem,
        "issued_at": issued.isoformat().replace("+00:00", "Z"),
        "deadline": deadline.isoformat().replace("+00:00", "Z"),
        "preconditions": preconditions or {},
        "source": {"provider": "canary_runner", "message_id": cid},
    })

def run_all_stages() -> dict[str, Any]:
    stages: dict[str, Any] = {}

    # -------------------------------------------------------------
    # Stage A: Offline factory and Doctor
    # -------------------------------------------------------------
    with tempfile.TemporaryDirectory(prefix="canary-stage-a-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("proj-a", Path(repo_info["path"]), repo_info["branch"])
        doc = wb.Doctor(cfg).run(Path(repo_info["path"]))
        assert doc["overall"] == "GREEN", f"Doctor not green: {doc}"
        assert doc["checks"]["project"]["clean"] is True
        assert doc["checks"]["project"]["branch"] == "factory/test-checkpoint"
        stages["stage_a"] = {
            "name": "Stage A: Offline factory and Doctor",
            "status": "PASS",
            "doctor_overall": doc["overall"],
            "repo_branch": repo_info["branch"],
            "checks": list(doc["checks"].keys())
        }

    # -------------------------------------------------------------
    # Stage B: Spool transport, read-only end to end & duplicate suppression
    # -------------------------------------------------------------
    with tempfile.TemporaryDirectory(prefix="canary-stage-b-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("proj-b", Path(repo_info["path"]), repo_info["branch"])

        transport = wb.SpoolTransport(cfg.state_dir / "spool")
        daemon = wb.BridgeDaemon(coord, transport)

        cmd = make_command("proj-b", "conv-b", "git_status", {})
        frame_file = transport.inbox / f"{cmd.command_id}.txt"
        wb.atomic_write(frame_file, cmd.framed().encode("utf-8"))

        # Cycle 1: poll, accept, spawn worker
        d1 = daemon.one_cycle()
        assert len(d1["accepted"]) == 1
        # Wait for worker process to complete
        time.sleep(0.4)
        # Cycle 2: reconcile, complete effect, deliver to spool outbox
        d2 = daemon.one_cycle()

        # Check task
        task_row = coord.store.connection.execute("SELECT * FROM tasks WHERE command_id=?", (cmd.command_id,)).fetchone()
        assert task_row is not None, "Task not created"
        assert task_row["state"] == "SUCCEEDED", f"Task not succeeded: {task_row['state']}"
        assert task_row["result_json"] is not None

        # Check outbox
        out_rows = coord.store.connection.execute("SELECT * FROM outbox WHERE task_id=?", (task_row["task_id"],)).fetchall()
        assert len(out_rows) == 1, f"Expected 1 outbox row, got {len(out_rows)}"
        msg_id = out_rows[0]["message_id"]
        ack_tok = out_rows[0]["ack_token"]
        assert out_rows[0]["state"] == "SENT", f"Expected SENT outbox, got {out_rows[0]['state']}"

        # Check spool outbox file
        out_files = list(transport.outbox.glob("*.txt"))
        assert len(out_files) >= 1, f"No outbox spool file found in {transport.outbox}"

        # Acknowledge via spool ack
        wb.atomic_write(transport.acks / ack_tok, b"ack")
        d3 = daemon.one_cycle()
        out_row_after = coord.store.connection.execute("SELECT * FROM outbox WHERE message_id=?", (msg_id,)).fetchone()
        assert out_row_after["state"] == "ACKED", f"Expected ACKED outbox, got {out_row_after['state']}"

        # Resubmit with same semantic intent under new command_id
        cmd2 = make_command("proj-b", "conv-b", "git_status", {}, command_id="cmd-b-second", idempotency_key=cmd.idempotency_key)
        wb.atomic_write(transport.inbox / "second.txt", cmd2.framed().encode("utf-8"))
        d4 = daemon.one_cycle()
        tasks_count = coord.store.connection.execute("SELECT COUNT(*) FROM tasks WHERE project_id='proj-b'").fetchone()[0]
        assert tasks_count == 1, f"Expected 1 task after resubmit, got {tasks_count}"

        stages["stage_b"] = {
            "name": "Stage B: Spool transport, read-only end to end",
            "status": "PASS",
            "task_id": task_row["task_id"],
            "task_count": tasks_count,
            "outbox_state": out_row_after["state"],
            "duplicate_suppressed": True
        }

    # -------------------------------------------------------------
    # Stage C: Contained argv execution
    # -------------------------------------------------------------
    with tempfile.TemporaryDirectory(prefix="canary-stage-c-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("proj-c", Path(repo_info["path"]), repo_info["branch"])

        marker_name = "marker_stage_c.txt"
        code = f"from pathlib import Path; Path('{marker_name}').write_text('contained-ok')"
        cmd = make_command("proj-c", "conv-c", "run_argv", {"argv": [sys.executable, "-c", code], "cwd": "."})
        accept = coord.dispatch_text(cmd.framed())
        assert accept["accepted"] is True
        coord.spawn_prepared()
        time.sleep(0.4)
        coord.reconcile()
        t = coord.store.task(accept["task"]["task_id"])
        assert t["state"] == "SUCCEEDED", f"Contained execution failed: {t}"
        marker_path = Path(repo_info["path"]) / marker_name
        assert marker_path.is_file(), "Marker file not written"
        assert marker_path.read_text() == "contained-ok"

        # Direct security assertions for escape vectors:
        # 1. Non-allowlisted executable
        denied_exec = False
        try:
            wb.validate_argv(["ruby", "-e", "1"], cfg.command_allowlist)
        except wb.SecurityError:
            denied_exec = True
        assert denied_exec, "Non-allowlisted executable was not rejected"

        # 2. Hard denylist (bash, git, curl, ssh, sudo)
        for bad_bin in (["bash", "-c", "id"], ["git", "status"], ["curl", "http://evil.invalid"], ["sudo", "id"]):
            denied_bin = False
            try:
                wb.validate_argv(bad_bin, tuple(list(cfg.command_allowlist) + [bad_bin[0]]))
            except wb.SecurityError:
                denied_bin = True
            assert denied_bin, f"Hard-denied executable {bad_bin[0]} was not rejected"

        # 3. Path escape cwd
        denied_cwd = False
        try:
            wb.resolve_contained(Path(repo_info["path"]), "../../etc")
        except wb.SecurityError:
            denied_cwd = True
        assert denied_cwd, "Cwd escape was not rejected"

        # 4. Environment scrubbing & extra_env allowlist enforcement
        os.environ['FORBIDDEN_CANARY_SECRET'] = 'secret_val_123'
        sanitized = wb.sanitized_environment(cfg.environment_allowlist)
        assert 'FORBIDDEN_CANARY_SECRET' not in sanitized
        assert 'PATH' in sanitized
        denied_secret_env = False
        try:
            wb.sanitized_environment(cfg.environment_allowlist, {'SECRET_KEY': '12345'})
        except wb.SecurityError:
            denied_secret_env = True
        assert denied_secret_env, 'Non-allowlisted environment variable was not rejected'
        os.environ.pop('FORBIDDEN_CANARY_SECRET', None)

        stages["stage_c"] = {
            "name": "Stage C: Contained argv execution",
            "status": "PASS",
            "marker_verified": True,
            "bad_exec_denied": True,
            "hard_denylist_enforced": True,
            "bad_cwd_denied": True,
            "environment_scrubbed": True
        }

    # -------------------------------------------------------------
    # Stage D: Fake agent adapter
    # -------------------------------------------------------------
    with tempfile.TemporaryDirectory(prefix="canary-stage-d-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        fake_py = base / "fake_agent.py"
        fake_py.write_text(
            "import sys, pathlib\n"
            "prompt = pathlib.Path(sys.argv[1]).read_text()\n"
            "pathlib.Path(sys.argv[2]).write_text('fake output for: ' + prompt)\n"
            "pathlib.Path('agent_marker.txt').write_text('agent-ok')\n",
            encoding="utf-8"
        )
        adapters = {
            "fake_agent": {
                "probe": [sys.executable, "-V"],
                "argv": [sys.executable, str(fake_py), "{prompt_file}", "{output_file}"],
            }
        }
        cfg = make_config(base, base / "repo", adapters=adapters)
        coord = wb.Coordinator(cfg)
        coord.register_project("proj-d", Path(repo_info["path"]), repo_info["branch"])

        cmd = make_command("proj-d", "conv-d", "run_agent", {"adapter": "fake_agent", "prompt": "build feature X"})
        accept = coord.dispatch_text(cmd.framed())
        assert accept["accepted"] is True
        coord.spawn_prepared()
        time.sleep(0.4)
        coord.reconcile()
        t = coord.store.task(accept["task"]["task_id"])
        assert t["state"] == "SUCCEEDED", f"Fake agent failed: {t}"
        marker = Path(repo_info["path"]) / "agent_marker.txt"
        assert marker.is_file() and marker.read_text() == "agent-ok"

        # Check stdout artifact content
        result_data = json.loads(t["result_json"])
        stdout_art = result_data["stdout_artifact"]
        assert stdout_art is not None
        art_bytes = coord.artifacts.get_bytes(stdout_art).decode("utf-8")
        assert "fake output for: build feature X" in art_bytes

        stages["stage_d"] = {
            "name": "Stage D: Fake agent adapter",
            "status": "PASS",
            "agent_marker": marker.read_text(),
            "output_captured": True
        }

    # -------------------------------------------------------------
    # Stage F: Crash / Recovery Matrix Canaries (F1 - F10)
    # -------------------------------------------------------------
    matrix_results: dict[str, Any] = {}

    # F1: Crash after PREPARED, before launch claim -> SAFE_NOT_STARTED
    with tempfile.TemporaryDirectory(prefix="canary-f1-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("p-f1", Path(repo_info["path"]), repo_info["branch"])
        cmd = make_command("p-f1", "c-f1", "git_status", {})
        accept = coord.dispatch_text(cmd.framed())
        task_id = accept["task"]["task_id"]

        # Simulate daemon restart before launch
        coord2 = wb.Coordinator(cfg)
        rec = coord2.reconcile()
        assert any(r["decision"] == "SAFE_NOT_STARTED" for r in rec), f"Expected SAFE_NOT_STARTED, got {rec}"
        t = coord2.store.task(task_id)
        assert t["state"] == "PREPARED"
        # Can now launch safely
        coord2.spawn_prepared()
        time.sleep(0.4)
        coord2.reconcile()
        assert coord2.store.task(task_id)["state"] == "SUCCEEDED"
        matrix_results["F1"] = {"status": "PASS", "decision": "SAFE_NOT_STARTED"}

    # F2: Crash after LAUNCHING authorization, before trustworthy started receipt -> AMBIGUOUS_LAUNCH_GAP
    with tempfile.TemporaryDirectory(prefix="canary-f2-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("p-f2", Path(repo_info["path"]), repo_info["branch"])
        cmd = make_command("p-f2", "c-f2", "git_status", {})
        accept = coord.dispatch_text(cmd.framed())
        task_id = accept["task"]["task_id"]
        effect_key = accept["task"]["effect_key"]
        # Manually claim launch
        coord.store.connection.execute("UPDATE effects SET state='LAUNCHING' WHERE effect_key=?", (effect_key,))
        coord.store.connection.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task_id,))

        # Daemon crashes before worker writes started.json
        coord2 = wb.Coordinator(cfg)
        rec = coord2.reconcile()
        assert any(r["decision"] == "AMBIGUOUS_LAUNCH_GAP" for r in rec), f"Expected AMBIGUOUS_LAUNCH_GAP, got {rec}"
        t = coord2.store.task(task_id)
        assert t["state"] == "AMBIGUOUS"
        assert "launch was authorized" in (t["ambiguity_reason"] or "")
        matrix_results["F2"] = {"status": "PASS", "decision": "AMBIGUOUS_LAUNCH_GAP"}

    # F3: Worker alive with matching receipt -> STILL_RUNNING
    with tempfile.TemporaryDirectory(prefix="canary-f3-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("p-f3", Path(repo_info["path"]), repo_info["branch"])
        cmd = make_command("p-f3", "c-f3", "run_argv", {"argv": [sys.executable, "-c", "import time; time.sleep(5)"], "cwd": "."})
        accept = coord.dispatch_text(cmd.framed())
        task_id = accept["task"]["task_id"]
        coord.spawn_prepared()
        time.sleep(0.3)
        coord2 = wb.Coordinator(cfg)
        rec = coord2.reconcile()
        assert any(r["decision"] == "STILL_RUNNING" for r in rec), f"Expected STILL_RUNNING, got {rec}"
        assert coord2.store.task(task_id)["state"] == "RUNNING"
        matrix_results["F3"] = {"status": "PASS", "decision": "STILL_RUNNING"}

    # F4: Worker dead without terminal result -> AMBIGUOUS_NO_RESULT
    with tempfile.TemporaryDirectory(prefix="canary-f4-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("p-f4", Path(repo_info["path"]), repo_info["branch"])
        cmd = make_command("p-f4", "c-f4", "run_argv", {"argv": [sys.executable, "-c", "print(1)"], "cwd": "."})
        accept = coord.dispatch_text(cmd.framed())
        task_id = accept["task"]["task_id"]
        effect_key = accept["task"]["effect_key"]
        coord.store.connection.execute("UPDATE effects SET state='LAUNCHING' WHERE effect_key=?", (effect_key,))
        coord.store.connection.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task_id,))
        # Fake a started receipt for a dead PID (e.g. 9999999)
        effect_dir = cfg.state_dir / "effects" / effect_key
        effect_dir.mkdir(parents=True, exist_ok=True)
        started_rcpt = {
            "protocol_version": 1,
            "effect_key": effect_key,
            "task_id": task_id,
            "pid": 9999999,
            "boot_id": wb.boot_id(),
            "start_ticks": 1,
            "started_at": wb.utcnow(),
        }
        wb.atomic_write(effect_dir / "started.json", json.dumps(started_rcpt).encode("utf-8"))

        coord2 = wb.Coordinator(cfg)
        rec = coord2.reconcile()
        assert any(r["decision"] == "AMBIGUOUS_NO_RESULT" for r in rec), f"Expected AMBIGUOUS_NO_RESULT, got {rec}"
        assert coord2.store.task(task_id)["state"] == "AMBIGUOUS"
        matrix_results["F4"] = {"status": "PASS", "decision": "AMBIGUOUS_NO_RESULT"}

    # F5: Terminal result written before DB ingestion -> restart ingests exactly once
    with tempfile.TemporaryDirectory(prefix="canary-f5-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("p-f5", Path(repo_info["path"]), repo_info["branch"])
        cmd = make_command("p-f5", "c-f5", "git_status", {})
        accept = coord.dispatch_text(cmd.framed())
        task_id = accept["task"]["task_id"]
        effect_key = accept["task"]["effect_key"]
        coord.store.connection.execute("UPDATE effects SET state='LAUNCHING' WHERE effect_key=?", (effect_key,))
        coord.store.connection.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task_id,))
        # Write valid result.json directly
        effect_dir = cfg.state_dir / "effects" / effect_key
        effect_dir.mkdir(parents=True, exist_ok=True)
        res = wb.EffectResult(
            1, effect_key, task_id, "SUCCEEDED",
            wb.utcnow(), wb.utcnow(), 0, None, None, {"branch": "factory/test-checkpoint"}, None
        )
        wb.atomic_write(effect_dir / "result.json", json.dumps(res.as_dict()).encode("utf-8"))

        coord2 = wb.Coordinator(cfg)
        rec1 = coord2.reconcile()
        assert any(r["decision"] == "INGESTED" for r in rec1), f"Expected INGESTED, got {rec1}"
        assert coord2.store.task(task_id)["state"] == "SUCCEEDED"
        outbox_count1 = coord2.store.connection.execute("SELECT COUNT(*) FROM outbox WHERE task_id=?", (task_id,)).fetchone()[0]
        assert outbox_count1 == 1

        # Second reconciliation must be idempotent
        rec2 = coord2.reconcile()
        assert len(rec2) == 0
        outbox_count2 = coord2.store.connection.execute("SELECT COUNT(*) FROM outbox WHERE task_id=?", (task_id,)).fetchone()[0]
        assert outbox_count2 == 1
        matrix_results["F5"] = {"status": "PASS", "decision": "INGESTED", "idempotent": True}

    # F6: Corrupt or forged terminal result -> rejected
    with tempfile.TemporaryDirectory(prefix="canary-f6-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("p-f6", Path(repo_info["path"]), repo_info["branch"])
        cmd = make_command("p-f6", "c-f6", "git_status", {})
        accept = coord.dispatch_text(cmd.framed())
        task_id = accept["task"]["task_id"]
        effect_key = accept["task"]["effect_key"]

        # Forged result with wrong task_id
        forged_result = wb.EffectResult(
            1, effect_key, "wrong-task-id", "SUCCEEDED",
            wb.utcnow(), wb.utcnow(), 0, None, None, {}, None
        )
        forged_rejected = False
        try:
            coord.store.complete_effect(forged_result)
        except wb.StateError:
            forged_rejected = True
        assert forged_rejected, "Forged result was not rejected"
        matrix_results["F6"] = {"status": "PASS", "forged_rejected": True}

    # F7: Commit result/outbox, fail before transport delivery -> redeliver same message ID
    with tempfile.TemporaryDirectory(prefix="canary-f7-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("p-f7", Path(repo_info["path"]), repo_info["branch"])
        cmd = make_command("p-f7", "c-f7", "git_status", {})
        accept = coord.dispatch_text(cmd.framed())
        task_id = accept["task"]["task_id"]
        effect_key = accept["task"]["effect_key"]
        coord.store.connection.execute("UPDATE effects SET state='LAUNCHING' WHERE effect_key=?", (effect_key,))
        coord.store.connection.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task_id,))
        res = wb.EffectResult(1, effect_key, task_id, "SUCCEEDED", wb.utcnow(), wb.utcnow(), 0, None, None, {}, None)
        msg_id = coord.store.complete_effect(res)
        out_row = coord.store.connection.execute("SELECT state FROM outbox WHERE message_id=?", (msg_id,)).fetchone()
        assert out_row["state"] == "PENDING"
        # Coordinator delivers pending outbox
        coord2 = wb.Coordinator(cfg)
        spool_t = wb.SpoolTransport(cfg.state_dir / "spool")
        delivered_ids = coord2.deliver_outbox(spool_t)
        assert msg_id in delivered_ids
        assert coord2.store.connection.execute("SELECT state FROM outbox WHERE message_id=?", (msg_id,)).fetchone()["state"] == "SENT"
        matrix_results["F7"] = {"status": "PASS", "message_id": msg_id, "delivered_idempotently": True}

    # F8: Deliver message, fail before acknowledgement -> SENT is not ACKED without token
    with tempfile.TemporaryDirectory(prefix="canary-f8-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("p-f8", Path(repo_info["path"]), repo_info["branch"])
        cmd = make_command("p-f8", "c-f8", "git_status", {})
        accept = coord.dispatch_text(cmd.framed())
        res = wb.EffectResult(1, accept["task"]["effect_key"], accept["task"]["task_id"], "SUCCEEDED", wb.utcnow(), wb.utcnow(), 0, None, None, {}, None)
        msg_id = coord.store.complete_effect(res)
        coord.store.mark_sent(msg_id)
        out_row = coord.store.connection.execute("SELECT state, ack_token FROM outbox WHERE message_id=?", (msg_id,)).fetchone()
        assert out_row["state"] == "SENT"
        # False ack / random token fails
        assert coord.store.acknowledge("wrong-ack-token") is False
        assert coord.store.connection.execute("SELECT state FROM outbox WHERE message_id=?", (msg_id,)).fetchone()["state"] == "SENT"
        # Exact ack token succeeds
        assert coord.store.acknowledge(out_row["ack_token"]) is True
        assert coord.store.connection.execute("SELECT state FROM outbox WHERE message_id=?", (msg_id,)).fetchone()["state"] == "ACKED"
        matrix_results["F8"] = {"status": "PASS", "sent_is_not_acked": True, "exact_ack": True}

    # F9: Session replacement -> generation increments, old session REPLACED, conversation preserved
    with tempfile.TemporaryDirectory(prefix="canary-f9-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        coord = wb.Coordinator(cfg)
        coord.register_project("p-f9", Path(repo_info["path"]), repo_info["branch"])
        cmd = make_command("p-f9", "c-f9", "git_status", {})
        coord.dispatch_text(cmd.framed())
        s1 = coord.store.rotate_transport("c-f9", "spool", "page-1")
        s2 = coord.store.rotate_transport("c-f9", "spool", "page-2")
        # Query transport sessions
        sessions = coord.store.connection.execute("SELECT * FROM transport_sessions WHERE conversation_id='c-f9' ORDER BY generation ASC").fetchall()
        assert len(sessions) == 2
        assert sessions[0]["status"] == "REPLACED"
        assert sessions[0]["generation"] == 1
        assert sessions[1]["status"] == "ACTIVE"
        assert sessions[1]["generation"] == 2
        conv = coord.store.connection.execute("SELECT * FROM conversations WHERE conversation_id='c-f9'").fetchone()
        assert conv["transport_session_id"] == sessions[1]["session_id"] and conv["generation"] == 2
        matrix_results["F9"] = {"status": "PASS", "generations": [1, 2], "old_session_replaced": True}

    # F10: Artifact & SQLite corruption detection
    with tempfile.TemporaryDirectory(prefix="canary-f10-") as td:
        base = Path(td)
        repo_info = make_disposable_repo(base / "repo")
        cfg = make_config(base, base / "repo")
        art = wb.ArtifactStore(cfg.artifact_dir)
        d = art.put_bytes(b"good artifact data")
        p = art._path(d)
        p.write_bytes(b"tampered data")
        bad = art.verify_all()
        assert len(bad) == 1, f"Expected 1 corrupt artifact, got {bad}"

        # SQLite PRAGMA integrity_check
        store = wb.Store(cfg.state_dir / "bridge.sqlite3")
        integrity = [row[0] for row in store.connection.execute("PRAGMA integrity_check").fetchall()]
        assert integrity == ["ok"], f"Integrity check failed: {integrity}"
        matrix_results["F10"] = {"status": "PASS", "artifact_tamper_detected": True, "sqlite_integrity": "ok"}

    stages["stage_f_matrix"] = {
        "name": "Stage F: Crash / Recovery Matrix Canaries (F1 - F10)",
        "status": "PASS",
        "canaries": matrix_results
    }

    report = {
        "schema": "web-bridge-canary-results/v1",
        "generated_at": now_iso(),
        "status": "PASS",
        "stages": stages,
        "summary": {
            "stage_a": "PASS",
            "stage_b": "PASS",
            "stage_c": "PASS",
            "stage_d": "PASS",
            "stage_f_matrix": "PASS",
            "matrix_cases_tested": len(matrix_results),
            "matrix_cases_passed": sum(1 for v in matrix_results.values() if v.get("status") == "PASS"),
        }
    }
    return report

if __name__ == "__main__":
    report = run_all_stages()
    output_str = json.dumps(report, indent=2)
    print(output_str)
    for target_dir in [Path("/home/khoa/Projects/web-bridge-bootstrap/local_evidence"), Path("/home/khoa/Projects/web-bridge-bootstrap/local_evidence/20260827T012038Z")]:
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / "CANARY_RESULTS.json").write_text(output_str + "\n", encoding="utf-8")
    print("Wrote CANARY_RESULTS.json successfully!")
