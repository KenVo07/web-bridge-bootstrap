"""Independent probe for review items D (retry idempotency), E (conflict),
G (selector failure suppresses delivery for the cycle), 11/12."""
from __future__ import annotations
import sys, json, tempfile, datetime as dt
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import web_bridge as wb

UTC = dt.timezone.utc
R = []
def check(item, name, ok, detail=""):
    R.append((item, name, ok)); print(f"[{'PASS' if ok else 'FAIL'}] {item} {name} {detail}")

PROFILE = {
    "cdp_endpoint": "http://127.0.0.1:9222", "conversation_url": "https://x/c/1",
    "conversation_selector": "#conv", "inbound_message_selector": "#in",
    "inbound_identity_selector": "#inid", "inbound_content_selector": "#inc",
    "outbound_message_selector": "#out", "outbound_identity_selector": "#outid",
    "outbound_content_selector": "#outc", "logical_conversation_id": "conversation-1",
    "composer_selector": "#composer", "send_selector": "#send",
}

def framed(message_id, conversation_id="conversation-1", body_extra=None):
    env = {"protocol_version": 1, "message_id": message_id, "task_id": "task-1",
           "command_id": "cmd-1", "project_id": "project-1",
           "conversation_id": conversation_id, "status": "SUCCEEDED",
           "result": body_extra or {"web_stdout": "AGENT-OUT"}, "ack_token": "ack-1",
           "created_at": wb.utcnow()}
    return f"{wb.RESULT_BEGIN}\n{wb.canonical_json(env)}\n{wb.RESULT_END}"


class Loc:
    def __init__(self, page, sel): self.page, self.sel = page, sel
    def count(self): return self.page.counts.get(self.sel, 0)
    def locator(self, sel): return Loc(self.page, sel)
    def wait_for(self, **k): pass
    def fill(self, text): self.page.filled = text
    def click(self):
        self.page.clicks += 1
        if self.sel == "#send": self.page.visible = self.page.filled
    def inner_text(self): return self.page.visible
    def get_attribute(self, a):
        return {"data-message-id": "pm-out", "data-message-author-role": "user"}[a]

class Page:
    def __init__(self, visible="", counts=None):
        self.visible, self.clicks, self.filled = visible, 0, None
        self.counts = counts or {"#conv":1,"#out":1,"#outid":1,"#outc":1,"#composer":1,"#send":1}
    def locator(self, sel): return Loc(self, sel)
    def wait_for_timeout(self, ms): pass

def transport(page):
    t = wb.PlaywrightChatGPTTransport(PROFILE, dry_run=False)
    t._with_cdp_page = lambda op: op(page)
    return t

# ---- D: exact already-visible durable result => ZERO clicks
f1 = framed("msg-1")
page = Page(visible=f1)
t = transport(page); t.deliver("msg-1", f1)
check("D", "exact visible result causes zero click", page.clicks == 0, f"(clicks={page.clicks})")

# ---- D: crash after click before mark_sent -> restart must not re-click
page2 = Page(visible="")
t2 = transport(page2); t2.deliver("msg-1", f1)
first = page2.clicks
t2.deliver("msg-1", f1)   # simulated restart, DB still PENDING
check("D", "first delivery clicks exactly once", first == 1, f"(clicks={first})")
check("D", "restart after click causes no second click", page2.clicks == 1, f"(clicks={page2.clicks})")

# ---- E: same message identity, conflicting visible content => fail closed
conflicting = framed("msg-1", body_extra={"web_stdout": "TAMPERED-DIFFERENT"})
page3 = Page(visible=conflicting)
t3 = transport(page3)
try:
    t3.deliver("msg-1", f1); ok = False
except wb.StateError: ok = True
check("E", "conflicting visible same-identity fails closed", ok, f"(clicks={page3.clicks})")
check("E", "no click issued on conflict", page3.clicks == 0)

# ---- E: malformed visible frame carrying the identity => fail closed
page4 = Page(visible=f"{wb.RESULT_BEGIN}\nnot-json msg-1\n{wb.RESULT_END}")
t4 = transport(page4)
try:
    t4.deliver("msg-1", f1); ok = False
