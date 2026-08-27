#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "factory_source_v3_1"))
import web_bridge as wb  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

UTC = dt.timezone.utc
EVIDENCE = Path(__file__).with_name("PRODUCT_CANARY_RESUME2.json")
CDP = "http://127.0.0.1:9222"
URL = "https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8"
CONVERSATION = "main#main:visible"
MESSAGE = (
    'xpath=(.//section[starts-with(@data-testid, "conversation-turn-")]'
    '[.//*[@data-message-author-role="user"]])[last()]'
)
IDENTITY = '[data-message-author-role="user"]'
CONTENT = (
    '[data-message-author-role="user"] [data-testid="collapsible-user-message-content"], '
    '[data-message-author-role="user"]:not(:has([data-testid="collapsible-user-message-content"]))'
)
COMPOSER = '#prompt-textarea[contenteditable="true"]'
SEND = 'button[data-testid="send-button"]'
MARKER = "WEB-BRIDGE-E2E-20260827-094133"
CANARY_ROOT = Path("/tmp/web-bridge-e2e-kvlt_xsx")
PROJECT = CANARY_ROOT / "project"
STATE = CANARY_ROOT / "state"

report: dict[str, object] = {
    "schema": "web-bridge-chatgpt-web-local-agent-web-canary-resume/v1",
    "started_at": dt.datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    "resumes_attempts": ["PRODUCT_CANARY.json", "PRODUCT_CANARY_RESUME.json"],
    "marker": MARKER,
    "cdp_endpoint": CDP,
    "conversation_url": URL,
    "prior_command_send_clicks": 1,
    "command_send_clicks_this_resume": 0,
    "result_send_clicks_this_resume": 0,
    "browser_launches": 0,
    "browser_closes": 0,
    "cookie_or_storage_access": False,
    "authentication_persistence_test": False,
}


def checkpoint() -> None:
    wb.atomic_json(EVIDENCE, report)


def git(*args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(PROJECT), *args], text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, shell=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {args!r} failed: {proc.stderr}")
    return proc.stdout.strip()


def counts(store: wb.Store) -> dict[str, int]:
    return {
        table: int(store.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        for table in ("tasks", "effects", "outbox")
    }


def reload_page() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        pages = [page for context in browser.contexts for page in context.pages if page.url == URL]
        if len(pages) != 1:
            raise RuntimeError(f"reload requires one exact page, got {len(pages)}")
        pages[0].reload(wait_until="domcontentloaded", timeout=30000)


def visible_snapshot(expected_text: str | None = None) -> dict[str, object]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP)
        pages = [page for context in browser.contexts for page in context.pages if page.url == URL]
        result: dict[str, object] = {"page_match_count": len(pages)}
        if len(pages) != 1:
            return result
        conversation = pages[0].locator(CONVERSATION)
        message = conversation.locator(MESSAGE)
        identity = message.locator(IDENTITY)
        content = message.locator(CONTENT)
        result.update({
            "observed_url": pages[0].url,
            "conversation_match_count": conversation.count(),
            "message_match_count": message.count(),
            "identity_match_count": identity.count(),
            "content_match_count": content.count(),
        })
        if content.count() == 1:
            text = content.inner_text().replace("\r\n", "\n").replace("\r", "\n")
            result.update({
                "provider_message_id": identity.get_attribute("data-message-id"),
                "author_role": identity.get_attribute("data-message-author-role"),
                "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "exact_expected_text": expected_text is not None and text == expected_text,
            })
        return result


def poll_marker(transport: wb.PlaywrightChatGPTTransport, timeout: float = 30) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        frames = transport.poll_commands(limit=1)
        if frames:
            parsed = wb.CommandEnvelope.parse_frame(frames[0])
            if parsed.command_id == MARKER:
                return frames[0]
        time.sleep(0.5)
    raise RuntimeError("exact already-sent command was not observed by bounded inbound poll")


