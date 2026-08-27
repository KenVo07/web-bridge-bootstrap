const fs = require('fs');
const http = require('http');
const { spawn } = require('child_process');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

const port = 9224;

function waitForCdp(timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve, reject) => {
    const attempt = () => {
      const request = http.get(`http://127.0.0.1:${port}/json/version`, (response) => {
        response.resume();
        if (response.statusCode === 200) return resolve();
        if (Date.now() < deadline) return setTimeout(attempt, 250);
        reject(new Error(`CDP returned HTTP ${response.statusCode}`));
      });
      request.on('error', () => {
        if (Date.now() < deadline) return setTimeout(attempt, 250);
        reject(new Error('Timed out waiting for system Chrome CDP endpoint'));
      });
    };
    attempt();
  });
}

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
  const chrome = spawn('/usr/bin/google-chrome', [
    `--user-data-dir=${process.env.WB_USER_DATA_DIR}`,
    '--profile-directory=Default',
    `--remote-debugging-port=${port}`,
    'https://chatgpt.com/',
  ], { stdio: 'ignore' });
  let browser;
  try {
    await waitForCdp(30000);
    browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
    const context = browser.contexts()[0];
    const page = context.pages().find((candidate) => candidate.url().startsWith('https://chatgpt.com'))
      || context.pages()[0]
      || await context.newPage();
    await page.goto('https://chatgpt.com/', { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForTimeout(12000);

    const visibleMain = page.locator('main:visible');
    const visibleForm = visibleMain.locator('form:visible');
    const evidence = {
      schema: 'web-bridge-system-chrome-selector-scope/v1',
      observed_at: new Date().toISOString(),
      browser_launch: 'system-google-chrome-direct-with-cdp-observation',
      browser_version: await browser.version(),
      headed: true,
      observed_url: page.url(),
      title: await page.title(),
      authenticated_signals: {
        login_button_exact: await page.getByRole('button', { name: 'Log in', exact: true }).count(),
        signup_button_exact: await page.getByRole('button', { name: 'Sign up for free', exact: true }).count(),
        account_aria: await page.locator('button[aria-label*="account" i], button[aria-label*="profile" i]').count(),
      },
      selectors: {
        visible_main: await describe(visibleMain),
        visible_form: await describe(visibleForm),
        scoped_composer: await describe(visibleForm.locator('[contenteditable="true"], textarea[name="prompt"]')),
        scoped_send: await describe(visibleForm.locator('button[type="submit"], button[data-testid="send-button"], button[aria-label="Send message"]')),
        scoped_turns: await describe(visibleMain.locator('[data-testid^="conversation-turn-"]')),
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
    if (browser) await browser.close();
    if (chrome.exitCode === null) chrome.kill('SIGTERM');
  }
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
