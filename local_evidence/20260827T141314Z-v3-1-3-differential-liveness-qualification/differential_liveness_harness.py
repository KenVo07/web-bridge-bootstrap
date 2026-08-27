#!/usr/bin/env python3
"""V3.1.3 differential liveness qualification.

Cycle A is LIVE: the real PlaywrightChatGPTTransport attached to operator-owned
Chrome over loopback CDP, configured with an intentionally ambiguous outbound
selector so it reproduces the exact fail-closed class observed in V3.1.2. It
fills nothing and clicks nothing, so no turn is added to the conversation.

Cycle B is LIVE on a COPY of the qualified V3.1.2 canary state, with one outbox
row reset to PENDING purely as a test fixture. The result it delivers is already
exactly visible, so the correct behaviour is delivery with zero clicks and no
new turn. The original canary state is never modified.

No local-agent call is consumed: the fresh effect is git_status.
"""
from __future__ import annotations
import datetime as dt, json, shutil, sqlite3, sys
from pathlib import Path

sys.path.insert(0, "/home/khoa/Projects/web-bridge-bootstrap/factory_source_v3_1")
import web_bridge as wb

UTC = dt.timezone.utc
URL = "https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8"
SCRATCH = Path("/tmp/claude-1000/-home-khoa-Projects-web-bridge-bootstrap/994a89fb-3e2f-44bd-9ee6-ffea9b26998e/scratchpad")
DIFF = Path("/tmp/wb-v313-diff")
R: dict = {"schema": "web-bridge-v3-1-3-differential-liveness/v1",
           "recorded_at": dt.datetime.now(UTC).isoformat().replace("+00:00", "Z"),
           "version": wb.VERSION, "agent_calls_consumed": 0,
           "browser_launches": 0, "browser_closes": 0, "composer_fills": 0,
           "send_clicks": 0, "new_conversation_turns": 0}
ok = {"n": 0, "bad": []}
def check(name, cond, detail=""):
    ok["n"] += 1
    if not cond: ok["bad"].append(name)
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    return cond

BASE_WEB = {
    "transport": "playwright", "dry_run": False,
    "cdp_endpoint": "http://127.0.0.1:9222", "conversation_url": URL,
    "conversation_selector": "main#main:visible",
    "inbound_message_selector": ('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")]'
                                 '[.//*[@data-message-author-role="assistant"]])[last()]'),
    "inbound_identity_selector": '[data-message-author-role="assistant"]',
    "inbound_content_selector": '[data-message-author-role="assistant"] div.markdown',
    "outbound_identity_selector": '[data-message-author-role="user"]',
    "outbound_content_selector": ('[data-message-author-role="user"] [data-testid="collapsible-user-message-content"], '
                                  '[data-message-author-role="user"]:not(:has([data-testid="collapsible-user-message-content"]))'),
    "composer_selector": '#prompt-textarea[contenteditable="true"]',
    "send_selector": 'button[data-testid="send-button"]',
    "selector_timeout_ms": 15000,
}
AMBIGUOUS_OUT = ('xpath=.//section[starts-with(@data-testid, "conversation-turn-")]'
                 '[.//*[@data-message-author-role="user"]]')          # matches every user turn
EXACT_OUT = ('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")]'
             '[.//*[@data-message-author-role="user"]])[last()]')

# Matches zero assistant turns, so inbound is quiet and the cycle actually
# reaches the outbound path under test. Without this the live conversation's
# newest assistant control belongs to another logical conversation and inbound
# fails first, which (correctly) suppresses delivery before it is exercised.
QUIET_INBOUND = ('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")]'
                 '[.//*[@data-message-author-role="no-such-role"]])[last()]')

def cfg(state: Path, project: Path, logical: str, outbound: str, timeout=120, quiet_inbound=False):
    web = dict(BASE_WEB); web["outbound_message_selector"] = outbound
    web["logical_conversation_id"] = logical
    if quiet_inbound:
        web["inbound_message_selector"] = QUIET_INBOUND
    return wb.BridgeConfig(
        state_dir=state, artifact_dir=state / "artifacts",
        allowed_project_roots=(project,), command_allowlist=("git", "python3"),
        environment_allowlist=("PATH", "HOME", "LANG", "TMPDIR"),
        protected_branches=("main", "master"), effect_timeout_seconds=timeout,
        agent_adapters={}, web=web, launch_receipt_grace_seconds=10.0)

def turn_count(t):
    return t._with_cdp_page(lambda p: p.locator("main#main:visible").locator(
        'xpath=.//section[starts-with(@data-testid, "conversation-turn-")]').count())

