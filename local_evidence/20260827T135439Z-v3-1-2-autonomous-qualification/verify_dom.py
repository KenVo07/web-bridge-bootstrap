"""Read-only: what is actually visible in the conversation now."""
import sys, json
sys.path.insert(0, "/home/khoa/Projects/web-bridge-bootstrap/factory_source_v3_1")
sys.path.insert(0, "/tmp/claude-1000/-home-khoa-Projects-web-bridge-bootstrap/994a89fb-3e2f-44bd-9ee6-ffea9b26998e/scratchpad")
import web_bridge as wb
from canary import WEB, CFG
t = wb.create_transport(CFG)

def op(page):
    conv = page.locator("main#main:visible")
    turns = conv.locator('xpath=.//section[starts-with(@data-testid, "conversation-turn-")]')
    n = turns.count()
    rows = []
    for i in range(n):
        s = turns.nth(i)
        role = s.get_attribute("data-turn")
        txt = s.inner_text()
        rows.append({
            "index": i, "role": role, "len": len(txt),
            "has_result_frame": wb.RESULT_BEGIN in txt and wb.RESULT_END in txt,
            "has_control_frame": wb.CONTROL_BEGIN in txt and wb.CONTROL_END in txt,
            "msg9f68": "msg-9f689376ddd748028da571930e46bfd1" in txt,
            "msg74dc": "msg-74dcc05b4ca24bf0a59b7e49d54a230a" in txt,
        })
    return n, rows

n, rows = t._with_cdp_page(op)
print("total conversation turns =", n)
for r in rows: print(" ", json.dumps(r))
print("\nuser turns:", sum(1 for r in rows if r["role"] == "user"))
print("result-1 visible:", any(r["msg9f68"] for r in rows))
print("result-2 visible:", any(r["msg74dc"] for r in rows))
