#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FACTORY = ROOT / "factory_source_v3_1"
sys.path.insert(0, str(FACTORY))
import web_bridge as wb  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402


UTC = dt.timezone.utc
EVIDENCE = Path(__file__).with_name("PRODUCT_CANARY.json")
CDP_ENDPOINT = "http://127.0.0.1:9222"
CONVERSATION_URL = "https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8"
CONVERSATION_SELECTOR = "main#main:visible"
MESSAGE_SELECTOR = (
    'section[data-testid^="conversation-turn-"]'
    ':has([data-message-author-role="user"])'
    ':not(:has(~ section[data-testid^="conversation-turn-"] '
    '[data-message-author-role="user"]))'
)
CONTENT_SELECTOR = '[data-message-author-role="user"]'
COMPOSER_SELECTOR = '#prompt-textarea[contenteditable="true"]'
SEND_SELECTOR = 'button[data-testid="send-button"]'


report: dict[str, object] = {
    "schema": "web-bridge-chatgpt-web-local-agent-web-canary/v1",
    "started_at": dt.datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    "cdp_endpoint": CDP_ENDPOINT,
    "conversation_url": CONVERSATION_URL,
    "browser_launches": 0,
    "browser_closes": 0,
    "cookie_or_storage_access": False,
    "authentication_persistence_test": False,
    "send_clicks": 0,
}


def checkpoint() -> None:
    wb.atomic_json(EVIDENCE, report)


def run(argv: list[str], cwd: Path) -> str:
    proc = subprocess.run(
        argv, cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        check=False, shell=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"command failed ({proc.returncode}): {argv!r}: {proc.stderr}")
    return proc.stdout.strip()


def page_snapshot(*, read_text: bool) -> dict[str, object]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP_ENDPOINT)
        pages = [
            page for context in browser.contexts for page in context.pages
            if page.url == CONVERSATION_URL
        ]
        result: dict[str, object] = {"page_match_count": len(pages)}
        if len(pages) != 1:
            return result
        conversation = pages[0].locator(CONVERSATION_SELECTOR)
        message = conversation.locator(MESSAGE_SELECTOR)
        content = message.locator(CONTENT_SELECTOR)
        result.update({
            "observed_url": pages[0].url,
            "conversation_match_count": conversation.count(),
            "message_match_count": message.count(),
            "content_match_count": content.count(),
        })
        if content.count() == 1:
            result["provider_message_id"] = content.get_attribute("data-message-id")
            result["author_role"] = content.get_attribute("data-message-author-role")
            if read_text:
                text = content.inner_text().replace("\r\n", "\n").replace("\r", "\n")
                result["text_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
                result["text"] = text
        return result


def reload_exact_page() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP_ENDPOINT)
        pages = [
            page for context in browser.contexts for page in context.pages
            if page.url == CONVERSATION_URL
        ]
        if len(pages) != 1:
            raise RuntimeError(f"reload requires one exact page, got {len(pages)}")
        pages[0].reload(wait_until="domcontentloaded", timeout=30000)


def counts(store: wb.Store) -> dict[str, int]:
    return {
        name: int(store.connection.execute(f"SELECT count(*) FROM {name}").fetchone()[0])
        for name in ("tasks", "effects", "outbox")
    }


