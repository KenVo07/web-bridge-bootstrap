const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

const expectedUrl = 'https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8';
const conversationSelector = 'main#main:visible';
const messageSelector = 'xpath=(.//section[starts-with(@data-testid, "conversation-turn-")][.//*[@data-message-author-role="user"]])[last()]';
const contentSelector = '[data-message-author-role="user"]';

(async () => {
  const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
  const pages = browser.contexts().flatMap((context) => context.pages())
    .filter((page) => page.url() === expectedUrl);
  const result = {
    schema: 'web-bridge-cdp-inbound-selector-correction/v1',
    observed_at: new Date().toISOString(),
    cdp_endpoint: 'http://127.0.0.1:9222',
    expected_url: expectedUrl,
    page_match_count: pages.length,
    conversation_selector: conversationSelector,
    inbound_message_selector: messageSelector,
    inbound_content_selector: contentSelector,
    message_text_read: false,
    send_clicks: 0,
    page_reloaded: false,
    browser_closed_or_relaunched: false,
    browser_storage_read: false,
    cookies_read_or_copied: false,
  };
  if (pages.length === 1) {
    const conversation = pages[0].locator(conversationSelector);
    const message = conversation.locator(messageSelector);
    const content = message.locator(contentSelector);
    result.observed_url = pages[0].url();
    result.conversation_match_count = await conversation.count();
    result.message_match_count = await message.count();
    result.content_match_count = await content.count();
    result.message_testid = result.message_match_count === 1
      ? await message.getAttribute('data-testid') : null;
    result.author_role = result.content_match_count === 1
      ? await content.getAttribute('data-message-author-role') : null;
    result.provider_message_id_present = result.content_match_count === 1
      ? Boolean(await content.getAttribute('data-message-id')) : false;
  }
  fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(result, null, 2)}\n`, { mode: 0o600 });
  process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
  process.exit(result.page_match_count === 1
    && result.conversation_match_count === 1
    && result.message_match_count === 1
    && result.content_match_count === 1
    && result.author_role === 'user' ? 0 : 2);
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exit(1);
});
