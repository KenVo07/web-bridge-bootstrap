const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

(async () => {
  const outbound = JSON.parse(fs.readFileSync(process.env.WB_OUTBOUND_EVIDENCE, 'utf8'));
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
  if (!/^https:\/\/chatgpt\.com\/c\/[A-Za-z0-9:-]+$/.test(page.url())) {
    throw new Error(`unexpected pre-reload conversation URL ${page.url()}`);
  }

  const turnsBefore = page.locator('main:visible [data-testid^="conversation-turn-"]');
  const markerBefore = turnsBefore
    .filter({ has: page.locator('[data-message-author-role="user"]') })
    .filter({ hasText: outbound.marker });
  const before = {
    url: page.url(),
    initial_delivery_url: outbound.url_after,
    provider_locator_replaced: page.url() !== outbound.url_after,
    turns: await turnsBefore.count(),
    marker_turns: await markerBefore.count(),
  };
  if (before.marker_turns !== 1) {
    throw new Error(`expected one marker turn before reload, observed ${before.marker_turns}`);
  }

  await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(5000);
  const visibleMain = page.locator('main:visible');
  const visibleForm = visibleMain.locator('form:visible');
  const composer = visibleForm.locator('#prompt-textarea[contenteditable="true"]');
  const turnsAfter = visibleMain.locator('[data-testid^="conversation-turn-"]');
  const markerAfter = turnsAfter
    .filter({ has: page.locator('[data-message-author-role="user"]') })
    .filter({ hasText: outbound.marker });

  const evidence = {
    schema: 'web-bridge-cdp-reload-no-duplicate/v1',
    observed_at: new Date().toISOString(),
    cdp_endpoint: 'http://127.0.0.1:9222',
    message_id: outbound.message_id,
    marker: outbound.marker,
    before_reload: before,
    after_reload: {
      url: page.url(),
      visible_main: await visibleMain.count(),
      visible_form: await visibleForm.count(),
      composer: await composer.count(),
      turns: await turnsAfter.count(),
      marker_turns: await markerAfter.count(),
    },
    url_retained_across_explicit_reload: page.url() === before.url,
    marker_retained_once: await markerAfter.count() === 1,
    send_clicks: 0,
    browser_closed_or_relaunched: false,
    acknowledgement_inferred_from_ui: false,
    browser_storage_read: false,
    cookies_read_or_copied: false,
  };
  fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(evidence, null, 2)}\n`, { mode: 0o600 });
  process.stdout.write(`${JSON.stringify(evidence, null, 2)}\n`);
  process.exit(evidence.url_retained_across_explicit_reload && evidence.marker_retained_once ? 0 : 2);
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exit(1);
});