try:
    suffix = dt.datetime.now(UTC).strftime("%H%M%S")
    marker = f"WEB-BRIDGE-E2E-20260827-{suffix}"
    report["marker"] = marker

    canary_root = Path(tempfile.mkdtemp(prefix="web-bridge-e2e-"))
    project = canary_root / "project"
    state = canary_root / "state"
    project.mkdir()
    run(["git", "init", "-b", "main"], project)
    run(["git", "config", "user.email", "canary@example.invalid"], project)
    run(["git", "config", "user.name", "Web Bridge Canary"], project)
    run(["git", "commit", "--allow-empty", "-m", "disposable seed"], project)
    protected_head = run(["git", "rev-parse", "HEAD"], project)
    run(["git", "checkout", "-b", "canary/web-bridge-e2e"], project)
    head = run(["git", "rev-parse", "HEAD"], project)
    tree = run(["git", "rev-parse", "HEAD^{tree}"], project)
    report["disposable_repo"] = {
        "root": str(project), "branch": "canary/web-bridge-e2e",
        "head": head, "tree": tree, "protected_main_head": protected_head,
    }
    checkpoint()

    profile = {
        "transport": "playwright",
        "dry_run": False,
        "cdp_endpoint": CDP_ENDPOINT,
        "conversation_url": CONVERSATION_URL,
        "conversation_selector": CONVERSATION_SELECTOR,
        "inbound_message_selector": MESSAGE_SELECTOR,
        "inbound_content_selector": CONTENT_SELECTOR,
        "logical_conversation_id": "chatgpt-e2e-20260827",
        "composer_selector": COMPOSER_SELECTOR,
        "send_selector": SEND_SELECTOR,
        "selector_timeout_ms": 30000,
        "post_send_wait_ms": 1500,
    }
    config = wb.BridgeConfig(
        state_dir=state,
        artifact_dir=state / "artifacts",
        allowed_project_roots=(project.resolve(),),
        command_allowlist=("python3",),
        environment_allowlist=("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PYTHONUNBUFFERED"),
        protected_branches=("main", "master"),
        effect_timeout_seconds=360,
        agent_adapters={
            "codex-business-2": {
                "probe": ["/home/khoa/.local/bin/codex-business-2", "--version"],
                "argv": [
                    "/home/khoa/.local/bin/codex-business-2", "exec", "--cd", "{worktree}",
                    "--output-last-message", "{output_file}", "--sandbox", "workspace-write",
                    "--skip-git-repo-check",
                    "Read the file at {prompt_file} and follow its instructions exactly. Do nothing else.",
                ],
            }
        },
        web=profile,
    )
    coordinator = wb.Coordinator(config)
    coordinator.register_project("project-e2e", project, "canary/web-bridge-e2e")
    transport = wb.PlaywrightChatGPTTransport(profile, dry_run=False)
    issued = dt.datetime.now(UTC)
    command = wb.CommandEnvelope.from_object({
        "protocol_version": 1,
        "command_id": marker,
        "project_id": "project-e2e",
        "conversation_id": "chatgpt-e2e-20260827",
        "action": "run_agent",
        "payload": {
            "adapter": "codex-business-2",
            "prompt": (
                "This is a harmless disposable Web Bridge qualification canary. "
                "Do not modify files and do not run commands. Reply with exactly this marker and nothing else:\n"
                f"{marker}"
            ),
            "timeout_seconds": 300,
        },
        "idempotency_key": f"intent-{marker}",
        "issued_at": issued.isoformat().replace("+00:00", "Z"),
        "deadline": (issued + dt.timedelta(minutes=30)).isoformat().replace("+00:00", "Z"),
        "preconditions": {
            "expected_head": head,
            "expected_tree": tree,
            "expected_branch": "canary/web-bridge-e2e",
            "require_clean": True,
        },
        "source": {"provider": "chatgpt", "message_id": "browser-observation-rebind-required"},
    })
    command_frame = command.framed()
    report["command_frame_sha256"] = hashlib.sha256(command_frame.encode("utf-8")).hexdigest()

    before = page_snapshot(read_text=False)
    report["before_command_send"] = before
    if any(before.get(key) != 1 for key in (
        "page_match_count", "conversation_match_count", "message_match_count", "content_match_count"
    )):
        raise RuntimeError(f"pre-send selector scope is not unique: {before}")

    transport.deliver(f"web-command-{suffix}", command_frame)
    report["send_clicks"] = 1
    deadline = time.monotonic() + 30
    polled: list[str] = []
    while time.monotonic() < deadline:
        polled = transport.poll_commands(limit=1)
        if polled:
            try:
                if wb.CommandEnvelope.parse_frame(polled[0]).command_id == marker:
                    break
            except wb.ContractError:
                pass
        time.sleep(0.5)
    if not polled or wb.CommandEnvelope.parse_frame(polled[0]).command_id != marker:
        raise RuntimeError("bounded inbound poll did not observe the exact canary frame")
    observed_command = wb.CommandEnvelope.parse_frame(polled[0])
    report["live_inbound"] = {
        "status": "PASS",
        "source_message_id": observed_command.source["message_id"],
        "provider_identity_bound": observed_command.source["message_id"].startswith("chatgpt:"),
        "frame_sha256": hashlib.sha256(polled[0].encode("utf-8")).hexdigest(),
    }

    accepted = coordinator.dispatch_text(polled[0])
    first_session = coordinator.store.rotate_transport(
        "chatgpt-e2e-20260827", "playwright-cdp", CONVERSATION_URL
    )
    replay_before_reload = coordinator.dispatch_text(transport.poll_commands(limit=1)[0])
    state_before_reload = counts(coordinator.store)
    reload_exact_page()
    time.sleep(2.0)
    replay_after_reload = coordinator.dispatch_text(transport.poll_commands(limit=1)[0])
    second_session = coordinator.store.rotate_transport(
        "chatgpt-e2e-20260827", "playwright-cdp", CONVERSATION_URL
    )
    state_after_reload = counts(coordinator.store)
    report["reload_replay_before_launch"] = {
        "initial_accepted": bool(accepted["accepted"]),
        "same_message_duplicate": bool(replay_before_reload["duplicate"]),
        "reloaded_message_duplicate": bool(replay_after_reload["duplicate"]),
        "counts_before_reload": state_before_reload,
        "counts_after_reload": state_after_reload,
        "first_session": first_session,
        "second_session": second_session,
        "generation": int(coordinator.store.connection.execute(
            "SELECT generation FROM conversations WHERE conversation_id=?",
            ("chatgpt-e2e-20260827",),
        ).fetchone()[0]),
    }
    checkpoint()

    launched = coordinator.spawn_prepared(limit=1)
    if len(launched) != 1:
        raise RuntimeError(f"expected one real agent launch, got {launched}")
    effect_key = accepted["task"]["effect_key"]
    effect = coordinator.store.effect(effect_key)
    started_path = Path(effect["started_path"])
    result_path = Path(effect["result_path"])
    startup_deadline = time.monotonic() + 30
    while not started_path.exists() and time.monotonic() < startup_deadline:
        time.sleep(0.25)
    if not started_path.exists():
        raise RuntimeError("worker did not produce a started receipt within 30 seconds")
    time.sleep(3.0)
    startup_observation = coordinator.reconcile()
    result_deadline = time.monotonic() + 330
    while not result_path.exists() and time.monotonic() < result_deadline:
        time.sleep(1.0)
    if not result_path.exists():
        raise RuntimeError("real agent did not produce a terminal result within the bounded timeout")
    terminal_observation = coordinator.reconcile()
    task = coordinator.store.task(accepted["task"]["task_id"])
    effect = coordinator.store.effect(effect_key)
    terminal = json.loads(effect["terminal_json"])
    if terminal["stdout_artifact"] is None:
        raise RuntimeError("real agent produced no durable output artifact")
    agent_output = coordinator.artifacts.get_bytes(terminal["stdout_artifact"]).decode("utf-8")
    report["real_agent"] = {
        "endpoint": "codex-business-2",
        "launch": launched,
        "startup_observation": startup_observation,
        "terminal_observation": terminal_observation,
        "task_state": task["state"],
        "effect_state": effect["state"],
        "stdout_artifact": terminal["stdout_artifact"],
        "output_sha256": hashlib.sha256(agent_output.encode("utf-8")).hexdigest(),
        "marker_exact_after_strip": agent_output.strip() == marker,
        "git_status": run(["git", "status", "--porcelain=v1"], project).splitlines(),
        "branch": run(["git", "branch", "--show-current"], project),
        "head_unchanged": run(["git", "rev-parse", "HEAD"], project) == head,
    }
    if task["state"] != "SUCCEEDED" or agent_output.strip() != marker:
        raise RuntimeError("real agent result was not the exact unique marker")

    outbox = coordinator.store.connection.execute("SELECT * FROM outbox").fetchone()
    if outbox is None or outbox["state"] != "PENDING":
        raise RuntimeError("terminal result did not create exactly one PENDING durable outbox row")
    result_payload = json.loads(outbox["payload_json"])
    result_frame = f"{wb.RESULT_BEGIN}\n{wb.canonical_json(result_payload)}\n{wb.RESULT_END}"
    report["outbox_before_delivery"] = {
        "message_id": outbox["message_id"],
        "state": outbox["state"],
        "attempts": outbox["attempts"],
        "ack_token_sha256": hashlib.sha256(outbox["ack_token"].encode("utf-8")).hexdigest(),
        "result_frame_sha256": hashlib.sha256(result_frame.encode("utf-8")).hexdigest(),
        "marker_in_result_frame": marker in result_frame,
    }
    checkpoint()

    delivered = coordinator.deliver_outbox(transport, limit=1)
    report["send_clicks"] = 2
    if delivered != [outbox["message_id"]]:
        raise RuntimeError(f"unexpected delivery result: {delivered}")
    deadline = time.monotonic() + 30
    visible: dict[str, object] = {}
    while time.monotonic() < deadline:
        visible = page_snapshot(read_text=True)
        if visible.get("text") == result_frame:
            break
        time.sleep(0.5)
    visible.pop("text", None)
    row_sent = coordinator.store.connection.execute(
        "SELECT * FROM outbox WHERE message_id=?", (outbox["message_id"],)
    ).fetchone()
    forged = coordinator.store.acknowledge("ack-forged-web-bridge-e2e")
    state_after_forged = coordinator.store.connection.execute(
        "SELECT state FROM outbox WHERE message_id=?", (outbox["message_id"],)
    ).fetchone()[0]
    exact = coordinator.store.acknowledge(outbox["ack_token"])
    row_acked = coordinator.store.connection.execute(
        "SELECT * FROM outbox WHERE message_id=?", (outbox["message_id"],)
    ).fetchone()
    report["outbound_and_ack"] = {
        "visible": visible,
        "visible_exact_result_frame": visible.get("text_sha256") == hashlib.sha256(result_frame.encode("utf-8")).hexdigest(),
        "visible_marker": marker in result_frame,
        "state_after_ui_delivery": row_sent["state"],
        "forged_ack_accepted": forged,
        "state_after_forged_ack": state_after_forged,
        "exact_ack_accepted": exact,
        "final_state": row_acked["state"],
    }
    if row_sent["state"] != "SENT" or forged or state_after_forged != "SENT" or not exact or row_acked["state"] != "ACKED":
        raise RuntimeError("exact acknowledgement state machine failed")
    if not report["outbound_and_ack"]["visible_exact_result_frame"]:  # type: ignore[index]
        raise RuntimeError("exact durable result frame was not visible in the role-scoped ChatGPT turn")

    reload_exact_page()
    time.sleep(2.0)
    post_result_poll = transport.poll_commands(limit=1)
    final_counts = counts(coordinator.store)
    final_generation = int(coordinator.store.connection.execute(
        "SELECT generation FROM conversations WHERE conversation_id=?",
        ("chatgpt-e2e-20260827",),
    ).fetchone()[0])
    protected_after = run(["git", "rev-parse", "main"], project)
    integrity = coordinator.store.connection.execute("PRAGMA integrity_check").fetchone()[0]
    unresolved = int(coordinator.store.connection.execute(
        "SELECT count(*) FROM effects WHERE state='AMBIGUOUS'"
    ).fetchone()[0])
    report["final_replay"] = {
        "latest_result_turn_is_inert_for_command_poll": post_result_poll == [],
        "counts": final_counts,
        "logical_conversation_generation": final_generation,
        "protected_main_unchanged": protected_after == protected_head,
        "sqlite_integrity": integrity,
        "unresolved_ambiguous_effects": unresolved,
    }
    report["PLAYWRIGHT_INBOUND"] = "GREEN"
    report["CHATGPT_WEB_LOCAL_AGENT_WEB_CANARY"] = "PASS"
    report["status"] = "PASS"
    report["finished_at"] = dt.datetime.now(UTC).isoformat().replace("+00:00", "Z")
    checkpoint()
    coordinator.close()
except BaseException as exc:
    report["status"] = "FAIL"
    report["error"] = {"type": exc.__class__.__name__, "message": str(exc)}
    report["finished_at"] = dt.datetime.now(UTC).isoformat().replace("+00:00", "Z")
    checkpoint()
    raise

print(json.dumps(report, indent=2, sort_keys=True))
