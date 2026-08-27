"""Step 13: reload + extra daemon cycles + explicit idempotent redelivery.

Click evidence is taken from the DOM directly: one send click for a given
durable message_id would produce one additional user turn containing that id.
Counting occurrences of the id across all turns is therefore an exact,
instrumentation-free duplicate-click detector.
"""
import sys, json, datetime as dt
from pathlib import Path
sys.path.insert(0, "/home/khoa/Projects/web-bridge-bootstrap/factory_source_v3_1")
sys.path.insert(0, "/tmp/claude-1000/-home-khoa-Projects-web-bridge-bootstrap/994a89fb-3e2f-44bd-9ee6-ffea9b26998e/scratchpad")
import web_bridge as wb
from canary import WEB, CFG, PROJECT_ID, ROOT, snapshot_state

UTC = dt.timezone.utc
MSG1 = "msg-9f689376ddd748028da571930e46bfd1"
MSG2 = "msg-74dcc05b4ca24bf0a59b7e49d54a230a"
rep = {"schema": "web-bridge-v3-1-2-step13/v1",
       "recorded_at": dt.datetime.now(UTC).isoformat().replace("+00:00", "Z"),
       "page_reloads": 0, "browser_launches": 0, "browser_closes": 0}

coordinator = wb.Coordinator(CFG)
coordinator.register_project(PROJECT_ID, ROOT / "project", "factory/canary")
t = wb.create_transport(CFG)

def occurrences(page=None):
    def op(page):
        conv = page.locator("main#main:visible")
        turns = conv.locator('xpath=.//section[starts-with(@data-testid, "conversation-turn-")]')
        n = turns.count(); c1 = c2 = users = 0
        for i in range(n):
            txt = turns.nth(i).inner_text()
            if turns.nth(i).get_attribute("data-turn") == "user": users += 1
            if MSG1 in txt: c1 += 1
            if MSG2 in txt: c2 += 1
        return {"turns": n, "user_turns": users, "result1_occurrences": c1, "result2_occurrences": c2}
    return t._with_cdp_page(op)

rep["before"] = occurrences()
rep["state_before"] = snapshot_state(coordinator.store)
print("before reload:", json.dumps(rep["before"]))

# --- deliberate one-time reload, as the runbook's step 13 requires ---
t._with_cdp_page(lambda p: (p.reload(wait_until="domcontentloaded"), p.wait_for_timeout(4000)))
rep["page_reloads"] = 1
rep["after_reload"] = occurrences()
print("after reload :", json.dumps(rep["after_reload"]))

# --- additional real daemon cycles ---
daemon = wb.BridgeDaemon(coordinator, t, 1.0)
cycles = []
for i in range(3):
    try:
        out = daemon.one_cycle()
        cycles.append({"cycle": i, "accepted": out.get("accepted", []),
                       "rejected": [r.get("code") for r in out.get("rejected", [])],
                       "delivered": out.get("delivered", []),
                       "recovery": [o.get("decision") for o in out.get("recovery", [])]})
    except Exception as exc:
        cycles.append({"cycle": i, "fatal": f"{exc.__class__.__name__}: {exc}"})
    print(f"  extra cycle {i}: {json.dumps(cycles[-1])[:200]}")
rep["extra_cycles"] = cycles
rep["after_cycles"] = occurrences()
rep["state_after_cycles"] = snapshot_state(coordinator.store)
print("after cycles :", json.dumps(rep["after_cycles"]))

# --- explicit idempotent redelivery of the newest durable result ---
row = coordinator.store.connection.execute(
    "SELECT * FROM outbox WHERE message_id=?", (MSG2,)).fetchone()
framed = f"{wb.RESULT_BEGIN}\n{wb.canonical_json(json.loads(row['payload_json']))}\n{wb.RESULT_END}"
state = t._with_cdp_page(lambda p: t._outbound_state(p, MSG2, framed))
rep["outbound_state_for_result2"] = state
print("outbound_state(result2) =", state)
before = occurrences()
t.deliver(MSG2, framed)          # must return without clicking
after = occurrences()
rep["redelivery_before"] = before
rep["redelivery_after"] = after
rep["redelivery_additional_clicks"] = after["result2_occurrences"] - before["result2_occurrences"]
print(f"redelivery additional clicks = {rep['redelivery_additional_clicks']}")

rep["DUPLICATE_BROWSER_RESULT_CLICKS"] = (
    0 if (rep["after_cycles"]["result1_occurrences"] == 1
          and rep["after_cycles"]["result2_occurrences"] == 1
          and rep["redelivery_additional_clicks"] == 0) else "NONZERO")
rep["IDEMPOTENT_BROWSER_DELIVERY"] = "PASS" if (
    state == "EXACT" and rep["redelivery_additional_clicks"] == 0) else "FAIL"
wb.atomic_json(Path("STEP13.json"), rep)
print("\nDUPLICATE_BROWSER_RESULT_CLICKS =", rep["DUPLICATE_BROWSER_RESULT_CLICKS"])
print("IDEMPOTENT_BROWSER_DELIVERY     =", rep["IDEMPOTENT_BROWSER_DELIVERY"])
coordinator.close()
