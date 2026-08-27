from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import web_bridge as wb


UTC = dt.timezone.utc


def git(root: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(root), *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr}")
    return proc.stdout.strip()


def init_git(root: Path, branch: str = "factory/test") -> None:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init")
    git(root, "config", "user.email", "factory@example.invalid")
    git(root, "config", "user.name", "Factory Test")
    (root / "README.md").write_text("seed\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-m", "seed")
    git(root, "checkout", "-b", branch)


def config_for(base: Path, project_root: Path, *, adapters: dict | None = None) -> wb.BridgeConfig:
    state = base / "state"
    return wb.BridgeConfig(
        state_dir=state,
        artifact_dir=state / "artifacts",
        allowed_project_roots=(project_root.resolve(),),
        command_allowlist=(Path(sys.executable).name, "python3", "python", "pytest", "make", "node", "npm"),
        environment_allowlist=("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PYTHONUNBUFFERED"),
        protected_branches=("main", "master"),
        effect_timeout_seconds=30,
        agent_adapters=adapters or {},
        web={"transport": "spool", "dry_run": True},
    )


def command(
    *,
    command_id: str = "cmd-1",
    project_id: str = "project-1",
    conversation_id: str = "conversation-1",
    action: str = "run_argv",
    payload: dict | None = None,
    idempotency_key: str = "idem-1",
    issued: dt.datetime | None = None,
    deadline: dt.datetime | None = None,
    preconditions: dict | None = None,
    source: dict | None = None,
) -> wb.CommandEnvelope:
    issued = issued or dt.datetime.now(UTC)
    deadline = deadline or issued + dt.timedelta(hours=1)
    return wb.CommandEnvelope.from_object(
        {
            "protocol_version": 1,
            "command_id": command_id,
            "project_id": project_id,
            "conversation_id": conversation_id,
            "action": action,
            "payload": payload or {"argv": [Path(sys.executable).name, "-c", "print('ok')"]},
            "idempotency_key": idempotency_key,
            "issued_at": issued.isoformat().replace("+00:00", "Z"),
            "deadline": deadline.isoformat().replace("+00:00", "Z"),
            "preconditions": preconditions or {},
            "source": source if source is not None else {"provider": "test", "message_id": command_id},
        }
    )


def control_frame(
    *,
    conversation_id: str = "conversation-1",
    ack_token: str | None = None,
    embedded_command: wb.CommandEnvelope | None = None,
) -> str:
    body = {
        "protocol_version": 1,
        "conversation_id": conversation_id,
        "ack_token": ack_token,
        "command": embedded_command.as_dict() if embedded_command is not None else None,
    }
    return wb.CONTROL_BEGIN + "\n" + wb.canonical_json(body) + "\n" + wb.CONTROL_END


def playwright_profile() -> dict[str, object]:
    return {
        "transport": "playwright",
        "dry_run": False,
        "cdp_endpoint": "http://127.0.0.1:9222",
        "conversation_url": "https://chatgpt.com/c/canary",
        "conversation_selector": "main#main:visible",
        "inbound_message_selector": "assistant-message",
        "inbound_identity_selector": "assistant-identity",
        "inbound_content_selector": "assistant-content",
        "inbound_disclosure_selector": "assistant-disclosure",
        "outbound_message_selector": "user-message",
        "outbound_identity_selector": "user-identity",
        "outbound_content_selector": "user-content",
        "logical_conversation_id": "conversation-1",
        "composer_selector": "composer",
        "send_selector": "send",
        "selector_timeout_ms": 1000,
    }


class ContractTests(unittest.TestCase):
    def test_valid_single_frame_round_trip(self) -> None:
        original = command()
        parsed = wb.CommandEnvelope.parse_frame(original.framed())
        self.assertEqual(parsed.as_dict(), original.as_dict())

    def test_arbitrary_prose_is_inert(self) -> None:
        with self.assertRaises(wb.ContractError):
            wb.CommandEnvelope.parse_frame("please run pytest")
        with self.assertRaises(wb.ContractError):
            wb.CommandEnvelope.parse_frame("prefix\n" + command().framed())

    def test_multiple_or_nested_frames_are_rejected(self) -> None:
        frame = command().framed()
        with self.assertRaises(wb.ContractError):
            wb.CommandEnvelope.parse_frame(frame + "\n" + frame)
        with self.assertRaises(wb.ContractError):
            wb.extract_single_frame(
                wb.COMMAND_BEGIN + "\n" + wb.COMMAND_BEGIN + "{}" + wb.COMMAND_END,
                wb.COMMAND_BEGIN,
                wb.COMMAND_END,
            )

    def test_duplicate_json_keys_are_rejected(self) -> None:
        body = command().as_dict()
        text = wb.COMMAND_BEGIN + '\n{"protocol_version":1,"protocol_version":1}\n' + wb.COMMAND_END
        with self.assertRaises(wb.ContractError):
            wb.CommandEnvelope.parse_frame(text)
        self.assertEqual(body["protocol_version"], 1)

    def test_non_finite_numbers_and_unknown_fields_are_rejected(self) -> None:
        with self.assertRaises(wb.ContractError):
            wb.strict_json_loads('{"x":NaN}')
        obj = command().as_dict()
        obj["surprise"] = True
        with self.assertRaises(wb.ContractError):
            wb.CommandEnvelope.from_object(obj)

    def test_deadline_must_be_future_and_after_issue(self) -> None:
        now = dt.datetime.now(UTC)
        with self.assertRaises(wb.ContractError):
            command(issued=now, deadline=now)
        expired = command(issued=now - dt.timedelta(hours=2), deadline=now - dt.timedelta(hours=1))
        with self.assertRaises(wb.ContractError):
            expired.assert_not_expired(now)

    def test_semantic_digest_ignores_command_and_message_retry_metadata(self) -> None:
        a = command(
            command_id="cmd-a",
            idempotency_key="same",
            source={"provider": "chatgpt", "message_id": "message-a", "authority_scope": "team-a"},
        )
        retry = command(
            command_id="cmd-b",
            idempotency_key="same",
            issued=dt.datetime.now(UTC) + dt.timedelta(seconds=1),
            source={"provider": "chatgpt", "message_id": "message-b", "authority_scope": "team-a"},
        )
        self.assertEqual(a.semantic_digest, retry.semantic_digest)

    def test_semantic_digest_preserves_provider_and_source_authority(self) -> None:
        a = command(
            command_id="cmd-a",
            idempotency_key="same",
            source={"provider": "chatgpt", "message_id": "message-a", "authority_scope": "team-a"},
        )
        different_provider = command(
            command_id="cmd-c",
            idempotency_key="same",
            source={"provider": "other-provider", "message_id": "message-c", "authority_scope": "team-a"},
        )
        different_authority_scope = command(
            command_id="cmd-d",
            idempotency_key="same",
            source={"provider": "chatgpt", "message_id": "message-d", "authority_scope": "team-b"},
        )
        self.assertNotEqual(a.semantic_digest, different_provider.semantic_digest)
        self.assertNotEqual(a.semantic_digest, different_authority_scope.semantic_digest)

    def test_semantic_digest_preserves_payload_and_idempotency_intent(self) -> None:
        a = command(
            command_id="cmd-a",
            idempotency_key="same",
            source={"provider": "chatgpt", "message_id": "message-a"},
        )
        different_payload = command(
            command_id="cmd-e",
            idempotency_key="same",
            payload={"argv": [Path(sys.executable).name, "-c", "print('different')"]},
            source={"provider": "chatgpt", "message_id": "message-e"},
        )
        different_idempotency_intent = command(
            command_id="cmd-f",
            idempotency_key="different",
            source={"provider": "chatgpt", "message_id": "message-f"},
        )
        self.assertNotEqual(a.semantic_digest, different_payload.semantic_digest)
        self.assertNotEqual(a.semantic_digest, different_idempotency_intent.semantic_digest)

    def test_runtime_schema_action_parity(self) -> None:
        schema_actions = set(wb.command_schema()["properties"]["action"]["enum"])
        self.assertEqual(schema_actions, wb.ALLOWED_ACTIONS)
        self.assertEqual(wb.effect_result_schema()["properties"]["status"]["enum"], ["SUCCEEDED", "FAILED", "CANCELLED"])
        self.assertFalse(wb.supervisor_control_schema()["additionalProperties"])
        self.assertNotIn("web_output_max_bytes", wb.effect_request_schema()["required"])
        self.assertNotIn("web_stdout", wb.effect_result_schema()["required"])

    def test_output_ceiling_and_launch_grace_are_configurable_and_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "config.toml"
            path.write_text(
                "[bridge]\n"
                "web_output_max_bytes = 5\n"
                "launch_receipt_grace_seconds = 7.5\n",
                encoding="utf-8",
            )
            cfg = wb.BridgeConfig.from_toml(path)
            self.assertEqual(cfg.web_output_max_bytes, 5)
            self.assertEqual(cfg.launch_receipt_grace_seconds, 7.5)
            path.write_text("[bridge]\nweb_output_max_bytes = 0\n", encoding="utf-8")
            with self.assertRaises(wb.ContractError):
                wb.BridgeConfig.from_toml(path)


