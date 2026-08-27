const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

(async () => {
  const runtime = process.env.WB_STAGE_G_RUNTIME;
  const framed = fs.readFileSync(path.join(runtime, 'framed_result.txt'), 'utf8');
  const prepared = JSON.parse(fs.readFileSync(process.env.WB_PREPARED_EVIDENCE, 'utf8'));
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
  const urlBefore = page.url();
  if (urlBefore !== 'https://chatgpt.com/') {
    throw new Error(`live canary must start from disposable new-chat URL, observed ${urlBefore}`);
  }
  const visibleMain = page.locator('main:visible');
  const visibleForm = visibleMain.locator('form:visible');
  const composer = visibleForm.locator('#prompt-textarea[contenteditable="true"]');
  const turns = visibleMain.locator('[data-testid^="conversation-turn-"]');
  if (await visibleMain.count() !== 1 || await visibleForm.count() !== 1 || await composer.count() !== 1) {
    throw new Error('main/form/composer scope is not unique');
  }

  const turnsBefore = await turns.count();
  await composer.fill(framed);
  const send = visibleForm.locator('button[data-testid="send-button"]:visible');
  const sendCount = await send.count();
  if (sendCount !== 1) throw new Error(`send selector expected one match, observed ${sendCount}`);

  const clickedAt = new Date().toISOString();
  await send.click();
  await page.waitForURL(/https:\/\/chatgpt\.com\/c\/[A-Za-z0-9-]+/, { timeout: 30000 });

  const markerTurn = turns.filter({ hasText: prepared.marker });
  await markerTurn.first().waitFor({ state: 'visible', timeout: 30000 });
  const markerTurnCount = await markerTurn.count();
  const markerTurnAttributes = await markerTurn.first().evaluate((element) => ({
    tag: element.tagName.toLowerCase(),
    data_testid: element.getAttribute('data-testid'),
    role: element.getAttribute('role'),
    visible: Boolean(element.offsetWidth || element.offsetHeight || element.getClientRects().length),
  }));

  const evidence = {
    schema: 'web-bridge-cdp-live-outbound/v1',
    observed_at: new Date().toISOString(),
    clicked_at: clickedAt,
    cdp_endpoint: 'http://127.0.0.1:9222',
    url_before: urlBefore,
    url_after: page.url(),
    message_id: prepared.message_id,
    payload_message_id: prepared.payload_message_id,
    marker: prepared.marker,
    framed_result_sha256: crypto.createHash('sha256').update(framed).digest('hex'),
    scope_counts: {
      chatgpt_pages: chatPages.length,
      visible_main: await visibleMain.count(),
      visible_form: await visibleForm.count(),
      composer: await composer.count(),
      send_before_click: sendCount,
    },
    turns_before: turnsBefore,
    turns_after: await turns.count(),
    marker_turn_count: markerTurnCount,
    marker_turn_attributes: markerTurnAttributes,
    send_clicks: 1,
    provider_ui_delivery_observed: markerTurnCount === 1,
    browser_closed_or_relaunched: false,
    acknowledgement_inferred_from_ui: false,
    browser_storage_read: false,
    cookies_read_or_copied: false,
  };
  fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(evidence, null, 2)}\n`, { mode: 0o600 });
  process.stdout.write(`${JSON.stringify(evidence, null, 2)}\n`);
  process.exit(evidence.provider_ui_delivery_observed ? 0 : 2);
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exit(1);
});
