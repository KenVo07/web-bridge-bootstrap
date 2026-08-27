#!/usr/bin/env python3
"""V3.1.2 TRUE AUTONOMOUS SUPERVISOR CANARY.

Drives the REAL configured BridgeDaemon against operator-owned Chrome over
loopback CDP. This harness deliberately contains:
  * NO synthesis or injection of WEB_BRIDGE_COMMAND_V1 / WEB_BRIDGE_CONTROL_V1;
  * NO call to Store.acknowledge();
  * NO browser launch, close, navigate-by-poll, cookie/storage read, or observer.
All supervisor controls must originate in ChatGPT ASSISTANT replies. The daemon
does the ACK and dispatch by itself.
"""
from __future__ import annotations
import datetime as dt, json, sys, time
from pathlib import Path

sys.path.insert(0, "/home/khoa/Projects/web-bridge-bootstrap/factory_source_v3_1")
import web_bridge as wb

UTC = dt.timezone.utc
SCRATCH = Path("/tmp/claude-1000/-home-khoa-Projects-web-bridge-bootstrap/994a89fb-3e2f-44bd-9ee6-ffea9b26998e/scratchpad")
M = json.loads((SCRATCH / "MARKERS.json").read_text())
AGENT_MARKER = M["AGENT_OUTPUT_MARKER"]
LOGICAL = M["LOGICAL_CONVERSATION_ID"]
PROJECT_ID = M["PROJECT_ID"]
ROOT = Path("/tmp/wb-v312-canary")
URL = "https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8"

WEB = {
    "transport": "playwright", "dry_run": False,
    "cdp_endpoint": "http://127.0.0.1:9222", "conversation_url": URL,
    "conversation_selector": "main#main:visible",
    "logical_conversation_id": LOGICAL,
    "inbound_message_selector": ('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")]'
                                 '[.//*[@data-message-author-role="assistant"]])[last()]'),
    "inbound_identity_selector": '[data-message-author-role="assistant"]',
    "inbound_content_selector": '[data-message-author-role="assistant"] div.markdown',
    "outbound_message_selector": ('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")]'
                                  '[.//*[@data-message-author-role="user"]])[last()]'),
    "outbound_identity_selector": '[data-message-author-role="user"]',
    "outbound_content_selector": ('[data-message-author-role="user"] [data-testid="collapsible-user-message-content"], '
                                  '[data-message-author-role="user"]:not(:has([data-testid="collapsible-user-message-content"]))'),
    "composer_selector": '#prompt-textarea[contenteditable="true"]',
    "send_selector": 'button[data-testid="send-button"]',
    "selector_timeout_ms": 30000, "post_send_wait_ms": 1500,
}

CFG = wb.BridgeConfig(
    state_dir=ROOT / "state", artifact_dir=ROOT / "state" / "artifacts",
    allowed_project_roots=(ROOT / "project",),
    command_allowlist=("python3", "git"),
    environment_allowlist=("PATH", "HOME", "LANG", "TMPDIR", "PYTHONUNBUFFERED"),
    protected_branches=("main", "master"), effect_timeout_seconds=900,
    agent_adapters={"codex-business-2": {
        "probe": ["/home/khoa/.local/bin/codex-business-2", "--version"],
        "argv": ["/home/khoa/.local/bin/codex-business-2", "exec", "--cd", "{worktree}",
                 "--output-last-message", "{output_file}", "--sandbox", "workspace-write",
                 "--skip-git-repo-check",
                 "Read the file at {prompt_file} and follow its instructions exactly. Do nothing else."],
    }},
    web=WEB, launch_receipt_grace_seconds=10.0,
)

report: dict = {
    "schema": "web-bridge-v3-1-2-autonomous-canary/v1",
    "started_at": dt.datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    "version": wb.VERSION, "logical_conversation_id": LOGICAL,
    "agent_output_marker": AGENT_MARKER, "command_id_marker": M["COMMAND_ID_MARKER"],
    "real_agent_endpoint": "codex-business-2",
    "browser_launches": 0, "browser_closes": 0, "navigations_by_poll": 0,
    "cookie_or_storage_access": False, "observer_installed": False,
    "local_control_frames_synthesized": 0, "direct_store_acknowledge_calls": 0,
    "cycles": [], "assistant_controls": [], "user_turn_counts": [],
}
import os
EV = SCRATCH / os.environ.get("CANARY_EVIDENCE", "CANARY.json")
def save(): wb.atomic_json(EV, report)


def user_turn_count(transport) -> int:
    """Independent DOM evidence of send clicks: one click == one new user turn."""
    def op(page):
        return page.locator("main#main:visible").locator(
            'xpath=.//section[starts-with(@data-testid, "conversation-turn-")]'
            '[.//*[@data-message-author-role="user"]]').count()
    return transport._with_cdp_page(op)


