const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

async function describe(locator, limit = 10) {
  const count = await locator.count();
  const items = [];
  for (let index = 0; index < Math.min(count, limit); index += 1) {
    items.push(await locator.nth(index).evaluate((element) => ({
      tag: element.tagName.toLowerCase(),
      id: element.id || null,
      role: element.getAttribute('role'),
      type: element.getAttribute('type'),
      name: element.getAttribute('name'),
      placeholder: element.getAttribute('placeholder'),
      aria_label: element.getAttribute('aria-label'),
      data_testid: element.getAttribute('data-testid'),
      contenteditable: element.getAttribute('contenteditable'),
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

  if (chatPages.length !== 1) {
    throw new Error(`expected exactly one ChatGPT page, observed ${chatPages.length}`);
  }

  const page = chatPages[0];
  await page.waitForTimeout(2000);
  const visibleMain = page.locator('main:visible');
  const visibleForm = visibleMain.locator('form:visible');
  const evidence = {
    schema: 'web-bridge-cdp-scope-probe/v1',
    observed_at: new Date().toISOString(),
    cdp_endpoint: 'http://127.0.0.1:9222',
    browser_version: await browser.version(),
    context_count: browser.contexts().length,
    chatgpt_page_count: chatPages.length,
    observed_url: page.url(),
    title: await page.title(),
    selectors: {
      visible_main: await describe(visibleMain),
      visible_form: await describe(visibleForm),
      scoped_composer: await describe(
        visibleForm.locator('#prompt-textarea[contenteditable="true"], textarea#prompt-textarea, textarea#mobile-composer-prompt[name="prompt"]'),
      ),
      scoped_send: await describe(
        visibleForm.locator('button[data-testid="send-button"], button[type="submit"][aria-label="Send message"]'),
      ),
      scoped_turns: await describe(visibleMain.locator('[data-testid^="conversation-turn-"]')),
    },
    dry_run: true,
    composer_modified: false,
    send_clicked: false,
    browser_closed_or_relaunched: false,
    acknowledgement_inferred_from_ui: false,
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