profile = {
    "transport": "playwright", "dry_run": False, "cdp_endpoint": CDP,
    "conversation_url": URL, "conversation_selector": CONVERSATION,
    "inbound_message_selector": MESSAGE, "inbound_content_selector": CONTENT,
    "inbound_identity_selector": IDENTITY,
    "logical_conversation_id": "chatgpt-e2e-20260827",
    "composer_selector": COMPOSER, "send_selector": SEND,
    "selector_timeout_ms": 30000, "post_send_wait_ms": 1500,
}
config = wb.BridgeConfig(
    state_dir=STATE, artifact_dir=STATE / "artifacts",
    allowed_project_roots=(PROJECT.resolve(),), command_allowlist=("python3",),
    environment_allowlist=("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PYTHONUNBUFFERED"),
    protected_branches=("main", "master"), effect_timeout_seconds=360,
    agent_adapters={"codex-business-2": {
        "probe": ["/home/khoa/.local/bin/codex-business-2", "--version"],
        "argv": [
            "/home/khoa/.local/bin/codex-business-2", "exec", "--cd", "{worktree}",
            "--output-last-message", "{output_file}", "--sandbox", "workspace-write",
            "--skip-git-repo-check",
            "Read the file at {prompt_file} and follow its instructions exactly. Do nothing else.",
        ],
    }},
    web=profile,
)

