const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

(async () => {
  const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
  const url = 'https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8';
  const pages = browser.contexts().flatMap((context) => context.pages()).filter((page) => page.url() === url);
  if (pages.length !== 1) throw new Error(`expected one page, got ${pages.length}`);
  const conversation = pages[0].locator('main#main:visible');
  const message = conversation.locator('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")][.//*[@data-message-author-role="user"]])[last()]');
  const content = message.locator('[data-message-author-role="user"]');
  if (await conversation.count() !== 1 || await message.count() !== 1 || await content.count() !== 1) {
    throw new Error('selector scope is not exactly 1/1/1');
  }
  const text = (await content.innerText()).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const result = {
    schema: 'web-bridge-cdp-scoped-canary-text/v1',
    observed_at: new Date().toISOString(),
    cdp_endpoint: 'http://127.0.0.1:9222',
    observed_url: pages[0].url(),
    conversation_match_count: 1,
    message_match_count: 1,
    content_match_count: 1,
    provider_message_id: await content.getAttribute('data-message-id'),
    author_role: await content.getAttribute('data-message-author-role'),
    exact_scoped_canary_text: text,
    text_length: text.length,
    send_clicks: 0,
    page_reloaded: false,
    browser_closed_or_relaunched: false,
    browser_storage_read: false,
    cookies_read_or_copied: false,
  };
  fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(result, null, 2)}\n`, { mode: 0o600 });
  process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
  process.exit(0);
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exit(1);
});
