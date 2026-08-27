"""Read-only selector qualification against the operator-owned conversation.
Attaches over CDP. Never launches, closes, navigates, or reads cookies/storage.
Never installs an observer. Prints only structural counts and marker presence.
"""
from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"
URL = "https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8"
CONV = "main#main:visible"
IN_MSG = ('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")]'
          '[.//*[@data-message-author-role="assistant"]])[last()]')
IN_ID = '[data-message-author-role="assistant"]'
IN_CONTENT = '[data-message-author-role="assistant"] [data-message-content-root="true"]'
OUT_MSG = ('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")]'
           '[.//*[@data-message-author-role="user"]])[last()]')
OUT_ID = '[data-message-author-role="user"]'
OUT_CONTENT = ('[data-message-author-role="user"] [data-testid="collapsible-user-message-content"], '
               '[data-message-author-role="user"]:not(:has([data-testid="collapsible-user-message-content"]))')
COMPOSER = '#prompt-textarea[contenteditable="true"]'
SEND = 'button[data-testid="send-button"]'
DISCLOSURE_CANDIDATES = [
    "button[data-testid='assistant-message-disclosure']",
    "button:has-text('Show more')",
]

with sync_playwright() as p:
    b = p.chromium.connect_over_cdp(CDP)
    pages = [pg for c in b.contexts for pg in c.pages if pg.url == URL]
    print(f"page_match_count = {len(pages)}")
    assert len(pages) == 1, "expected exactly one configured page"
    pg = pages[0]
    conv = pg.locator(CONV)
    print(f"conversation_match_count = {conv.count()}")
    assert conv.count() == 1

    for label, msg, ident, content in (
        ("INBOUND(assistant)", IN_MSG, IN_ID, IN_CONTENT),
        ("OUTBOUND(user)", OUT_MSG, OUT_ID, OUT_CONTENT),
    ):
        m = conv.locator(msg)
        mc = m.count()
        print(f"\n[{label}] message_match_count = {mc}")
        if mc != 1:
            continue
        i = m.locator(ident); c = m.locator(content)
        print(f"[{label}] identity_match_count = {i.count()}")
        print(f"[{label}] content_match_count  = {c.count()}")
        if i.count() == 1:
            print(f"[{label}] data-message-id          = {i.get_attribute('data-message-id')}")
            print(f"[{label}] data-message-author-role = {i.get_attribute('data-message-author-role')}")
        if c.count() == 1:
            t = c.inner_text()
            print(f"[{label}] content_len = {len(t)}")
            print(f"[{label}] has CONTROL frame = {'<<<WEB_BRIDGE_CONTROL_V1>>>' in t}")
            print(f"[{label}] has RESULT frame  = {'<<<WEB_BRIDGE_RESULT_V1>>>' in t}")
            print(f"[{label}] first 120 chars   = {t[:120]!r}")
        for d in DISCLOSURE_CANDIDATES:
            try: print(f"[{label}] disclosure {d!r} -> {m.locator(d).count()}")
            except Exception as e: print(f"[{label}] disclosure {d!r} -> error {e.__class__.__name__}")

    print(f"\ncomposer_match_count = {pg.locator(COMPOSER).count()}")
    print(f"send_match_count     = {pg.locator(SEND).count()}")
