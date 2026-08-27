const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

async function describe(locator, limit = 20) {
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
  const context = await chromium.launchPersistentContext(process.env.WB_USER_DATA_DIR, {
    channel: 'chrome',
    headless: false,
    args: ['--profile-directory=Default'],
    viewport: { width: 1440, height: 1000 },
  });
  try {
    const page = context.pages()[0] || await context.newPage();
    await page.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForTimeout(12000);

    const main = page.locator('main');
    const mainForm = main.locator('form');
    const evidence = {
      schema: 'web-bridge-playwright-selector-scope/v1',
      observed_at: new Date().toISOString(),
      browser_channel: 'chrome',
      browser_version: await context.browser().version(),
      headed: true,
      observed_url: page.url(),
      title: await page.title(),
      authenticated_signals: {
        login_button_exact: await page.getByRole('button', { name: 'Log in', exact: true }).count(),
        signup_button_exact: await page.getByRole('button', { name: 'Sign up for free', exact: true }).count(),
        account_aria: await page.locator('button[aria-label*="account" i], button[aria-label*="profile" i]').count(),
      },
      scope: {
        main: await describe(main),
        main_form: await describe(mainForm),
        composer_candidates: await describe(mainForm.locator('[contenteditable="true"], textarea[name="prompt"]')),
        send_candidates: await describe(mainForm.locator('button[type="submit"], button[data-testid="send-button"], button[aria-label="Send message"]')),
        conversation_turns: await describe(main.locator('[data-testid^="conversation-turn-"]')),
      },
      dry_run: true,
      composer_modified: false,
      send_clicked: false,
      acknowledgement_inferred_from_ui: false,
      browser_storage_read: false,
      cookies_read_or_copied: false,
    };
    fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(evidence, null, 2)}\n`, { mode: 0o600 });
    process.stdout.write(`${JSON.stringify(evidence, null, 2)}\n`);
  } finally {
    await context.close();
  }
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
