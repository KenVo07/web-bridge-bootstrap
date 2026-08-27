const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

(async () => {
  const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
  const url = 'https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8';
  const pages = browser.contexts().flatMap((context) => context.pages()).filter((page) => page.url() === url);
  if (pages.length !== 1) throw new Error(`expected one page, got ${pages.length}`);
  const message = pages[0].locator('main#main:visible')
    .locator('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")][.//*[@data-message-author-role="user"]])[last()]');
  const identity = message.locator('[data-message-author-role="user"]');
  const content = message.locator(
    '[data-message-author-role="user"] [data-testid="collapsible-user-message-content"], '
    + '[data-message-author-role="user"]:not(:has([data-testid="collapsible-user-message-content"]))',
  );
  const text = await content.count() === 1 ? (await content.innerText()).replace(/\r\n/g, '\n').replace(/\r/g, '\n') : '';
  const result = {
    schema: 'web-bridge-cdp-inbound-content-correction/v1',
    observed_at: new Date().toISOString(),
    cdp_endpoint: 'http://127.0.0.1:9222',
    observed_url: pages[0].url(),
    page_match_count: pages.length,
    message_match_count: await message.count(),
    identity_match_count: await identity.count(),
    content_match_count: await content.count(),
    provider_message_id_present: await identity.count() === 1
      ? Boolean(await identity.getAttribute('data-message-id')) : false,
    command_begin_count: text.split('<<<WEB_BRIDGE_COMMAND_V1>>>').length - 1,
    command_end_count: text.split('<<<END_WEB_BRIDGE_COMMAND_V1>>>').length - 1,
    disclosure_control_excluded: !text.includes('Show more'),
    non_whitespace_after_end: text.includes('<<<END_WEB_BRIDGE_COMMAND_V1>>>')
      ? text.split('<<<END_WEB_BRIDGE_COMMAND_V1>>>').slice(1).join('<<<END_WEB_BRIDGE_COMMAND_V1>>>').trim()
      : null,
    message_text_recorded: false,
    send_clicks: 0,
    page_reloaded: false,
    browser_closed_or_relaunched: false,
    browser_storage_read: false,
    cookies_read_or_copied: false,
  };
  fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(result, null, 2)}\n`, { mode: 0o600 });
  process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
  process.exit(
    result.message_match_count === 1 && result.identity_match_count === 1
    && result.content_match_count === 1 && result.provider_message_id_present
    && result.command_begin_count === 1 && result.command_end_count === 1
    && result.disclosure_control_excluded && result.non_whitespace_after_end === '' ? 0 : 2
  );
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exit(1);
});
