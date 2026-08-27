import sys, json, sqlite3
sys.path.insert(0, "/home/khoa/Projects/web-bridge-bootstrap/factory_source_v3_1")
sys.path.insert(0, "/tmp/claude-1000/-home-khoa-Projects-web-bridge-bootstrap/994a89fb-3e2f-44bd-9ee6-ffea9b26998e/scratchpad")
import web_bridge as wb
from canary import WEB, CFG
t = wb.create_transport(CFG)

def op(page):
    conv = page.locator("main#main:visible")
    turns = conv.locator('xpath=.//section[starts-with(@data-testid, "conversation-turn-")]')
    n = turns.count(); out = []
    for i in range(n):
        s = turns.nth(i); txt = s.inner_text()
        out.append({"i": i, "role": s.get_attribute("data-turn"), "len": len(txt),
                    "control": txt.count(wb.CONTROL_BEGIN),
                    "result": txt.count(wb.RESULT_BEGIN)})
    return out
turns = t._with_cdp_page(op)
print("=== rendered conversation ===")
for r in turns: print(" ", json.dumps(r))
ac = [r for r in turns if r["role"] == "assistant" and r["control"] == 1]
print(f"\nassistant turns carrying exactly one control frame = {len(ac)}")
print(f"user turns carrying exactly one result frame        = "
      f"{len([r for r in turns if r['role']=='user' and r['result']==1])}")

c = sqlite3.connect("/tmp/wb-v312-canary/state/bridge.sqlite3"); c.row_factory = sqlite3.Row
q = lambda s: c.execute(s).fetchone()[0]
final = {
  "tasks": q("SELECT COUNT(*) FROM tasks"),
  "effects": q("SELECT COUNT(*) FROM effects"),
  "outbox": q("SELECT COUNT(*) FROM outbox"),
  "acked_outbox": q("SELECT COUNT(*) FROM outbox WHERE state='ACKED'"),
  "duplicate_effects": q("SELECT COUNT(*) FROM effects") - q("SELECT COUNT(DISTINCT effect_key) FROM effects"),
  "unresolved_ambiguous_effects": q("SELECT COUNT(*) FROM effects WHERE state='AMBIGUOUS'"),
  "distinct_command_ids": q("SELECT COUNT(DISTINCT command_id) FROM tasks"),
  "effect_attempts": [dict(r) for r in c.execute("SELECT effect_key,state,attempt FROM effects")],
}
print("\n=== durable final state ===")
print(json.dumps(final, indent=2, sort_keys=True))
print("\ntask command_ids:", [r["command_id"] for r in c.execute("SELECT command_id FROM tasks")])