class SupervisorControlTests(unittest.TestCase):
    def snapshot(
        self,
        text: str,
        *,
        author_role: str = "assistant",
        provider_message_id: str | None = "assistant-message-1",
        page_matches: int = 1,
        conversation_matches: int = 1,
        message_matches: int = 1,
        identity_matches: int = 1,
        content_matches: int = 1,
    ) -> wb.InboundBrowserSnapshot:
        return wb.InboundBrowserSnapshot(
            page_match_count=page_matches,
            conversation_match_count=conversation_matches,
            message_match_count=message_matches,
            identity_match_count=identity_matches,
            content_match_count=content_matches,
            text=text,
            provider_message_id=provider_message_id,
            author_role=author_role,
        )

    def bounded(self, text: str, **kwargs: object) -> list[wb.TransportControl]:
        return wb.bounded_inbound_controls(
            self.snapshot(text, **kwargs), logical_conversation_id="conversation-1"
        )

    def web_command(self, **kwargs: object) -> wb.CommandEnvelope:
        defaults = {
            "action": "git_status",
            "payload": {},
            "source": {"provider": "chatgpt", "message_id": "browser-retry-only"},
        }
        defaults.update(kwargs)
        return command(**defaults)

    def test_assistant_control_is_accepted_and_provider_identity_is_rebound(self) -> None:
        observed = self.bounded(control_frame(embedded_command=self.web_command()))
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0].author_role, "assistant")
        parsed = wb.CommandEnvelope.parse_frame(observed[0].command_text)
        self.assertEqual(parsed.source["provider"], "chatgpt")
        self.assertEqual(parsed.source["message_id"], "chatgpt:assistant-message-1")

    def test_user_authored_command_is_not_supervisor_inbound(self) -> None:
        frame = control_frame(embedded_command=self.web_command())
        with self.assertRaises(wb.SecurityError):
            self.bounded(frame, author_role="user")

    def test_prose_and_legacy_command_without_control_frame_are_inert(self) -> None:
        self.assertEqual(self.bounded("ordinary assistant prose"), [])
        self.assertEqual(self.bounded(self.web_command().framed()), [])

    def test_prose_wrapped_multiple_and_nested_controls_are_rejected(self) -> None:
        frame = control_frame(embedded_command=self.web_command())
        for invalid in (
            "prefix\n" + frame,
            frame + "\n" + frame,
            wb.CONTROL_BEGIN + "\n" + frame + "\n" + wb.CONTROL_END,
        ):
            with self.subTest(invalid=invalid[:40]), self.assertRaises(wb.ContractError):
                self.bounded(invalid)

    def test_duplicate_keys_wrong_conversation_and_wrong_provider_are_rejected(self) -> None:
        duplicate = (
            wb.CONTROL_BEGIN
            + '\n{"protocol_version":1,"protocol_version":1,"conversation_id":"conversation-1",'
            '"ack_token":"ack-1","command":null}\n'
            + wb.CONTROL_END
        )
        with self.assertRaises(wb.ContractError):
            self.bounded(duplicate)
        with self.assertRaises(wb.ContractError):
            self.bounded(control_frame(conversation_id="conversation-other", ack_token="ack-1"))
        wrong_provider = command(
            action="git_status", payload={},
            source={"provider": "other", "message_id": "placeholder"},
        )
        with self.assertRaises(wb.ContractError):
            self.bounded(control_frame(embedded_command=wrong_provider))

    def test_control_requires_ack_or_command_and_rejects_unknown_fields(self) -> None:
        with self.assertRaises(wb.ContractError):
            self.bounded(control_frame())
        body = {
            "protocol_version": 1,
            "conversation_id": "conversation-1",
            "ack_token": "ack-1",
            "command": None,
            "extra": True,
        }
        frame = wb.CONTROL_BEGIN + "\n" + wb.canonical_json(body) + "\n" + wb.CONTROL_END
        with self.assertRaises(wb.ContractError):
            self.bounded(frame)


class SecurityTests(unittest.TestCase):
    def test_shell_git_network_and_unlisted_exec_are_denied(self) -> None:
        allow = ("python3",)
        for argv in (["bash", "-c", "id"], ["git", "status"], ["curl", "https://example.invalid"], ["ruby", "-e", "1"]):
            with self.subTest(argv=argv), self.assertRaises(wb.SecurityError):
                wb.validate_argv(list(argv), allow)
        self.assertEqual(wb.validate_argv(["python3", "-V"], allow)[0], "python3")

    def test_path_escape_and_symlink_component_are_denied(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            root.mkdir()
            outside = Path(td) / "outside"
            outside.mkdir()
            with self.assertRaises(wb.SecurityError):
                wb.resolve_contained(root, "../outside", must_exist=True)
            link = root / "link"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError:
                self.skipTest("symlink creation unavailable")
            with self.assertRaises(wb.SecurityError):
                wb.resolve_contained(root, "link", must_exist=True)

    def test_environment_allowlist_and_secret_scrubbing(self) -> None:
        old = dict(os.environ)
        try:
            os.environ["VISIBLE"] = "yes"
            os.environ["GITHUB_TOKEN"] = "never-forward"
            env = wb.sanitized_environment(("VISIBLE", "GITHUB_TOKEN", "PATH"))
            self.assertEqual(env["VISIBLE"], "yes")
            self.assertNotIn("GITHUB_TOKEN", env)
            with self.assertRaises(wb.SecurityError):
                wb.sanitized_environment(("PATH",), {"NOT_ALLOWED": "x"})
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_protected_and_wrong_git_branch_are_denied(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "repo"
            init_git(root)
            adapter = wb.GitAdapter(root)
            adapter.assert_checkpoint_branch("factory/test", ("main", "master"))
            with self.assertRaises(wb.SecurityError):
                adapter.assert_checkpoint_branch("different", ("main", "master"))
            git(root, "checkout", "-b", "main")
            with self.assertRaises(wb.SecurityError):
                adapter.assert_checkpoint_branch("main", ("main", "master"))


class StoreAndRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "project"
        self.root.mkdir()
        self.store = wb.Store(self.base / "bridge.sqlite3")
        self.store.register_project("project-1", self.root, "factory/test", ("main", "master"))
        self.effects = self.base / "effects"

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def accept(self, **kwargs):
        return self.store.accept(command(**kwargs), self.effects)

    def test_migration_is_idempotent_and_wal_enabled(self) -> None:
        self.store.migrate()
        self.store.migrate()
        mode = self.store.connection.execute("PRAGMA journal_mode").fetchone()[0]
        version = self.store.connection.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]
        self.assertEqual(mode.lower(), "wal")
        self.assertEqual(version, str(wb.Store.SCHEMA_VERSION))

    def test_durable_idempotency_and_semantic_deduplication(self) -> None:
        first = self.accept()
        duplicate_key = self.accept(command_id="cmd-2")
        self.assertTrue(first["accepted"])
        self.assertTrue(duplicate_key["duplicate"])
        self.store.transition(first["task"]["task_id"], "CANCELLED")
        semantic = self.accept(command_id="cmd-3", idempotency_key="idem-3")
        self.assertTrue(semantic["accepted"])
        self.store.transition(semantic["task"]["task_id"], "CANCELLED")
        same_semantic = self.store.accept(
            command(command_id="cmd-4", idempotency_key="idem-3"), self.effects
        )
        self.assertTrue(same_semantic["duplicate"])

    def test_one_active_task_capacity_is_enforced(self) -> None:
        first = self.accept()
        with self.assertRaises(wb.CapacityError):
            self.accept(command_id="cmd-2", idempotency_key="idem-2", action="git_status", payload={})
        self.store.transition(first["task"]["task_id"], "CANCELLED")
        second = self.accept(command_id="cmd-2", idempotency_key="idem-2", action="git_status", payload={})
        self.assertTrue(second["accepted"])

    def test_terminal_result_and_outbox_are_atomic_and_idempotent(self) -> None:
        task = self.accept()["task"]
        result = wb.EffectResult(
            1, task["effect_key"], task["task_id"], "SUCCEEDED",
            wb.utcnow(), wb.utcnow(), 0, None, None, {"answer": 42}, None,
        )
        self.assertNotIn("SUCCEEDED", wb.TRANSITIONS["PREPARED"])
        with self.assertRaises(wb.StateError):
            self.store.complete_effect(result)
        with self.store.transaction() as tx:
            effect_claimed = tx.execute(
                "UPDATE effects SET state='LAUNCHING' WHERE effect_key=? AND state='PREPARED'",
                (task["effect_key"],),
            ).rowcount
            task_claimed = tx.execute(
                "UPDATE tasks SET state='RUNNING' WHERE task_id=? AND state='PREPARED'",
                (task["task_id"],),
            ).rowcount
        self.assertEqual(effect_claimed, 1)
        self.assertEqual(task_claimed, 1)
        self.assertIn("SUCCEEDED", wb.TRANSITIONS["RUNNING"])
        message = self.store.complete_effect(result)
        self.assertEqual(self.store.task(task["task_id"])["state"], "SUCCEEDED")
        row = self.store.connection.execute("SELECT * FROM outbox WHERE message_id=?", (message,)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(message, self.store.complete_effect(result))
        conflicting = wb.EffectResult(
            1, task["effect_key"], task["task_id"], "SUCCEEDED",
            result.started_at, result.finished_at, 0, None, None, {"answer": 43}, None,
        )
        with self.assertRaises(wb.StateError):
            self.store.complete_effect(conflicting)

    def test_sent_is_not_acked_and_ack_is_idempotent(self) -> None:
        task = self.accept()["task"]
        result = wb.EffectResult(1, task["effect_key"], task["task_id"], "FAILED", wb.utcnow(), wb.utcnow(), 7, None, None, {}, {"code": "X"})
        message = self.store.complete_effect(result)
        row = self.store.connection.execute("SELECT ack_token FROM outbox WHERE message_id=?", (message,)).fetchone()
        self.store.mark_sent(message)
        state = self.store.connection.execute("SELECT state FROM outbox WHERE message_id=?", (message,)).fetchone()[0]
        self.assertEqual(state, "SENT")
        self.assertTrue(self.store.acknowledge(row["ack_token"], "conversation-1"))
        self.assertTrue(self.store.acknowledge(row["ack_token"], "conversation-1"))
        state = self.store.connection.execute("SELECT state FROM outbox WHERE message_id=?", (message,)).fetchone()[0]
        self.assertEqual(state, "ACKED")
        self.assertFalse(self.store.acknowledge("ack-missing", "conversation-1"))

    def test_logical_conversation_survives_transport_rotation(self) -> None:
        task = self.accept()["task"]
        first = self.store.rotate_transport("conversation-1", "spool", "page-a")
        second = self.store.rotate_transport("conversation-1", "playwright", "page-b")
        self.assertNotEqual(first, second)
        conv = self.store.connection.execute("SELECT * FROM conversations WHERE conversation_id='conversation-1'").fetchone()
        self.assertEqual(conv["generation"], 2)
        self.assertEqual(conv["transport_session_id"], second)
        self.assertEqual(self.store.task(task["task_id"])["conversation_id"], "conversation-1")

    def test_prepared_without_receipt_is_safe_not_started(self) -> None:
        task = self.accept()["task"]
        decisions = wb.RecoveryManager(self.store).reconcile()
        self.assertEqual(decisions[0]["decision"], "SAFE_NOT_STARTED")
        self.assertEqual(self.store.task(task["task_id"])["state"], "PREPARED")

    def test_launch_gap_is_ambiguous_and_never_replayed(self) -> None:
        task = self.accept()["task"]
        with self.store.transaction() as tx:
            old = (dt.datetime.now(UTC) - dt.timedelta(seconds=10)).isoformat().replace("+00:00", "Z")
            tx.execute(
                "UPDATE effects SET state='LAUNCHING',updated_at=? WHERE effect_key=?",
                (old, task["effect_key"]),
            )
            tx.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task["task_id"],))
        decisions = wb.RecoveryManager(self.store).reconcile()
        self.assertEqual(decisions[0]["decision"], "AMBIGUOUS_LAUNCH_GAP")
        self.assertEqual(self.store.task(task["task_id"])["state"], "AMBIGUOUS")
        self.assertEqual(self.store.effect(task["effect_key"])["state"], "AMBIGUOUS")
        self.assertEqual(wb.RecoveryManager(self.store).reconcile(), [])

    def test_launch_without_receipt_waits_inside_grace_and_survives_restart(self) -> None:
        task = self.accept()["task"]
        with self.store.transaction() as tx:
            tx.execute("UPDATE effects SET state='LAUNCHING',updated_at=? WHERE effect_key=?", (wb.utcnow(), task["effect_key"]))
            tx.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task["task_id"],))
        first = wb.RecoveryManager(self.store, launch_receipt_grace_seconds=5).reconcile()
        restarted = wb.RecoveryManager(self.store, launch_receipt_grace_seconds=5).reconcile()
        self.assertEqual(first[0]["decision"], "AWAITING_START_RECEIPT")
        self.assertEqual(restarted[0]["decision"], "AWAITING_START_RECEIPT")
        self.assertEqual(self.store.effect(task["effect_key"])["state"], "LAUNCHING")
        self.assertEqual(self.store.task(task["task_id"])["state"], "RUNNING")

    def test_started_receipt_appearing_inside_grace_continues_running(self) -> None:
        task = self.accept()["task"]
        effect = self.store.effect(task["effect_key"])
        with self.store.transaction() as tx:
            tx.execute("UPDATE effects SET state='LAUNCHING',updated_at=? WHERE effect_key=?", (wb.utcnow(), task["effect_key"]))
            tx.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task["task_id"],))
        self.assertEqual(
            wb.RecoveryManager(self.store, launch_receipt_grace_seconds=5).reconcile()[0]["decision"],
            "AWAITING_START_RECEIPT",
        )
        wb.atomic_json(Path(effect["started_path"]), {
            "effect_key": task["effect_key"],
            "task_id": task["task_id"],
            "pid": os.getpid(),
            "boot_id": wb.boot_id(),
            "start_ticks": wb.process_start_ticks(os.getpid()),
            "started_at": wb.utcnow(),
        })
        self.assertEqual(
            wb.RecoveryManager(self.store, launch_receipt_grace_seconds=5).reconcile()[0]["decision"],
            "STILL_RUNNING",
        )
        self.assertEqual(self.store.effect(task["effect_key"])["state"], "RUNNING")

    def test_grace_never_authorizes_duplicate_worker(self) -> None:
        task = self.accept()["task"]
        with self.store.transaction() as tx:
            tx.execute("UPDATE effects SET state='LAUNCHING',updated_at=? WHERE effect_key=?", (wb.utcnow(), task["effect_key"]))
            tx.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task["task_id"],))
        coordinator = object.__new__(wb.Coordinator)
        coordinator.store = self.store
        with mock.patch.object(wb.subprocess, "Popen") as popen:
            self.assertEqual(coordinator.spawn_prepared(limit=1), [])
        popen.assert_not_called()

    def test_dead_started_worker_is_ambiguous(self) -> None:
        task = self.accept()["task"]
        effect = self.store.effect(task["effect_key"])
        started = {
            "effect_key": task["effect_key"], "task_id": task["task_id"],
            "pid": 99999999, "boot_id": wb.boot_id(), "start_ticks": 1,
            "started_at": wb.utcnow(),
        }
        wb.atomic_json(Path(effect["started_path"]), started)
        decisions = wb.RecoveryManager(self.store).reconcile()
        self.assertEqual(decisions[0]["decision"], "AMBIGUOUS_NO_RESULT")
        self.assertEqual(self.store.task(task["task_id"])["state"], "AMBIGUOUS")

    def test_late_matching_result_resolves_ambiguous(self) -> None:
        task = self.accept()["task"]
        self.store.mark_ambiguous(task["effect_key"], "test ambiguity")
        result = wb.EffectResult(1, task["effect_key"], task["task_id"], "SUCCEEDED", wb.utcnow(), wb.utcnow(), 0, None, None, {"recovered": True}, None)
        message = self.store.complete_effect(result)
        self.assertTrue(message.startswith("msg-"))
        self.assertEqual(self.store.task(task["task_id"])["state"], "SUCCEEDED")

    def test_result_identity_mismatch_is_rejected(self) -> None:
        task = self.accept()["task"]
        effect = self.store.effect(task["effect_key"])
        bad = wb.EffectResult(1, task["effect_key"], "task-wrong", "FAILED", wb.utcnow(), wb.utcnow(), 1, None, None, {}, {"code": "bad"})
        wb.atomic_json(Path(effect["result_path"]), bad.as_dict())
        with self.assertRaises(wb.StateError):
            wb.RecoveryManager(self.store).ingest_result_file(effect)

    def test_v3_1_1_effect_request_and_result_remain_recoverable(self) -> None:
        request = wb.EffectRequest(
            1, "effect-old", "task-old", "project-1", "run_agent", {},
            str(self.root), str(self.base / "state"), 30, ["python3"],
            ["PATH"], {}, wb.utcnow(),
        ).as_dict()
        request.pop("web_output_max_bytes")
        parsed_request = wb.EffectRequest.from_dict(request)
        self.assertEqual(parsed_request.web_output_max_bytes, wb.DEFAULT_WEB_OUTPUT_MAX_BYTES)

        task = self.accept(action="run_agent", payload={"adapter": "legacy", "prompt": "marker"})["task"]
        effect = self.store.effect(task["effect_key"])
        with self.store.transaction() as tx:
            tx.execute("UPDATE effects SET state='LAUNCHING' WHERE effect_key=?", (task["effect_key"],))
            tx.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task["task_id"],))
        artifacts = wb.ArtifactStore(Path(effect["result_path"]).parents[2] / "artifacts")
        full_output = "legacy-agent-output-💥"
        stdout_digest = artifacts.put_text(full_output)
        legacy_result = wb.EffectResult(
            1, task["effect_key"], task["task_id"], "SUCCEEDED",
            wb.utcnow(), wb.utcnow(), 0, stdout_digest, None, {}, None,
        ).as_dict()
        for field in (
            "web_stdout", "web_stdout_truncated", "web_stdout_sha256",
            "web_stderr", "web_stderr_truncated", "web_stderr_sha256",
        ):
            legacy_result.pop(field)
        wb.atomic_json(Path(effect["result_path"]), legacy_result)
        message_id = wb.RecoveryManager(self.store).ingest_result_file(effect)
        payload = json.loads(self.store.connection.execute(
            "SELECT payload_json FROM outbox WHERE message_id=?", (message_id,)
        ).fetchone()[0])
        recovered = payload["result"]
        self.assertEqual(recovered["web_stdout"], full_output)
        self.assertFalse(recovered["web_stdout_truncated"])
        self.assertEqual(recovered["stdout_artifact"], stdout_digest)
        self.assertEqual(recovered["web_stdout_sha256"], wb.sha256_bytes(full_output.encode("utf-8")))

    def test_partially_extended_effect_result_is_rejected(self) -> None:
        result = wb.EffectResult(
            1, "effect-1", "task-1", "SUCCEEDED", wb.utcnow(), wb.utcnow(),
            0, None, None, {}, None,
        ).as_dict()
        result.pop("web_stdout")
        with self.assertRaises(wb.ContractError):
            wb.EffectResult.from_dict(result)


class CoordinatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "repo"
        init_git(self.root)
        self.config = config_for(self.base, self.root)
        self.coordinator = wb.Coordinator(self.config)
        self.coordinator.register_project("project-1", self.root, "factory/test")

    def tearDown(self) -> None:
        self.coordinator.close()
        self.tmp.cleanup()

    def observed_control(
        self,
        *,
        ack_token: str | None = None,
        embedded_command: wb.CommandEnvelope | None = None,
        conversation_id: str = "conversation-1",
        provider_message_id: str = "assistant-control-1",
    ) -> wb.TransportControl:
        return wb.TransportControl(
            conversation_id=conversation_id,
            ack_token=ack_token,
            command_text=embedded_command.framed() if embedded_command is not None else None,
            provider_message_id=provider_message_id,
            author_role="assistant",
        )

    def complete_and_send(self, task: dict[str, object]) -> tuple[str, str]:
        with self.coordinator.store.transaction() as tx:
            tx.execute(
                "UPDATE effects SET state='LAUNCHING' WHERE effect_key=?",
                (task["effect_key"],),
            )
            tx.execute(
                "UPDATE tasks SET state='RUNNING' WHERE task_id=?",
                (task["task_id"],),
            )
        result = wb.EffectResult(
            1, str(task["effect_key"]), str(task["task_id"]), "SUCCEEDED",
            wb.utcnow(), wb.utcnow(), 0, None, None, {"ok": True}, None,
        )
        message_id = self.coordinator.store.complete_effect(result)
        self.coordinator.store.mark_sent(message_id)
        row = self.coordinator.store.connection.execute(
            "SELECT ack_token FROM outbox WHERE message_id=?", (message_id,)
        ).fetchone()
        return message_id, str(row["ack_token"])

    def test_invalid_or_cross_conversation_ack_blocks_bundled_command(self) -> None:
        first = self.coordinator.dispatch_text(command(action="git_status", payload={}).framed())
        message_id, ack_token = self.complete_and_send(first["task"])
        next_command = command(
            command_id="cmd-2", idempotency_key="idem-2", action="git_status", payload={},
            source={"provider": "chatgpt", "message_id": "retry-only"},
        )
        with self.assertRaises(wb.ContractError):
            self.coordinator.process_control(
                self.observed_control(ack_token="ack-forged", embedded_command=next_command)
            )
        self.assertEqual(
            self.coordinator.store.connection.execute("SELECT count(*) FROM tasks").fetchone()[0], 1
        )
        self.assertEqual(
            self.coordinator.store.connection.execute(
                "SELECT state FROM outbox WHERE message_id=?", (message_id,)
            ).fetchone()[0],
            "SENT",
        )
        with self.assertRaises(wb.ContractError):
            self.coordinator.process_control(
                self.observed_control(
                    ack_token=ack_token,
                    embedded_command=dataclasses.replace(next_command, conversation_id="conversation-2"),
                    conversation_id="conversation-2",
                )
            )
        self.assertEqual(
            self.coordinator.store.connection.execute("SELECT count(*) FROM tasks").fetchone()[0], 1
        )

    def test_unacknowledged_result_blocks_new_command_without_ack(self) -> None:
        first = self.coordinator.dispatch_text(command(action="git_status", payload={}).framed())
        self.complete_and_send(first["task"])
        next_command = command(
            command_id="cmd-2", idempotency_key="idem-2", action="git_status", payload={},
            source={"provider": "chatgpt", "message_id": "retry-only"},
        )
        with self.assertRaises(wb.StateError):
            self.coordinator.process_control(self.observed_control(embedded_command=next_command))
        self.assertEqual(
            self.coordinator.store.connection.execute("SELECT count(*) FROM tasks").fetchone()[0], 1
        )

    def test_valid_ack_and_next_command_chain_and_replay_are_idempotent(self) -> None:
        first_command = command(
            action="git_status", payload={},
            source={"provider": "chatgpt", "message_id": "retry-only-1"},
        )
        first = self.coordinator.process_control(
            self.observed_control(embedded_command=first_command)
        )["command"]
        _, first_ack = self.complete_and_send(first["task"])
        next_command = command(
            command_id="cmd-2", idempotency_key="idem-2", action="git_status", payload={},
            source={"provider": "chatgpt", "message_id": "retry-only-2"},
        )
        bundled = self.observed_control(
            ack_token=first_ack,
            embedded_command=next_command,
            provider_message_id="assistant-control-2",
        )
        chained = self.coordinator.process_control(bundled)
        self.assertTrue(chained["acknowledged"])
        self.assertTrue(chained["command"]["accepted"])
        self.assertEqual(
            self.coordinator.store.connection.execute(
                "SELECT state FROM outbox WHERE ack_token=?", (first_ack,)
            ).fetchone()[0],
            "ACKED",
        )
        replay = self.coordinator.process_control(bundled)
        self.assertTrue(replay["acknowledged"])
        self.assertTrue(replay["command"]["duplicate"])
        self.assertEqual(
            self.coordinator.store.connection.execute("SELECT count(*) FROM effects").fetchone()[0], 2
        )
        _, second_ack = self.complete_and_send(chained["command"]["task"])
        final = self.coordinator.process_control(
            self.observed_control(
                ack_token=second_ack,
                provider_message_id="assistant-control-3",
            )
        )
        self.assertTrue(final["acknowledged"])
        self.assertIsNone(final["command"])
        self.assertTrue(
            self.coordinator.process_control(
                self.observed_control(
                    ack_token=second_ack,
                    provider_message_id="assistant-control-3",
                )
            )["acknowledged"]
        )
        self.assertEqual(
            self.coordinator.store.connection.execute(
                "SELECT count(*) FROM outbox WHERE state='ACKED'"
            ).fetchone()[0],
            2,
        )

    def test_daemon_automatically_processes_web_ack_before_bundled_command(self) -> None:
        first = self.coordinator.dispatch_text(command(action="git_status", payload={}).framed())
        _, first_ack = self.complete_and_send(first["task"])
        next_command = command(
            command_id="cmd-2", idempotency_key="idem-2", action="git_status", payload={},
            source={"provider": "chatgpt", "message_id": "retry-only-2"},
        )
        observed = self.observed_control(
            ack_token=first_ack,
            embedded_command=next_command,
            provider_message_id="assistant-control-2",
        )

        class FakeTransport:
            def poll_controls(self, limit: int = 100) -> list[wb.TransportControl]:
                return [observed]

            def deliver(self, message_id: str, framed_result: str) -> None:
                raise AssertionError("tick is patched for this causal ingress test")

        daemon = wb.BridgeDaemon(self.coordinator, FakeTransport(), poll_seconds=0.05)
        with mock.patch.object(
            self.coordinator,
            "tick",
            return_value={"recovery": [], "launched": [], "delivered": [], "at": wb.utcnow()},
        ):
            cycle = daemon.one_cycle()
        self.assertEqual(cycle["rejected"], [])
        self.assertTrue(cycle["accepted"][0]["acknowledged"])
        self.assertTrue(cycle["accepted"][0]["command"]["accepted"])
        self.assertEqual(
            self.coordinator.store.connection.execute(
                "SELECT state FROM outbox WHERE ack_token=?", (first_ack,)
            ).fetchone()[0],
            "ACKED",
        )

    def test_inbound_selector_failure_stops_browser_delivery_for_cycle(self) -> None:
        class AmbiguousTransport:
            def poll_controls(self, limit: int = 100) -> list[wb.TransportControl]:
                raise wb.StateError("ambiguous assistant selector")

            def deliver(self, message_id: str, framed_result: str) -> None:
                raise AssertionError("browser delivery must not run after selector ambiguity")

        daemon = wb.BridgeDaemon(self.coordinator, AmbiguousTransport(), poll_seconds=0.05)
        safe_tick = {"recovery": [], "launched": [], "delivered": [], "at": wb.utcnow()}
        with mock.patch.object(self.coordinator, "tick", return_value=safe_tick) as tick:
            cycle = daemon.one_cycle()
        tick.assert_called_once_with(None)
        self.assertEqual(cycle["accepted"], [])
        self.assertEqual(cycle["delivered"], [])
        self.assertEqual(cycle["rejected"][0]["code"], "STATE_ERROR")

    def test_spool_ack_is_resolved_to_its_durable_conversation(self) -> None:
        first = self.coordinator.dispatch_text(command(action="git_status", payload={}).framed())
        _, ack_token = self.complete_and_send(first["task"])
        spool = wb.SpoolTransport(self.base / "spool-scope")
        mismatched = command(
            command_id="cmd-other", idempotency_key="idem-other",
            conversation_id="conversation-other", action="git_status", payload={},
        )
        with self.assertRaises(wb.ContractError):
            self.coordinator.process_control(wb.TransportControl(None, ack_token, mismatched.framed()))
        self.assertEqual(
            self.coordinator.store.connection.execute(
                "SELECT state FROM outbox WHERE ack_token=?", (ack_token,)
            ).fetchone()[0],
            "SENT",
        )
        wb.atomic_write(spool.acks / ack_token, b"conversation-1\n")
        observed = spool.poll_controls()
        self.assertEqual(observed[0].conversation_id, "conversation-1")
        self.assertTrue(self.coordinator.process_control(observed[0])["acknowledged"])
        self.assertEqual(
            self.coordinator.store.connection.execute(
                "SELECT state FROM outbox WHERE ack_token=?", (ack_token,)
            ).fetchone()[0],
            "ACKED",
        )

    def test_git_preconditions_are_enforced_before_acceptance(self) -> None:
        head = git(self.root, "rev-parse", "HEAD")
        good = command(action="git_status", payload={}, preconditions={"expected_head": head, "expected_branch": "factory/test"})
        accepted = self.coordinator.dispatch_text(good.framed())
        self.assertTrue(accepted["accepted"])
        self.coordinator.store.transition(accepted["task"]["task_id"], "CANCELLED")
        bad = command(command_id="cmd-2", idempotency_key="idem-2", action="git_status", payload={}, preconditions={"expected_head": "0" * 40})
        with self.assertRaises(wb.StateError):
            self.coordinator.dispatch_text(bad.framed())

    def test_failed_git_preconditions_leave_no_task_or_effect(self) -> None:
        """Every precondition class rejects *before* acceptance, durably creating nothing.

        `docs/FAILURE_RECOVERY_MATRIX.md` requires "No task/effect" for a failed
        HEAD/tree/branch/cleanliness precondition. Raising is not sufficient: a durable
        task or effect row would consume the idempotency key and the one-active-task slot.
        """
        head = git(self.root, "rev-parse", "HEAD")
        tree = git(self.root, "rev-parse", "HEAD^{tree}")
        (self.root / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
        cases = {
            "expected_head": {"expected_head": "0" * 40},
            "expected_tree": {"expected_tree": "1" * 40},
            "expected_branch": {"expected_branch": "no/such/branch"},
            "require_clean": {"expected_head": head, "require_clean": True},
        }
        for index, (name, preconditions) in enumerate(sorted(cases.items())):
            with self.subTest(precondition=name):
                bad = command(
                    command_id=f"cmd-pre-{index}",
                    idempotency_key=f"idem-pre-{index}",
                    action="git_status",
                    payload={},
                    preconditions=preconditions,
                )
                with self.assertRaises(wb.StateError):
                    self.coordinator.dispatch_text(bad.framed())
                store = self.coordinator.store
                self.assertEqual(
                    store.connection.execute("SELECT count(*) FROM tasks").fetchone()[0], 0,
                    f"{name}: a task row was durably created despite a failed precondition",
                )
                self.assertEqual(
                    store.connection.execute("SELECT count(*) FROM effects").fetchone()[0], 0,
                    f"{name}: an effect row was durably created despite a failed precondition",
                )
                self.assertEqual(
                    sorted(p.name for p in self.coordinator.effects_dir.iterdir()), [],
                    f"{name}: an effect request directory was created despite a failed precondition",
                )
        # The same intent still succeeds once every precondition genuinely holds.
        (self.root / "dirty.txt").unlink()
        good = command(
            command_id="cmd-pre-ok",
            idempotency_key="idem-pre-ok",
            action="git_status",
            payload={},
            preconditions={"expected_head": head, "expected_tree": tree,
                           "expected_branch": "factory/test", "require_clean": True},
        )
        self.assertTrue(self.coordinator.dispatch_text(good.framed())["accepted"])

    def test_mutation_requires_checkpoint_branch(self) -> None:
        git(self.root, "checkout", "-b", "other")
        with self.assertRaises(wb.SecurityError):
            self.coordinator.dispatch_text(command().framed())

    def test_spawn_claim_prevents_duplicate_launch(self) -> None:
        accepted = self.coordinator.dispatch_text(command().framed())

        class FakeProcess:
            pid = 424242

        with mock.patch.object(wb.subprocess, "Popen", return_value=FakeProcess()) as popen:
            first = self.coordinator.spawn_prepared(limit=1)
            second = self.coordinator.spawn_prepared(limit=1)
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(popen.call_count, 1)
        effect = self.coordinator.store.effect(accepted["task"]["effect_key"])
        task = self.coordinator.store.task(accepted["task"]["task_id"])
        self.assertEqual(effect["state"], "LAUNCHING")
        self.assertEqual(task["state"], "RUNNING")

    def test_synchronous_spawn_failure_returns_to_prepared(self) -> None:
        accepted = self.coordinator.dispatch_text(command().framed())
        with mock.patch.object(wb.subprocess, "Popen", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                self.coordinator.spawn_prepared(limit=1)
        self.assertEqual(self.coordinator.store.effect(accepted["task"]["effect_key"])["state"], "PREPARED")
        self.assertEqual(self.coordinator.store.task(accepted["task"]["task_id"])["state"], "PREPARED")


class AmbiguousOutboundTransport:
    """Transport whose outbound provability is switchable.

    ``ambiguous`` reproduces the empirically observed V3.1.2 class: deliver
    refuses with a bridge error because the visible outbound state cannot be
    proven. It never records a delivery in that mode. ``already_visible`` models
    the exact-result case, which delivers with zero clicks.
    """

    def __init__(self) -> None:
        self.ambiguous = True
        self.already_visible = False
        self.controls: list[wb.TransportControl] = []
        self.delivered: list[tuple[str, str]] = []
        self.poll_calls = 0
        self.clicks = 0
        self.deliver_error: BaseException | None = None
        self.fail_on: str | None = None

    def poll_controls(self, limit: int = 100) -> list[wb.TransportControl]:
        self.poll_calls += 1
        return list(self.controls)[:limit]

    def deliver(self, message_id: str, framed_result: str) -> None:
        if self.deliver_error is not None:
            error, self.deliver_error = self.deliver_error, None
            raise error
        if self.fail_on is not None and message_id == self.fail_on:
            raise wb.StateError(f"expected at most one outbound user message match; got 2")
        if self.ambiguous:
            raise wb.StateError("expected at most one outbound user message match; got 2")
        if not self.already_visible:
            self.clicks += 1
        self.delivered.append((message_id, framed_result))


class DaemonOutboundLivenessTests(unittest.TestCase):
    """V3.1.3: a fail-closed outbound refusal must not cost daemon liveness.

    Only ``transport.deliver`` refusals become a structured per-cycle
    ``delivery_error``. Recovery, launch, database and programming faults stay
    fail-hard, and nothing is ever marked delivered or acknowledged.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "repo"
        init_git(self.root)
        self.config = config_for(self.base, self.root)
        self.coordinator = wb.Coordinator(self.config)
        self.coordinator.register_project("project-1", self.root, "factory/test")

    def tearDown(self) -> None:
        self.coordinator.close()
        self.tmp.cleanup()

    def pending_result(self, command_id: str = "cmd-1", idempotency_key: str = "idem-1") -> str:
        """Drive one command to a terminal result with a PENDING outbox row."""
        accepted = self.coordinator.dispatch_text(
            command(command_id=command_id, idempotency_key=idempotency_key,
                    action="git_status", payload={}).framed())
        task = accepted["task"]
        with self.coordinator.store.transaction() as tx:
            tx.execute("UPDATE effects SET state='LAUNCHING' WHERE effect_key=?",
                       (task["effect_key"],))
            tx.execute("UPDATE tasks SET state='RUNNING' WHERE task_id=?", (task["task_id"],))
        result = wb.EffectResult(
            1, str(task["effect_key"]), str(task["task_id"]), "SUCCEEDED",
            wb.utcnow(), wb.utcnow(), 0, None, None, {"ok": True}, None,
        )
        return self.coordinator.store.complete_effect(result)

    def outbox_state(self, message_id: str) -> str:
        return str(self.coordinator.store.connection.execute(
            "SELECT state FROM outbox WHERE message_id=?", (message_id,)).fetchone()["state"])

    def counts(self) -> tuple[int, int]:
        c = self.coordinator.store.connection
        return (c.execute("SELECT COUNT(*) n FROM effects").fetchone()["n"],
                c.execute("SELECT COUNT(*) n FROM tasks").fetchone()["n"])

    def test_outbound_ambiguity_does_not_kill_one_cycle(self) -> None:
        """1, 2, 3: cycle survives; row stays PENDING; no duplicate effect."""
        message_id = self.pending_result()
        before = self.counts()
        transport = AmbiguousOutboundTransport()
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        out = daemon.one_cycle()
        self.assertIsNotNone(out["delivery_error"])
        self.assertEqual(out["delivery_error"]["code"], "TRANSPORT_DELIVERY_ERROR")
        self.assertEqual(out["delivery_error"]["cause_code"], "STATE_ERROR")
        self.assertEqual(out["delivery_error"]["message_id"], message_id)
        self.assertEqual(out["delivered"], [])
        self.assertEqual(self.outbox_state(message_id), "PENDING")
        self.assertEqual(self.counts(), before)

    def test_next_cycle_still_polls_and_processes_inbound(self) -> None:
        """4: inbound work continues while outbound stays unprovable."""
        self.pending_result()
        transport = AmbiguousOutboundTransport()
        transport.controls = [wb.TransportControl(
            conversation_id="conversation-2", ack_token=None,
            command_text=command(
                command_id="cmd-live", idempotency_key="idem-live",
                conversation_id="conversation-2", action="git_status", payload={},
            ).framed(),
            provider_message_id="assistant-live", author_role="assistant")]
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        daemon.one_cycle()
        second = daemon.one_cycle()
        self.assertGreaterEqual(transport.poll_calls, 2)
        self.assertTrue(any(a.get("command") for a in second["accepted"]))
        self.assertIsNotNone(second["delivery_error"])

    def test_same_durable_result_delivers_once_browser_is_provable(self) -> None:
        """5: the identical durable message delivers later, exactly once."""
        message_id = self.pending_result()
        transport = AmbiguousOutboundTransport()
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        daemon.one_cycle()
        self.assertEqual(self.outbox_state(message_id), "PENDING")
        transport.ambiguous = False
        out = daemon.one_cycle()
        self.assertIsNone(out["delivery_error"])
        self.assertEqual(out["delivered"], [message_id])
        self.assertEqual(self.outbox_state(message_id), "SENT")
        self.assertEqual([m for m, _ in transport.delivered], [message_id])
        again = daemon.one_cycle()
        self.assertEqual(len([m for m, _ in transport.delivered if m == message_id]), 2)
        self.assertEqual(again["delivered"], [message_id])
        self.assertEqual(self.outbox_state(message_id), "SENT")

    def test_recovery_failure_still_fails_hard(self) -> None:
        """6: reconcile faults are never downgraded."""
        self.pending_result()
        transport = AmbiguousOutboundTransport()
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        with mock.patch.object(wb.Coordinator, "reconcile", side_effect=wb.StateError("recovery boom")):
            with self.assertRaises(wb.StateError):
                daemon.one_cycle()

    def test_launch_failure_still_fails_hard(self) -> None:
        """7: spawn/launch faults are never downgraded."""
        self.coordinator.dispatch_text(command().framed())
        transport = AmbiguousOutboundTransport()
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        with mock.patch.object(wb.subprocess, "Popen", side_effect=OSError("launch boom")):
            with self.assertRaises(OSError):
                daemon.one_cycle()

    def test_database_and_programming_faults_are_not_downgraded(self) -> None:
        """8: integrity and programming faults escape as themselves."""
        self.pending_result()
        transport = AmbiguousOutboundTransport()
        transport.ambiguous = False
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        with mock.patch.object(wb.Store, "mark_sent", side_effect=sqlite3.OperationalError("disk I/O error")):
            with self.assertRaises(sqlite3.OperationalError):
                daemon.one_cycle()
        transport.deliver_error = TypeError("programming fault")
        with self.assertRaises(TypeError):
            daemon.one_cycle()

    def test_conflicting_visible_result_still_fails_closed(self) -> None:
        """9: a conflicting visible result is suppressed, never delivered."""
        message_id = self.pending_result()
        transport = AmbiguousOutboundTransport()
        transport.deliver_error = wb.StateError(f"conflicting visible result for {message_id}")
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        out = daemon.one_cycle()
        self.assertEqual(out["delivered"], [])
        self.assertIn("conflicting visible result", out["delivery_error"]["message"])
        self.assertEqual(self.outbox_state(message_id), "PENDING")
        self.assertEqual(transport.delivered, [])

    def test_exact_visible_result_still_yields_zero_click(self) -> None:
        """10: an exact already-visible result delivers with zero interaction."""
        message_id = self.pending_result()
        transport = AmbiguousOutboundTransport()
        transport.ambiguous = False
        transport.already_visible = True
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        out = daemon.one_cycle()
        self.assertIsNone(out["delivery_error"])
        self.assertEqual(out["delivered"], [message_id])
        self.assertEqual(transport.clicks, 0)
        self.assertEqual(self.outbox_state(message_id), "SENT")

    def test_suppressed_delivery_is_never_acked_and_is_observed(self) -> None:
        """Suppression must not resemble success anywhere in durable state."""
        message_id = self.pending_result()
        row = self.coordinator.store.connection.execute(
            "SELECT ack_token FROM outbox WHERE message_id=?", (message_id,)).fetchone()
        transport = AmbiguousOutboundTransport()
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        daemon.one_cycle()
        self.assertFalse(self.coordinator.store.acknowledge(str(row["ack_token"]), "conversation-1"))
        self.assertEqual(self.outbox_state(message_id), "PENDING")
        observed = self.coordinator.store.connection.execute(
            "SELECT COUNT(*) n FROM observations WHERE kind='DELIVERY_SUPPRESSED'").fetchone()["n"]
        self.assertEqual(observed, 1)

    def test_partial_batch_success_is_preserved_across_a_refusal(self) -> None:
        """A refusal on a later row must not discard earlier real deliveries."""
        first = self.pending_result()
        second = self.pending_result(command_id="cmd-2", idempotency_key="idem-2")
        transport = AmbiguousOutboundTransport()
        transport.ambiguous = False
        transport.fail_on = second
        daemon = wb.BridgeDaemon(self.coordinator, transport, 0.05)
        out = daemon.one_cycle()
        self.assertEqual(out["delivered"], [first])
        self.assertEqual(out["delivery_error"]["message_id"], second)
        self.assertEqual(self.outbox_state(first), "SENT")
        self.assertEqual(self.outbox_state(second), "PENDING")


class ArtifactPackageTransportTests(unittest.TestCase):
    def test_artifact_corruption_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = wb.ArtifactStore(Path(td))
            digest = store.put_text("hello")
            store._path(digest).write_text("tampered", encoding="utf-8")
            with self.assertRaises(wb.StateError):
                store.get_bytes(digest)
            self.assertTrue(store.verify_all())

    def test_deterministic_zip_and_manifest_verification(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            one = Path(td) / "one.zip"
            two = Path(td) / "two.zip"
            entries = {"b.txt": b"b", "a.txt": b"a"}
            wb.deterministic_zip(entries, one)
            wb.deterministic_zip(dict(reversed(list(entries.items()))), two)
            self.assertEqual(one.read_bytes(), two.read_bytes())
            self.assertTrue(wb.verify_deterministic_package(one)["verified"])

    def test_zip_slip_and_zip_symlink_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            slip = Path(td) / "slip.zip"
            with zipfile.ZipFile(slip, "w") as zf:
                zf.writestr("../escape", b"x")
            with zipfile.ZipFile(slip, "r") as zf, self.assertRaises(wb.SecurityError):
                wb.safe_zip_members(zf)
            symlink = Path(td) / "symlink.zip"
            with zipfile.ZipFile(symlink, "w") as zf:
                info = zipfile.ZipInfo("link")
                info.create_system = 3
                info.external_attr = 0o120777 << 16
                zf.writestr(info, b"target")
            with zipfile.ZipFile(symlink, "r") as zf, self.assertRaises(wb.SecurityError):
                wb.safe_zip_members(zf)

    def test_state_package_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root = base / "project"
            root.mkdir()
            cfg = config_for(base, root)
            store = wb.Store(cfg.database_path)
            artifacts = wb.ArtifactStore(cfg.artifact_dir)
            try:
                store.register_project("p", root, "factory/test", ("main", "master"))
                artifact = artifacts.put_text("payload")
                package = base / "state.zip"
                report = wb.PackageBuilder(cfg, store, artifacts).build_state_package("p", package)
                self.assertEqual(report["artifact_digest"], wb.sha256_file(package))
                destination = base / "restore"
                restored = wb.PackageBuilder(cfg, store, artifacts).restore_state_package(package, destination)
                self.assertTrue(restored["restored"])
                self.assertTrue((destination / f"artifacts/{artifact}").is_file())
                conn = sqlite3.connect(destination / "state/bridge.sqlite3")
                try:
                    self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                finally:
                    conn.close()
            finally:
                store.close()

    def test_prebuilt_package_has_source_fidelity_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root = base / "repo"
            init_git(root)
            cfg = config_for(base, root)
            store = wb.Store(cfg.database_path)
            artifacts = wb.ArtifactStore(cfg.artifact_dir)
            try:
                store.register_project("p", root, "factory/test", ("main", "master"))
                package = base / "prebuilt.zip"
                report = wb.PackageBuilder(cfg, store, artifacts).build_prebuilt_package("p", root, package)
                self.assertTrue(wb.verify_deterministic_package(package)["verified"])
                with zipfile.ZipFile(package, "r") as zf:
                    meta = json.loads(zf.read("PREBUILT_PACKAGE.json"))
                    manifest = json.loads(zf.read("SOURCE_MANIFEST.json"))
                self.assertEqual(meta["git_head"], git(root, "rev-parse", "HEAD"))
                self.assertEqual(meta["git_tree"], git(root, "rev-parse", "HEAD^{tree}"))
                self.assertEqual(meta["source_manifest_sha256"], manifest["manifest_sha256"])
                self.assertEqual(report["artifact_digest"], wb.sha256_file(package))
            finally:
                store.close()

    def test_endpoint_capacity_and_idempotent_release(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = wb.Store(Path(td) / "db.sqlite3")
            try:
                store.set_endpoint("e1", "codex", 1, "GREEN")
                lease = store.acquire_endpoint("codex", "task-a")
                with self.assertRaises(wb.CapacityError):
                    store.acquire_endpoint("codex", "task-b")
                self.assertTrue(store.release_endpoint(lease["lease_id"]))
                self.assertTrue(store.release_endpoint(lease["lease_id"]))
                self.assertEqual(store.acquire_endpoint("codex", "task-b")["endpoint"]["endpoint_id"], "e1")
            finally:
                store.close()

    def test_spool_transport_is_durable_and_delivery_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            spool = wb.SpoolTransport(Path(td))
            frame = command().framed()
            wb.atomic_write(spool.inbox / "001.txt", frame.encode("utf-8"))
            self.assertEqual(spool.poll_commands(), [frame])
            self.assertEqual(spool.poll_commands(), [])
            spool.deliver("msg-1", "result")
            spool.deliver("msg-1", "result")
            with self.assertRaises(wb.StateError):
                spool.deliver("msg-1", "conflict")
            wb.atomic_write(spool.acks / "ack-1", b"")
            self.assertEqual(spool.poll_ack_tokens(), ["ack-1"])
            self.assertEqual(spool.poll_ack_tokens(), [])
            wb.atomic_write(spool.acks / "ack-2", b"")
            wb.atomic_write(spool.acks / "ack-3", b"")
            self.assertEqual(
                [item.ack_token for item in spool.poll_controls(limit=1)], ["ack-2"]
            )
            self.assertEqual(
                [item.ack_token for item in spool.poll_controls(limit=1)], ["ack-3"]
            )
            wb.atomic_write(spool.acks / "ack-4", b"conversation-1\n")
            scoped = spool.poll_controls(limit=1)
            self.assertEqual(scoped[0].ack_token, "ack-4")
            self.assertEqual(scoped[0].conversation_id, "conversation-1")

    def test_playwright_seam_defaults_to_dry_run_and_never_false_acks(self) -> None:
        profile = playwright_profile()
        transport = wb.PlaywrightChatGPTTransport(profile, dry_run=True)
        with self.assertRaises(wb.StateError):
            transport.deliver("msg-1", "result")
        with self.assertRaises(wb.StateError):
            transport.poll_ack_tokens()
        self.assertIn(transport.probe()["status"], {"YELLOW", "GREEN"})

    def test_transport_factory_selects_spool_and_playwright_and_rejects_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            cfg = config_for(Path(td), root)
            self.assertIsInstance(wb.create_transport(cfg), wb.SpoolTransport)
            playwright_cfg = dataclasses.replace(cfg, web=playwright_profile())
            self.assertIsInstance(
                wb.create_transport(playwright_cfg), wb.PlaywrightChatGPTTransport
            )
            unknown_cfg = dataclasses.replace(cfg, web={"transport": "unknown"})
            with self.assertRaises(wb.ContractError):
                wb.create_transport(unknown_cfg)

    def test_cli_daemon_uses_configured_transport_factory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            config_path = base / "config.toml"
            config_path.write_text(
                "[bridge]\n"
                f'state_dir = "{base / "state"}"\n'
                "[web]\n"
                'transport = "playwright"\n'
                'dry_run = true\n'
                'cdp_endpoint = "http://127.0.0.1:9222"\n'
                'conversation_url = "https://chatgpt.com/c/canary"\n'
                'conversation_selector = "main#main:visible"\n'
                'inbound_message_selector = "assistant-message"\n'
                'inbound_identity_selector = "assistant-identity"\n'
                'inbound_content_selector = "assistant-content"\n'
                'outbound_message_selector = "user-message"\n'
                'outbound_identity_selector = "user-identity"\n'
                'outbound_content_selector = "user-content"\n'
                'logical_conversation_id = "conversation-1"\n'
                'composer_selector = "composer"\n'
                'send_selector = "send"\n',
                encoding="utf-8",
            )
            with mock.patch.object(wb.BridgeDaemon, "run", autospec=True) as run:
                self.assertEqual(wb.cli(["--config", str(config_path), "daemon"]), 0)
            daemon = run.call_args.args[0]
            self.assertIsInstance(daemon.transport, wb.PlaywrightChatGPTTransport)


class BrowserDeliveryTests(unittest.TestCase):
    @staticmethod
    def result_frame(message_id: str, value: str = "expected") -> str:
        return (
            wb.RESULT_BEGIN
            + "\n"
            + wb.canonical_json({
                "conversation_id": "conversation-1", "message_id": message_id, "value": value,
            })
            + "\n"
            + wb.RESULT_END
        )

    class FakePage:
        url = "https://chatgpt.com/c/canary"

        def __init__(self, visible_text: str | None):
            self.visible_text = visible_text
            self.composer_value = ""
            self.clicks = 0

        def locator(self, selector: str) -> object:
            page = self

            class Locator:
                def count(self) -> int:
                    if selector == "user-message":
                        return 0 if page.visible_text is None else 1
                    return 1

                def locator(self, nested: str) -> object:
                    if selector == "main#main:visible" and nested == "user-message":
                        return page.locator("user-message")
                    if selector == "user-message" and nested in {"user-identity", "user-content"}:
                        return page.locator(nested)
                    raise AssertionError(f"unexpected selector nesting: {selector!r} -> {nested!r}")

                def get_attribute(self, name: str) -> str | None:
                    if selector == "user-identity" and name == "data-message-author-role":
                        return "user"
                    if selector == "user-identity" and name == "data-message-id":
                        return "provider-user-message"
                    return None

                def inner_text(self) -> str:
                    if selector != "user-content" or page.visible_text is None:
                        raise AssertionError("content is not visible")
                    return page.visible_text

                def wait_for(self, **kwargs: object) -> None:
                    return None

                def fill(self, value: str) -> None:
                    self_value = value
                    page.composer_value = self_value

                def click(self) -> None:
                    page.clicks += 1
                    page.visible_text = page.composer_value

            return Locator()

        def wait_for_timeout(self, value: int) -> None:
            return None

    class FakeTransport:
        def __new__(cls, page: object) -> object:
            profile = playwright_profile()

            class Transport(wb.PlaywrightChatGPTTransport):
                def _with_cdp_page(self, operation):  # type: ignore[no-untyped-def]
                    return operation(page)

            return Transport(profile, dry_run=False)

    def test_existing_exact_visible_result_causes_zero_clicks(self) -> None:
        frame = self.result_frame("msg-1")
        page = self.FakePage(frame)
        transport = self.FakeTransport(page)
        transport.deliver("msg-1", frame)
        self.assertEqual(page.clicks, 0)

    def test_retry_after_click_before_database_mark_causes_no_second_click(self) -> None:
        frame = self.result_frame("msg-1")
        page = self.FakePage(None)
        transport = self.FakeTransport(page)
        transport.deliver("msg-1", frame)
        self.assertEqual(page.clicks, 1)
        transport.deliver("msg-1", frame)
        self.assertEqual(page.clicks, 1)

    def test_visible_same_message_identity_with_conflicting_content_fails_closed(self) -> None:
        page = self.FakePage(self.result_frame("msg-1", value="conflicting"))
        transport = self.FakeTransport(page)
        with self.assertRaises(wb.StateError):
            transport.deliver("msg-1", self.result_frame("msg-1"))
        self.assertEqual(page.clicks, 0)

    def test_visible_same_identity_without_result_markers_fails_closed(self) -> None:
        page = self.FakePage("corrupt visible durable identity msg-1")
        transport = self.FakeTransport(page)
        with self.assertRaises(wb.StateError):
            transport.deliver("msg-1", self.result_frame("msg-1"))
        self.assertEqual(page.clicks, 0)

    def test_result_for_wrong_logical_conversation_is_rejected_before_click(self) -> None:
        frame = self.result_frame("msg-1").replace("conversation-1", "conversation-2")
        page = self.FakePage(None)
        transport = self.FakeTransport(page)
        with self.assertRaises(wb.ContractError):
            transport.deliver("msg-1", frame)
        self.assertEqual(page.clicks, 0)


class PlaywrightInboundTests(unittest.TestCase):
    """The browser seam is a bounded single-message observation, never a scraper."""

    def snapshot(
        self,
        text: str,
        *,
        provider_message_id: str | None = "provider-message-1",
        page_matches: int = 1,
        conversation_matches: int = 1,
        message_matches: int = 1,
        identity_matches: int = 1,
        content_matches: int = 1,
    ) -> wb.InboundBrowserSnapshot:
        return wb.InboundBrowserSnapshot(
            page_match_count=page_matches,
            conversation_match_count=conversation_matches,
            message_match_count=message_matches,
            identity_match_count=identity_matches,
            content_match_count=content_matches,
            text=text,
            provider_message_id=provider_message_id,
        )

    def bounded(self, text: str, **kwargs: object) -> list[str]:
        return wb.bounded_inbound_commands(
            self.snapshot(text, **kwargs), logical_conversation_id="conversation-1"
        )

    def assert_contract_rejected(self, text: str) -> None:
        observed = self.bounded(text)
        self.assertEqual(len(observed), 1)
        with self.assertRaises(wb.ContractError):
            wb.CommandEnvelope.parse_frame(observed[0])

    def test_prose_without_frame_is_inert(self) -> None:
        self.assertEqual(self.bounded("ordinary ChatGPT prose"), [])

    def test_prose_surrounding_frame_is_rejected(self) -> None:
        self.assert_contract_rejected("please do this\n" + command().framed())

    def test_exactly_one_valid_frame_is_accepted_and_identity_is_bound(self) -> None:
        frame = command(source={"provider": "chatgpt", "message_id": "untrusted-placeholder"}).framed()
        observed = self.bounded(frame.replace("\n", "\r\n"))
        self.assertEqual(len(observed), 1)
        parsed = wb.CommandEnvelope.parse_frame(observed[0])
        self.assertEqual(parsed.source["provider"], "chatgpt")
        self.assertEqual(parsed.source["message_id"], "chatgpt:provider-message-1")
        self.assertNotIn("\r", observed[0])

    def test_two_frames_are_rejected(self) -> None:
        frame = command().framed()
        self.assert_contract_rejected(frame + "\n" + frame)

    def test_nested_frame_is_rejected(self) -> None:
        nested = wb.COMMAND_BEGIN + "\n" + wb.COMMAND_BEGIN + "{}" + wb.COMMAND_END
        self.assert_contract_rejected(nested)

    def test_duplicate_json_key_is_rejected(self) -> None:
        frame = wb.COMMAND_BEGIN + '\n{"protocol_version":1,"protocol_version":1}\n' + wb.COMMAND_END
        self.assert_contract_rejected(frame)

    def test_unknown_command_field_is_rejected(self) -> None:
        body = command().as_dict()
        body["unexpected"] = True
        frame = wb.COMMAND_BEGIN + "\n" + wb.canonical_json(body) + "\n" + wb.COMMAND_END
        self.assert_contract_rejected(frame)

    def test_expired_command_creates_no_task_or_effect(self) -> None:
        now = dt.datetime.now(UTC)
        frame = command(
            issued=now - dt.timedelta(hours=2), deadline=now - dt.timedelta(hours=1),
            source={"provider": "chatgpt", "message_id": "placeholder"},
        ).framed()
        parsed = wb.CommandEnvelope.parse_frame(self.bounded(frame)[0])
        with tempfile.TemporaryDirectory() as td:
            store = wb.Store(Path(td) / "bridge.sqlite3")
            try:
                store.register_project("project-1", Path(td), "factory/test", ("main",))
                with self.assertRaises(wb.ContractError):
                    store.accept(parsed, Path(td) / "effects")
                self.assertEqual(store.connection.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
                self.assertEqual(store.connection.execute("SELECT count(*) FROM effects").fetchone()[0], 0)
            finally:
                store.close()

    def test_reloaded_same_provider_message_has_no_second_effect(self) -> None:
        frame = command(source={"provider": "chatgpt", "message_id": "placeholder"}).framed()
        first = wb.CommandEnvelope.parse_frame(self.bounded(frame)[0])
        reloaded = wb.CommandEnvelope.parse_frame(self.bounded(frame)[0])
        self.assertEqual(first.as_dict(), reloaded.as_dict())
        with tempfile.TemporaryDirectory() as td:
            store = wb.Store(Path(td) / "bridge.sqlite3")
            try:
                store.register_project("project-1", Path(td), "factory/test", ("main",))
                self.assertTrue(store.accept(first, Path(td) / "effects")["accepted"])
                self.assertTrue(store.accept(reloaded, Path(td) / "effects")["duplicate"])
                self.assertEqual(store.connection.execute("SELECT count(*) FROM tasks").fetchone()[0], 1)
                self.assertEqual(store.connection.execute("SELECT count(*) FROM effects").fetchone()[0], 1)
            finally:
                store.close()

    def test_same_semantic_intent_with_new_message_identity_is_duplicate(self) -> None:
        issued = dt.datetime.now(UTC)
        a = command(
            command_id="cmd-retry-a", idempotency_key="intent-1", issued=issued,
            source={"provider": "chatgpt", "message_id": "placeholder"},
        ).framed()
        b = command(
            command_id="cmd-retry-b", idempotency_key="intent-1", issued=issued + dt.timedelta(seconds=1),
            source={"provider": "chatgpt", "message_id": "placeholder"},
        ).framed()
        first = wb.CommandEnvelope.parse_frame(self.bounded(a, provider_message_id="provider-a")[0])
        retry = wb.CommandEnvelope.parse_frame(self.bounded(b, provider_message_id="provider-b")[0])
        self.assertNotEqual(first.source["message_id"], retry.source["message_id"])
        self.assertEqual(first.semantic_digest, retry.semantic_digest)
        with tempfile.TemporaryDirectory() as td:
            store = wb.Store(Path(td) / "bridge.sqlite3")
            try:
                store.register_project("project-1", Path(td), "factory/test", ("main",))
                self.assertTrue(store.accept(first, Path(td) / "effects")["accepted"])
                self.assertTrue(store.accept(retry, Path(td) / "effects")["duplicate"])
                self.assertEqual(store.connection.execute("SELECT count(*) FROM effects").fetchone()[0], 1)
            finally:
                store.close()

    def test_wrong_page_conversation_or_message_selector_cannot_execute(self) -> None:
        frame = command().framed()
        with self.assertRaises(wb.StateError):
            self.bounded(frame, page_matches=0)
        with self.assertRaises(wb.StateError):
            self.bounded(frame, conversation_matches=0)
        self.assertEqual(self.bounded(frame, message_matches=0), [])
        with self.assertRaises(wb.StateError):
            self.bounded(frame, identity_matches=0)
        with self.assertRaises(wb.StateError):
            self.bounded(frame, content_matches=0)
        wrong_conversation = command(conversation_id="other-conversation").framed()
        with self.assertRaises(wb.ContractError):
            self.bounded(wrong_conversation)

    def test_multiple_selector_matches_are_red_and_create_no_execution(self) -> None:
        frame = command().framed()
        for field in (
            "page_matches", "conversation_matches", "message_matches",
            "identity_matches", "content_matches",
        ):
            with self.subTest(field=field), self.assertRaises(wb.StateError):
                self.bounded(frame, **{field: 2})

    def test_page_replacement_retains_logical_fallback_identity(self) -> None:
        frame = command(source={"provider": "chatgpt", "message_id": "placeholder"}).framed()
        before = wb.CommandEnvelope.parse_frame(self.bounded(frame, provider_message_id=None)[0])
        after = wb.CommandEnvelope.parse_frame(self.bounded(frame, provider_message_id=None)[0])
        self.assertEqual(before.source["message_id"], after.source["message_id"])
        self.assertTrue(before.source["message_id"].startswith("chatgpt-content:"))

    def test_missing_provider_identity_uses_deterministic_bounded_fallback(self) -> None:
        frame = command(source={"provider": "chatgpt", "message_id": "placeholder"}).framed()
        first = wb.CommandEnvelope.parse_frame(self.bounded(frame, provider_message_id=None)[0])
        second = wb.CommandEnvelope.parse_frame(self.bounded(frame, provider_message_id=None)[0])
        self.assertEqual(first.source["message_id"], second.source["message_id"])
        other = command(command_id="cmd-other", source={"provider": "chatgpt", "message_id": "placeholder"}).framed()
        third = wb.CommandEnvelope.parse_frame(self.bounded(other, provider_message_id=None)[0])
        self.assertNotEqual(first.source["message_id"], third.source["message_id"])

    def test_cdp_transport_uses_exact_configured_selectors_without_browser_launch(self) -> None:
        embedded = command(source={"provider": "chatgpt", "message_id": "placeholder"})
        frame = control_frame(embedded_command=embedded)
        selectors = {
            "conversation": "main#main:visible",
            "message": (
                "xpath=(.//section[starts-with(@data-testid, 'conversation-turn-')]"
                "[.//*[@data-message-author-role='assistant']])[last()]"
            ),
            "identity": "[data-message-author-role='assistant']",
            "content": (
                "[data-message-author-role='assistant'] div.markdown"
            ),
            "disclosure": "button[data-testid='assistant-message-disclosure']",
            "composer": "#prompt-textarea[contenteditable='true']",
            "send": "button[data-testid='send-button']",
        }
        calls: list[tuple[str, object]] = []

        class FakeLocator:
            def __init__(self, name: str, count: int = 1):
                self.name = name
                self._count = count

            def count(self) -> int:
                return self._count

            def locator(self, selector: str) -> "FakeLocator":
                calls.append((f"{self.name}.locator", selector))
                if self.name == "conversation" and selector == selectors["message"]:
                    return message
                if self.name == "message" and selector == selectors["identity"]:
                    return identity
                if self.name == "message" and selector == selectors["content"]:
                    return content
                if self.name == "message" and selector == selectors["disclosure"]:
                    return disclosure
                raise AssertionError(f"unexpected nested selector: {self.name} {selector}")

            def inner_text(self) -> str:
                calls.append((f"{self.name}.inner_text", True))
                if self.name == "content" and ("disclosure.click", True) not in calls:
                    return "truncated content"
                return frame

            def get_attribute(self, name: str) -> str | None:
                calls.append((f"{self.name}.get_attribute", name))
                if name == "data-message-id":
                    return "provider-fake"
                if name == "data-message-author-role":
                    return "assistant"
                return None

            def wait_for(self, **kwargs: object) -> None:
                calls.append((f"{self.name}.wait_for", kwargs))

            def fill(self, value: str) -> None:
                calls.append((f"{self.name}.fill", value))

            def click(self) -> None:
                calls.append((f"{self.name}.click", True))

        conversation = FakeLocator("conversation")
        message = FakeLocator("message")
        identity = FakeLocator("identity")
        content = FakeLocator("content")
        disclosure = FakeLocator("disclosure")
        composer = FakeLocator("composer")
        sender = FakeLocator("send")

        class FakePage:
            url = "https://chatgpt.com/c/canary"

            def locator(self, selector: str) -> FakeLocator:
                calls.append(("page.locator", selector))
                mapping = {
                    selectors["conversation"]: conversation,
                    selectors["composer"]: composer,
                    selectors["send"]: sender,
                }
                return mapping[selector]

            def wait_for_timeout(self, value: int) -> None:
                calls.append(("page.wait_for_timeout", value))

        page = FakePage()
        browser = types.SimpleNamespace(contexts=[types.SimpleNamespace(pages=[page])])

        class FakeChromium:
            def connect_over_cdp(self, endpoint: str) -> object:
                calls.append(("connect_over_cdp", endpoint))
                return browser

            def launch_persistent_context(self, *args: object, **kwargs: object) -> object:
                raise AssertionError("CDP mode must not launch a browser")

        class FakePlaywrightContext:
            def __enter__(self) -> object:
                return types.SimpleNamespace(chromium=FakeChromium())

            def __exit__(self, *args: object) -> None:
                calls.append(("playwright_disconnect", True))

        package = types.ModuleType("playwright")
        package.__path__ = []  # type: ignore[attr-defined]
        api = types.ModuleType("playwright.sync_api")
        api.sync_playwright = lambda: FakePlaywrightContext()  # type: ignore[attr-defined]
        profile = {
            "cdp_endpoint": "http://127.0.0.1:9222",
            "conversation_url": page.url,
            "conversation_selector": selectors["conversation"],
            "inbound_message_selector": selectors["message"],
            "inbound_identity_selector": selectors["identity"],
            "inbound_content_selector": selectors["content"],
            "inbound_disclosure_selector": selectors["disclosure"],
            "outbound_message_selector": "outbound-message",
            "outbound_identity_selector": "outbound-identity",
            "outbound_content_selector": "outbound-content",
            "logical_conversation_id": "conversation-1",
            "composer_selector": selectors["composer"],
            "send_selector": selectors["send"],
        }
        with mock.patch.dict(sys.modules, {"playwright": package, "playwright.sync_api": api}):
            transport = wb.PlaywrightChatGPTTransport(profile, dry_run=False)
            observed = transport.poll_controls()

        self.assertEqual(
            wb.CommandEnvelope.parse_frame(observed[0].command_text).source["message_id"],
            "chatgpt:provider-fake",
        )
        self.assertEqual(observed[0].author_role, "assistant")
        self.assertEqual(calls.count(("connect_over_cdp", "http://127.0.0.1:9222")), 1)
        self.assertIn(("page.locator", selectors["conversation"]), calls)
        self.assertIn(("conversation.locator", selectors["message"]), calls)
        self.assertIn(("message.locator", selectors["identity"]), calls)
        self.assertIn(("message.locator", selectors["content"]), calls)
        self.assertIn(("message.locator", selectors["disclosure"]), calls)
        self.assertEqual(calls.count(("disclosure.click", True)), 1)
        self.assertNotIn("disclosure", observed[0].command_text)
        self.assertNotIn(("browser.close", True), calls)


class EffectAdapterDoctorTests(unittest.TestCase):
    def test_run_argv_effect_captures_content_addressed_output(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            state = Path(td) / "state"
            root.mkdir()
            req = wb.EffectRequest(
                1, "effect-1", "task-1", "p", "run_argv",
                {"argv": [sys.executable, "-c", "print('hello-effect')"]},
                str(root), str(state), 20, [Path(sys.executable).name],
                ["PATH", "HOME", "LANG", "TMPDIR"], {}, wb.utcnow(),
            )
            result = wb.EffectExecutor(req).execute()
            self.assertEqual(result.status, "SUCCEEDED")
            self.assertIsNotNone(result.stdout_artifact)
            data = wb.ArtifactStore(state / "artifacts").get_bytes(result.stdout_artifact)
            self.assertIn(b"hello-effect", data)

    def test_configured_agent_adapter_uses_files_without_shell(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root = base / "project"
            state = base / "state"
            root.mkdir()
            helper = root / "fake_agent.py"
            helper.write_text(
                "import pathlib,sys\n"
                "prompt=pathlib.Path(sys.argv[1]).read_text()\n"
                "pathlib.Path(sys.argv[2]).write_text('agent:'+prompt)\n",
                encoding="utf-8",
            )
            adapters = {"fake": {"argv": [sys.executable, str(helper), "{prompt_file}", "{output_file}"]}}
            req = wb.EffectRequest(
                1, "effect-agent", "task-agent", "p", "run_agent",
                {"adapter": "fake", "prompt": "hello"}, str(root), str(state), 20,
                [Path(sys.executable).name], ["PATH", "HOME", "LANG", "TMPDIR"], adapters, wb.utcnow(),
            )
            result = wb.EffectExecutor(req).execute()
            self.assertEqual(result.status, "SUCCEEDED")
            output = wb.ArtifactStore(state / "artifacts").get_bytes(result.stdout_artifact).decode()
            self.assertEqual(output, "agent:hello")
            self.assertEqual(result.web_stdout, "agent:hello")
            self.assertFalse(result.web_stdout_truncated)
            self.assertEqual(
                result.web_stdout_sha256,
                wb.sha256_bytes(result.web_stdout.encode("utf-8")),
            )
            self.assertEqual(result.stdout_artifact, wb.sha256_bytes(output.encode("utf-8")))

    def test_web_output_truncation_is_deterministic_utf8_safe_and_preserves_full_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root = base / "project"
            state = base / "state"
            root.mkdir()
            helper = root / "fake_agent.py"
            helper.write_text(
                "import pathlib,sys\n"
                "pathlib.Path(sys.argv[1]).write_text('ab💥cd', encoding='utf-8')\n",
                encoding="utf-8",
            )
            req = wb.EffectRequest(
                1, "effect-agent", "task-agent", "p", "run_agent",
                {"adapter": "fake", "prompt": "return marker"}, str(root), str(state), 20,
                [Path(sys.executable).name], ["PATH", "HOME", "LANG", "TMPDIR"],
                {"fake": {"argv": [sys.executable, str(helper), "{output_file}"]}},
                wb.utcnow(), web_output_max_bytes=5,
            )
            first = wb.EffectExecutor(req).execute()
            second = wb.EffectExecutor(req).execute()
            self.assertEqual(first.web_stdout, "ab")
            self.assertTrue(first.web_stdout_truncated)
            self.assertEqual(first.web_stdout, second.web_stdout)
            self.assertEqual(first.web_stdout_sha256, second.web_stdout_sha256)
            self.assertEqual(first.web_stdout_sha256, wb.sha256_bytes(b"ab"))
            self.assertEqual(
                wb.ArtifactStore(state / "artifacts").get_bytes(first.stdout_artifact),
                "ab💥cd".encode("utf-8"),
            )
            self.assertNotEqual(first.web_stdout_sha256, first.stdout_artifact)

    def test_doctor_probe_green_is_not_real_adapter_compatibility_green(self) -> None:
        """A successful executable probe must never read as adapter certification."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            # A probe that certainly exists and certainly exits 0.
            adapters = {"fake": {"argv": [sys.executable, "{prompt_file}", "{output_file}"],
                                 "probe": [sys.executable, "-c", "pass"]}}
            cfg = config_for(Path(td), root, adapters=adapters)
            report = wb.Doctor(cfg).run()

            probe = report["checks"]["agent:fake"]
            self.assertEqual(probe["status"], "GREEN")
            self.assertEqual(probe["exit_code"], 0)
            # ...but the claim is explicitly scoped, and compatibility stays YELLOW.
            self.assertEqual(probe["scope"], wb.EXECUTABLE_PROBE_SCOPE)
            self.assertEqual(probe["adapter_compatibility"], "YELLOW")
            self.assertIn(wb.REAL_ADAPTER_COMPATIBILITY_SCOPE, probe["adapter_compatibility_reason"])

            # Doctor can never emit REAL_ADAPTER_COMPATIBILITY GREEN, even when every
            # local probe is GREEN and the overall roll-up is therefore GREEN.
            self.assertEqual(report["overall_scope"], wb.EXECUTABLE_PROBE_SCOPE)
            self.assertEqual(report["real_adapter_compatibility"]["status"], "YELLOW")
            self.assertEqual(
                report["real_adapter_compatibility"]["scope"], wb.REAL_ADAPTER_COMPATIBILITY_SCOPE
            )
            # Every check states the scope of its own status.
            for name, check in report["checks"].items():
                self.assertIn("scope", check, f"{name} reports a status without a scope")

    def test_doctor_playwright_seam_reports_probe_scope_only(self) -> None:
        """Importing Playwright is not evidence that the live browser seam works."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            cfg = config_for(Path(td), root)
            cfg.web.update({
                "transport": "playwright", "dry_run": False,
                "user_data_dir": str(Path(td) / "profile"),
                "conversation_url": "https://chatgpt.example.invalid/c/disposable",
                "composer_selector": "#composer", "send_selector": "#send",
            })
            web = wb.Doctor(cfg).run()["checks"]["web"]
            self.assertEqual(web["scope"], wb.EXECUTABLE_PROBE_SCOPE)
            self.assertEqual(web["adapter_compatibility"], "YELLOW")

    def test_doctor_and_schema_export_are_machine_readable(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "project"
            root.mkdir()
            cfg = config_for(Path(td), root)
            report = wb.Doctor(cfg).run()
            self.assertEqual(report["schema"], "web-bridge-doctor/v1")
            self.assertNotEqual(report["overall"], "RED")
            schema_dir = Path(td) / "schemas"
            wb.export_schemas(schema_dir)
            expected = {
                "command-envelope-v1.json", "effect-request-v1.json", "effect-result-v1.json",
                "state-package-v1.json", "prebuilt-package-v1.json", "supervisor-control-v1.json",
            }
            self.assertEqual({p.name for p in schema_dir.iterdir()}, expected)
            for path in schema_dir.iterdir():
                self.assertIsInstance(json.loads(path.read_text(encoding="utf-8")), dict)


if __name__ == "__main__":
    unittest.main(verbosity=2)
