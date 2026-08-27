const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

async function attributes(locator) {
  const count = await locator.count();
  const items = [];
  for (let index = 0; index < count; index += 1) {
    items.push(await locator.nth(index).evaluate((element) => ({
      tag: element.tagName.toLowerCase(),
      id: element.id || null,
      data_testid: element.getAttribute('data-testid'),
      data_message_id: element.getAttribute('data-message-id'),
      data_message_author_role: element.getAttribute('data-message-author-role'),
      role: element.getAttribute('role'),
      visible: Boolean(element.offsetWidth || element.offsetHeight || element.getClientRects().length),
    })));
  }
  return { count, items };
}

(async () => {
  const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
  const chatPages = browser.contexts()
    .flatMap((context) => context.pages())
    .filter((page) => {
      try {
        return new URL(page.url()).hostname === 'chatgpt.com';
      } catch {
        return false;
      }
    });
  if (chatPages.length !== 1) throw new Error(`expected one ChatGPT page, observed ${chatPages.length}`);
  const page = chatPages[0];
  const conversation = page.locator('main#main:visible');
  const turns = conversation.locator('[data-testid^="conversation-turn-"]');
  const assistantTurns = turns.filter({ has: page.locator('[data-message-author-role="assistant"]') });
  const userTurns = turns.filter({ has: page.locator('[data-message-author-role="user"]') });

  const evidence = {
    schema: 'web-bridge-cdp-inbound-attribute-probe/v1',
    observed_at: new Date().toISOString(),
    cdp_endpoint: 'http://127.0.0.1:9222',
    observed_url: page.url(),
    conversation: await attributes(conversation),
    turns: await attributes(turns),
    assistant_turns: await attributes(assistantTurns),
    assistant_content_nodes: await attributes(assistantTurns.locator('[data-message-author-role="assistant"]')),
    assistant_message_id_nodes: await attributes(assistantTurns.locator('[data-message-id]')),
    user_turns: await attributes(userTurns),
    user_content_nodes: await attributes(userTurns.locator('[data-message-author-role="user"]')),
    user_message_id_nodes: await attributes(userTurns.locator('[data-message-id]')),
    message_text_read: false,
    send_clicks: 0,
    page_reloaded: false,
    browser_closed_or_relaunched: false,
    browser_storage_read: false,
    cookies_read_or_copied: false,
  };
  fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(evidence, null, 2)}\n`, { mode: 0o600 });
  process.stdout.write(`${JSON.stringify(evidence, null, 2)}\n`);
  process.exit(0);
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exit(1);
});