except (wb.StateError, wb.ContractError): ok = True
check("E", "malformed visible frame with identity fails closed", ok)

# ---- 10: result for wrong logical conversation refused before composer touch
page5 = Page(visible="")
t5 = transport(page5)
try:
    t5.deliver("msg-9", framed("msg-9", conversation_id="conversation-9")); ok = False
except wb.ContractError: ok = True
check("10", "wrong-conversation result refused before composer", ok and page5.clicks == 0)

# ---- 11: framed message_id must match durable delivery identity
page6 = Page(visible="")
t6 = transport(page6)
try:
    t6.deliver("msg-2", f1); ok = False
except wb.ContractError: ok = True
check("11", "message_id mismatch refused", ok and page6.clicks == 0)

# ---- G/12: ambiguous outbound selector stops delivery, never half-trusted
page7 = Page(visible=f1, counts={"#conv":1,"#out":2,"#outid":1,"#outc":1,"#composer":1,"#send":1})
t7 = transport(page7)
try:
    t7.deliver("msg-1", f1); ok = False
except wb.StateError: ok = True
check("G/12", "ambiguous outbound selector fails closed", ok and page7.clicks == 0)

# ---- G/12: inbound selector failure suppresses browser delivery for the cycle
class ExplodingTransport:
    def __init__(self): self.delivered = []
    def poll_controls(self, limit=100): raise wb.StateError("expected exactly one inbound message match; got 3")
    def deliver(self, mid, framed): self.delivered.append(mid)

with tempfile.TemporaryDirectory() as td:
    import subprocess
    base = Path(td); root = base / "repo"; root.mkdir()
    for a in (["init"],["config","user.email","a@b.invalid"],["config","user.name","p"]):
        subprocess.run(["git","-C",str(root),*a],capture_output=True)
    (root/"README.md").write_text("s\n")
    for a in (["add","README.md"],["commit","-m","s"],["checkout","-b","factory/test"]):
        subprocess.run(["git","-C",str(root),*a],capture_output=True)
    conf = wb.BridgeConfig(
        state_dir=base/"state", artifact_dir=base/"state"/"artifacts",
        allowed_project_roots=(root.resolve(),),
        command_allowlist=(Path(sys.executable).name,"python3"),
        environment_allowlist=("PATH","HOME"), protected_branches=("main","master"),
        effect_timeout_seconds=30, agent_adapters={}, web={"transport":"spool","dry_run":True})
    co = wb.Coordinator(conf); co.register_project("project-1", root, "factory/test")
    issued = dt.datetime.now(UTC)
    co.dispatch_text(wb.CommandEnvelope.from_object({
        "protocol_version":1,"command_id":"cmd-1","project_id":"project-1",
        "conversation_id":"conversation-1","action":"run_argv",
        "payload":{"argv":[Path(sys.executable).name,"-c","print('ok')"]},
        "idempotency_key":"idem-1","issued_at":issued.isoformat().replace("+00:00","Z"),
        "deadline":(issued+dt.timedelta(hours=1)).isoformat().replace("+00:00","Z"),
        "preconditions":{},"source":{"provider":"chatgpt","message_id":"m-1"}}).framed())
    bad = ExplodingTransport()
    d = wb.BridgeDaemon(co, bad, 0.05)
    for _ in range(30): out = d.one_cycle()
    pend = co.store.connection.execute(
        "SELECT COUNT(*) n FROM outbox WHERE state='PENDING'").fetchone()["n"]
    check("G/12", "inbound selector failure suppresses delivery this cycle",
          bad.delivered == [], f"(delivered={bad.delivered})")
    check("G/12", "selector failure surfaced as rejection", any(
        "inbound message match" in r.get("message","") for r in out["rejected"]))
    check("G/12", "durable result retained as PENDING, not lost", pend >= 1, f"(pending={pend})")
    co.close()

bad_n = [x for x in R if not x[2]]
print(f"\n==== BROWSER DELIVERY PROBE: {len(R)-len(bad_n)}/{len(R)} PASS ====")
for b in bad_n: print("FAILED:", b)
sys.exit(1 if bad_n else 0)