coordinator: wb.Coordinator | None = None
try:
    coordinator = wb.Coordinator(config)
    transport = wb.PlaywrightChatGPTTransport(profile, dry_run=False)
    initial_counts = counts(coordinator.store)
    report["resume_precondition"] = {
        "counts": initial_counts,
        "zero_local_effects_from_failed_selector_attempt": initial_counts == {"tasks": 0, "effects": 0, "outbox": 0},
        "branch": git("branch", "--show-current"),
        "worktree_clean": git("status", "--porcelain=v1") == "",
    }
    if initial_counts != {"tasks": 0, "effects": 0, "outbox": 0}:
        raise RuntimeError(f"failed attempt unexpectedly created durable work: {initial_counts}")

    frame = poll_marker(transport)
    command = wb.CommandEnvelope.parse_frame(frame)
    report["live_inbound"] = {
        "status": "PASS", "command_id": command.command_id,
        "source_message_id": command.source["message_id"],
        "provider_identity_bound": command.source["message_id"].startswith("chatgpt:"),
        "selector_snapshot": visible_snapshot(),
    }
    accepted = coordinator.dispatch_text(frame)
    coordinator.store.rotate_transport("chatgpt-e2e-20260827", "playwright-cdp", URL)
    same_message = coordinator.dispatch_text(poll_marker(transport))
    before_reload = counts(coordinator.store)
    reload_page()
    time.sleep(2.0)
    after_reload_duplicate = coordinator.dispatch_text(poll_marker(transport))
    coordinator.store.rotate_transport("chatgpt-e2e-20260827", "playwright-cdp", URL)
    after_reload = counts(coordinator.store)
    report["reload_replay_before_launch"] = {
        "initial_accepted": bool(accepted["accepted"]),
        "same_message_duplicate": bool(same_message["duplicate"]),
        "reloaded_message_duplicate": bool(after_reload_duplicate["duplicate"]),
        "counts_before_reload": before_reload,
        "counts_after_reload": after_reload,
        "generation": int(coordinator.store.connection.execute(
            "SELECT generation FROM conversations WHERE conversation_id=?",
            ("chatgpt-e2e-20260827",),
        ).fetchone()[0]),
    }
    checkpoint()

    launched = coordinator.spawn_prepared(limit=1)
    if len(launched) != 1:
        raise RuntimeError(f"expected one agent launch, got {launched}")
    effect_key = accepted["task"]["effect_key"]
    effect = coordinator.store.effect(effect_key)
    started = Path(effect["started_path"])
    result = Path(effect["result_path"])
    deadline = time.monotonic() + 30
    while not started.exists() and time.monotonic() < deadline:
        time.sleep(0.25)
    if not started.exists():
        raise RuntimeError("worker produced no started receipt")
    time.sleep(3.0)
    startup_observation = coordinator.reconcile()
    deadline = time.monotonic() + 330
    while not result.exists() and time.monotonic() < deadline:
        time.sleep(1.0)
    if not result.exists():
        raise RuntimeError("worker produced no bounded terminal result")
    terminal_observation = coordinator.reconcile()
    task = coordinator.store.task(accepted["task"]["task_id"])
    effect = coordinator.store.effect(effect_key)
    terminal = json.loads(effect["terminal_json"])
    output = coordinator.artifacts.get_bytes(terminal["stdout_artifact"]).decode("utf-8")
    report["real_agent"] = {
        "endpoint": "codex-business-2", "launch": launched,
        "startup_observation": startup_observation,
        "terminal_observation": terminal_observation,
        "task_state": task["state"], "effect_state": effect["state"],
        "stdout_artifact": terminal["stdout_artifact"],
        "output_sha256": hashlib.sha256(output.encode("utf-8")).hexdigest(),
        "marker_exact_after_strip": output.strip() == MARKER,
        "git_status": git("status", "--porcelain=v1").splitlines(),
        "branch": git("branch", "--show-current"),
        "head_unchanged": git("rev-parse", "HEAD") == git("rev-parse", "main"),
    }
    if task["state"] != "SUCCEEDED" or output.strip() != MARKER:
        raise RuntimeError("real endpoint did not return the exact marker")

    rows = list(coordinator.store.connection.execute("SELECT * FROM outbox"))
    if len(rows) != 1 or rows[0]["state"] != "PENDING":
        raise RuntimeError("expected one PENDING durable outbox row")
    outbox = rows[0]
    payload = json.loads(outbox["payload_json"])
    result_frame = f"{wb.RESULT_BEGIN}\n{wb.canonical_json(payload)}\n{wb.RESULT_END}"
    report["outbox_before_delivery"] = {
        "message_id": outbox["message_id"], "state": outbox["state"],
        "attempts": outbox["attempts"], "marker_in_result_frame": MARKER in result_frame,
        "result_frame_sha256": hashlib.sha256(result_frame.encode("utf-8")).hexdigest(),
        "ack_token_sha256": hashlib.sha256(outbox["ack_token"].encode("utf-8")).hexdigest(),
    }
    checkpoint()

    delivered = coordinator.deliver_outbox(transport, limit=1)
    report["result_send_clicks_this_resume"] = 1
    if delivered != [outbox["message_id"]]:
        raise RuntimeError(f"unexpected outbound delivery: {delivered}")
    deadline = time.monotonic() + 30
    visible: dict[str, object] = {}
    while time.monotonic() < deadline:
        visible = visible_snapshot(result_frame)
        if visible.get("exact_expected_text"):
            break
        time.sleep(0.5)
    sent = coordinator.store.connection.execute(
        "SELECT * FROM outbox WHERE message_id=?", (outbox["message_id"],)
    ).fetchone()
    forged = coordinator.store.acknowledge("ack-forged-web-bridge-e2e")
    state_after_forged = coordinator.store.connection.execute(
        "SELECT state FROM outbox WHERE message_id=?", (outbox["message_id"],)
    ).fetchone()[0]
    exact = coordinator.store.acknowledge(outbox["ack_token"])
    acked = coordinator.store.connection.execute(
        "SELECT * FROM outbox WHERE message_id=?", (outbox["message_id"],)
    ).fetchone()
    report["outbound_and_ack"] = {
        "visible": visible, "visible_marker": MARKER in result_frame,
        "state_after_ui_delivery": sent["state"], "forged_ack_accepted": forged,
        "state_after_forged_ack": state_after_forged,
        "exact_ack_accepted": exact, "final_state": acked["state"],
    }
    if not visible.get("exact_expected_text"):
        raise RuntimeError("exact role-scoped durable result frame not visible")
    if sent["state"] != "SENT" or forged or state_after_forged != "SENT" or not exact or acked["state"] != "ACKED":
        raise RuntimeError("exact acknowledgement state machine failed")

    reload_page()
    time.sleep(2.0)
    latest_result_is_inert = transport.poll_commands(limit=1) == []
    final_counts = counts(coordinator.store)
    unresolved = int(coordinator.store.connection.execute(
        "SELECT count(*) FROM effects WHERE state='AMBIGUOUS'"
    ).fetchone()[0])
    report["final_replay"] = {
        "latest_result_turn_is_inert_for_command_poll": latest_result_is_inert,
        "counts": final_counts,
        "protected_main_unchanged": git("rev-parse", "main") == git("rev-parse", "HEAD"),
        "sqlite_integrity": coordinator.store.connection.execute("PRAGMA integrity_check").fetchone()[0],
        "unresolved_ambiguous_effects": unresolved,
    }
    if final_counts != {"tasks": 1, "effects": 1, "outbox": 1} or unresolved != 0:
        raise RuntimeError("final durable counts or ambiguity invariant failed")
    report.update({
        "PLAYWRIGHT_INBOUND": "GREEN",
        "CHATGPT_WEB_LOCAL_AGENT_WEB_CANARY": "PASS",
        "status": "PASS",
        "finished_at": dt.datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    })
    checkpoint()
except BaseException as exc:
    report.update({
        "status": "FAIL", "error": {"type": exc.__class__.__name__, "message": str(exc)},
        "finished_at": dt.datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    })
    checkpoint()
    raise
finally:
    if coordinator is not None:
        coordinator.close()

print(json.dumps(report, indent=2, sort_keys=True))
