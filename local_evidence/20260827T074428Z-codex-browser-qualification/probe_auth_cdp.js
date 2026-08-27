const fs = require('fs');
const http = require('http');
const { spawn } = require('child_process');

const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);
const port = 9223;

function waitForCdp(timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  return new Promise((resolve, reject) => {
    const attempt = () => {
      const request = http.get(`http://127.0.0.1:${port}/json/version`, (response) => {
        response.resume();
        if (response.statusCode === 200) {
          resolve();
        } else if (Date.now() < deadline) {
          setTimeout(attempt, 250);
        } else {
          reject(new Error(`CDP returned HTTP ${response.statusCode}`));
        }
      });
      request.on('error', () => {
        if (Date.now() < deadline) {
          setTimeout(attempt, 250);
        } else {
          reject(new Error('Timed out waiting for system Chrome CDP endpoint'));
        }
      });
    };
    attempt();
  });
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
    await page.waitForTimeout(15000);

    const count = async (locator) => locator.count();
    const evidence = {
      schema: 'web-bridge-system-chrome-auth-probe/v1',
      observed_at: new Date().toISOString(),
      browser_launch: 'system-google-chrome-direct-with-cdp-observation',
      browser_version: await browser.version(),
      headed: true,
      user_data_dir: process.env.WB_USER_DATA_DIR,
      profile_directory: 'Default',
      requested_url: 'https://chatgpt.com/',
      observed_url: page.url(),
      title: await page.title(),
      selector_counts: {
        login_button_exact: await count(page.getByRole('button', { name: 'Log in', exact: true })),
        login_link_exact: await count(page.getByRole('link', { name: 'Log in', exact: true })),
        signup_button_exact: await count(page.getByRole('button', { name: 'Sign up for free', exact: true })),
        composer_mobile_exact: await count(page.locator('textarea#mobile-composer-prompt[name="prompt"][aria-label="Chat with ChatGPT"]')),
        send_exact: await count(page.locator('button[type="submit"][aria-label="Send message"]')),
        profile_testid: await count(page.locator('button[data-testid="profile-button"]')),
        account_aria: await count(page.locator('button[aria-label*="account" i], button[aria-label*="profile" i]')),
        main: await count(page.locator('main')),
      },
      dry_run: true,
      composer_modified: false,
      send_clicked: false,
      acknowledgement_inferred_from_ui: false,
      browser_storage_read: false,
      cookies_read_or_copied: false,
      screenshot_path: '/tmp/wb-chatgpt-system-chrome-auth.png',
    };
    evidence.authenticated = evidence.selector_counts.login_button_exact === 0
      && evidence.selector_counts.login_link_exact === 0
      && evidence.selector_counts.profile_testid + evidence.selector_counts.account_aria > 0;

    await page.screenshot({ path: evidence.screenshot_path, fullPage: false });
    fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(evidence, null, 2)}\n`, { mode: 0o600 });
    process.stdout.write(`${JSON.stringify(evidence, null, 2)}\n`);
  } finally {
    if (browser) {
      await browser.close();
    }
    if (chrome.exitCode === null) {
      chrome.kill('SIGTERM');
    }
  }
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exitCode = 1;
});
