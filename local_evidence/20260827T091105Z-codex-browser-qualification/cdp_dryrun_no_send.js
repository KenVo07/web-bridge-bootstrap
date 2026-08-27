const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

const marker = 'WEB_BRIDGE_DRYRUN_20260827T091200Z_NO_SEND';

async function elementAttributes(locator) {
  return locator.evaluate((element) => ({
    tag: element.tagName.toLowerCase(),
    type: element.getAttribute('type'),
    aria_label: element.getAttribute('aria-label'),
    data_testid: element.getAttribute('data-testid'),
    visible: Boolean(element.offsetWidth || element.offsetHeight || element.getClientRects().length),
  }));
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
  const urlBefore = page.url();
  const visibleMain = page.locator('main:visible');
  const visibleForm = visibleMain.locator('form:visible');
  const composer = visibleForm.locator('#prompt-textarea[contenteditable="true"]');
  const turns = visibleMain.locator('[data-testid^="conversation-turn-"]');
  if (await visibleMain.count() !== 1 || await visibleForm.count() !== 1 || await composer.count() !== 1) {
    throw new Error('main/form/composer scope is not unique');
  }

  const turnsBefore = await turns.count();
  await composer.fill(marker);
  await page.waitForTimeout(500);

  const sendTestId = visibleForm.locator('button[data-testid="send-button"]:visible');
  const sendAria = visibleForm.locator('button[type="submit"][aria-label="Send message"]:visible');
  const testIdCountWithDraft = await sendTestId.count();
  const ariaCountWithDraft = await sendAria.count();
  const selectedSend = testIdCountWithDraft === 1 ? sendTestId : sendAria;
  if (await selectedSend.count() !== 1) throw new Error('send selector did not resolve uniquely with draft present');
  const sendAttributes = await elementAttributes(selectedSend);

  await composer.fill('');
  await page.waitForTimeout(500);
  const turnsAfter = await turns.count();
  const markerTurnCount = await turns.filter({ hasText: marker }).count();

  const evidence = {
    schema: 'web-bridge-cdp-dryrun-no-send/v1',
    observed_at: new Date().toISOString(),
    cdp_endpoint: 'http://127.0.0.1:9222',
    marker,
    url_before: urlBefore,
    url_after: page.url(),
    scope_counts: {
      visible_main: await visibleMain.count(),
      visible_form: await visibleForm.count(),
      composer: await composer.count(),
      send_testid_with_draft: testIdCountWithDraft,
      send_aria_with_draft: ariaCountWithDraft,
    },
    selected_send_attributes: sendAttributes,
    turns_before: turnsBefore,
    turns_after: turnsAfter,
    marker_turn_count: markerTurnCount,
    composer_cleared: (await composer.textContent()) === '',
    send_clicked: false,
    message_sent: turnsAfter !== turnsBefore || markerTurnCount !== 0,
    browser_closed_or_relaunched: false,
    acknowledgement_inferred_from_ui: false,
    browser_storage_read: false,
    cookies_read_or_copied: false,
  };
  fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(evidence, null, 2)}\n`, { mode: 0o600 });
  process.stdout.write(`${JSON.stringify(evidence, null, 2)}\n`);
  process.exit(evidence.message_sent ? 2 : 0);
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exit(1);
});