def snapshot_state(store) -> dict:
    c = store.connection
    q = lambda s, *a: c.execute(s, a).fetchone()[0]
    return {
        "tasks": q("SELECT COUNT(*) FROM tasks"),
        "effects": q("SELECT COUNT(*) FROM effects"),
        "outbox": q("SELECT COUNT(*) FROM outbox"),
        "acked_outbox": q("SELECT COUNT(*) FROM outbox WHERE state='ACKED'"),
        "sent_outbox": q("SELECT COUNT(*) FROM outbox WHERE state='SENT'"),
        "pending_outbox": q("SELECT COUNT(*) FROM outbox WHERE state='PENDING'"),
        "unresolved_ambiguous_effects": q("SELECT COUNT(*) FROM effects WHERE state='AMBIGUOUS'"),
        "duplicate_effects": q("SELECT COUNT(*) FROM effects") - q("SELECT COUNT(DISTINCT effect_key) FROM effects"),
        "task_states": dict(c.execute("SELECT state,COUNT(*) FROM tasks GROUP BY state").fetchall()),
    }


def main(max_cycles: int, settle_seconds: float) -> int:
    coordinator = wb.Coordinator(CFG)
    coordinator.register_project(PROJECT_ID, ROOT / "project", "factory/canary")
    transport = wb.create_transport(CFG)
    report["transport_class"] = type(transport).__name__
    daemon = wb.BridgeDaemon(coordinator, transport, 1.0)

    baseline_user_turns = user_turn_count(transport)
    report["baseline_user_turns"] = baseline_user_turns
    print(f"baseline user turns = {baseline_user_turns}")
    save()

    seen_controls: set[str] = set()
    for i in range(max_cycles):
        try:
            out = daemon.one_cycle()
        except Exception as exc:
            out = {"fatal": f"{exc.__class__.__name__}: {exc}"}
        utc = user_turn_count(transport)
        st = snapshot_state(coordinator.store)
        # Record each distinct assistant-authored control the daemon accepted.
        for a in out.get("accepted", []):
            key = json.dumps(a, sort_keys=True)
            if key not in seen_controls:
                seen_controls.add(key)
                report["assistant_controls"].append({"cycle": i, "accepted": a})
        cyc = {"cycle": i, "at": dt.datetime.now(UTC).isoformat().replace("+00:00", "Z"),
               "accepted": out.get("accepted", []), "rejected": out.get("rejected", []),
               "delivered": out.get("delivered", []), "recovery": out.get("recovery", []),
               "launched": out.get("launched", []), "fatal": out.get("fatal"),
               "user_turns": utc, "state": st}
        report["cycles"].append(cyc)
        report["user_turn_counts"].append(utc)
        save()
        flag = ""
        if out.get("accepted"): flag += f" accepted={len(out['accepted'])}"
        if out.get("delivered"): flag += f" delivered={out['delivered']}"
        if out.get("rejected"): flag += f" rejected={[r.get('code') for r in out['rejected']]}"
        if out.get("fatal"): flag += f" FATAL={out['fatal']}"
        print(f"[cycle {i:>2}] turns={utc} tasks={st['tasks']} eff={st['effects']} "
              f"out={st['outbox']} acked={st['acked_outbox']} amb={st['unresolved_ambiguous_effects']}{flag}")
        if st["acked_outbox"] >= 2 and st["outbox"] >= 2:
            print("terminal condition reached: 2 outbox rows, both ACKED")
            break
        time.sleep(settle_seconds)

    # Durable assertions
    st = snapshot_state(coordinator.store)
    report["final_state"] = st
    rows = list(coordinator.store.connection.execute("SELECT * FROM outbox ORDER BY created_at"))
    report["outbox_rows"] = []
    for r in rows:
        env = json.loads(r["payload_json"])
        res = env["result"]
        report["outbox_rows"].append({
            "message_id": r["message_id"], "state": r["state"],
            "conversation_id": r["conversation_id"],
            "command_id": env["command_id"], "status": env["status"],
            "web_stdout": res["web_stdout"][:400],
            "web_stdout_truncated": res["web_stdout_truncated"],
            "web_stdout_sha256": res["web_stdout_sha256"],
            "web_stdout_digest_matches": wb.sha256_bytes(res["web_stdout"].encode()) == res["web_stdout_sha256"],
            "stdout_artifact": res["stdout_artifact"],
            "contains_agent_marker": AGENT_MARKER in res["web_stdout"],
        })
    report["final_user_turns"] = user_turn_count(transport)
    report["send_clicks_observed"] = report["final_user_turns"] - baseline_user_turns
    save()
    coordinator.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 40,
                  float(sys.argv[2]) if len(sys.argv) > 2 else 4.0))