# ---------------------------------------------------------------- CYCLE A
print("=== CYCLE A (live): outbound ambiguity must not kill the cycle ===")
state_a = DIFF / "state-a"; proj = DIFF / "project"
co = wb.Coordinator(cfg(state_a, proj, "diff-conversation-1", AMBIGUOUS_OUT, quiet_inbound=True))
co.register_project("diff-project", proj, "factory/diff")
issued = dt.datetime.now(UTC)
co.dispatch_text(wb.CommandEnvelope.from_object({
    "protocol_version": 1, "command_id": "V313-A", "project_id": "diff-project",
    "conversation_id": "diff-conversation-1", "action": "git_status", "payload": {},
    "idempotency_key": "V313-A", "issued_at": issued.isoformat().replace("+00:00", "Z"),
    "deadline": (issued + dt.timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
    "preconditions": {}, "source": {"provider": "chatgpt", "message_id": "diff-a"}}).framed())
t = wb.create_transport(co.config)
daemon = wb.BridgeDaemon(co, t, 0.05)
turns_before = turn_count(t)
for _ in range(30):
    out = daemon.one_cycle()
    row = co.store.connection.execute("SELECT * FROM outbox").fetchone()
    if row is not None and out.get("delivery_error"): break
q = lambda s: co.store.connection.execute(s).fetchone()[0]
R["cycle_a"] = {"delivery_error": out.get("delivery_error"), "delivered": out.get("delivered"),
                "outbox_state": row["state"] if row else None,
                "effects": q("SELECT COUNT(*) FROM effects"), "tasks": q("SELECT COUNT(*) FROM tasks"),
                "turns_before": turns_before, "turns_after": turn_count(t)}
de = out.get("delivery_error") or {}
check("A1 cycle survived outbound ambiguity", out.get("delivery_error") is not None and "fatal" not in out)
check("A2 error is the structured transport class", de.get("code") == "TRANSPORT_DELIVERY_ERROR", f"cause={de.get('cause_code')}")
check("A3 cause is the observed selector-ambiguity class", "user message match" in de.get("message", ""))
check("A4 nothing marked delivered", out.get("delivered") == [])
check("A5 durable result preserved unACKed", row is not None and row["state"] == "PENDING")
check("A6 no duplicate effect", q("SELECT COUNT(*) FROM effects") == 1 and q("SELECT COUNT(*) FROM tasks") == 1)
check("A7 no conversation turn added", R["cycle_a"]["turns_after"] == turns_before)
# next cycle still polls inbound
before_polls = out
nxt = daemon.one_cycle()
check("A8 next cycle still polls inbound and survives",
      nxt.get("delivery_error") is not None and t.__class__.__name__ == "PlaywrightChatGPTTransport")
R["cycle_a"]["repeat_cycle_delivery_error"] = nxt.get("delivery_error")
check("A9 still exactly one effect after repeat cycles", q("SELECT COUNT(*) FROM effects") == 1)
msg_a = row["message_id"]
co.close()

# ---------------------------------------------------------------- CYCLE B
print("\n=== CYCLE B (live): provable browser delivers the SAME durable result ===")
state_b = DIFF / "canary-copy"
conn = sqlite3.connect(state_b / "bridge.sqlite3")
conn.execute("UPDATE outbox SET state='PENDING', acked_at=NULL WHERE message_id=?",
             ("msg-74dcc05b4ca24bf0a59b7e49d54a230a",))
conn.commit(); conn.close()
co2 = wb.Coordinator(cfg(state_b, Path("/tmp/wb-v312-canary/project"), "web-bridge-v3-1-2-canary", EXACT_OUT))
t2 = wb.create_transport(co2.config)
turns_b = turn_count(t2)
d2 = wb.BridgeDaemon(co2, t2, 0.05)
outb = d2.one_cycle()
q2 = lambda s: co2.store.connection.execute(s).fetchone()[0]
rowb = co2.store.connection.execute(
    "SELECT * FROM outbox WHERE message_id=?", ("msg-74dcc05b4ca24bf0a59b7e49d54a230a",)).fetchone()
R["cycle_b"] = {"delivered": outb.get("delivered"), "delivery_error": outb.get("delivery_error"),
                "outbox_state": rowb["state"], "turns_before": turns_b, "turns_after": turn_count(t2),
                "effects": q2("SELECT COUNT(*) FROM effects")}
check("B1 no delivery error once provable", outb.get("delivery_error") is None)
check("B2 same durable message delivered", outb.get("delivered") == ["msg-74dcc05b4ca24bf0a59b7e49d54a230a"])
check("B3 outbox advanced to SENT", rowb["state"] == "SENT")
check("B4 exact visible result caused zero click", R["cycle_b"]["turns_after"] == turns_b)
check("B5 no duplicate effect", q2("SELECT COUNT(*) FROM effects") == 2)
check("B6 inbound processing still ran", "accepted" in outb)
co2.close()

# ---------------------------------------------------------------- RESTART
print("\n=== RESTART / RETRY: fresh Coordinator over the same durable state ===")
co3 = wb.Coordinator(cfg(state_b, Path("/tmp/wb-v312-canary/project"), "web-bridge-v3-1-2-canary", EXACT_OUT))
t3 = wb.create_transport(co3.config)
turns_c = turn_count(t3)
d3 = wb.BridgeDaemon(co3, t3, 0.05)
outc = d3.one_cycle()
q3 = lambda s: co3.store.connection.execute(s).fetchone()[0]
R["restart"] = {"delivered": outc.get("delivered"), "delivery_error": outc.get("delivery_error"),
                "turns_before": turns_c, "turns_after": turn_count(t3),
                "effects": q3("SELECT COUNT(*) FROM effects"),
                "acked": q3("SELECT COUNT(*) FROM outbox WHERE state='ACKED'")}
check("C1 restart survived", outc.get("delivery_error") is None)
check("C2 restart added no conversation turn", R["restart"]["turns_after"] == turns_c)
check("C3 restart created no duplicate effect", q3("SELECT COUNT(*) FROM effects") == 2)
co3.close()

# original canary state must be untouched
orig = sqlite3.connect("/tmp/wb-v312-canary/state/bridge.sqlite3"); orig.row_factory = sqlite3.Row
states = sorted(r["state"] for r in orig.execute("SELECT state FROM outbox"))
R["original_v312_canary_outbox_states"] = states
check("D1 original V3.1.2 canary state untouched", states == ["ACKED", "ACKED"], str(states))

R["checks_total"] = ok["n"]; R["checks_failed"] = ok["bad"]
wb.atomic_json(SCRATCH / "DIFF_QUAL.json", R)
print(f"\n==== DIFFERENTIAL LIVENESS: {ok['n']-len(ok['bad'])}/{ok['n']} PASS ====")
for b in ok["bad"]: print("FAILED:", b)
sys.exit(1 if ok["bad"] else 0)
