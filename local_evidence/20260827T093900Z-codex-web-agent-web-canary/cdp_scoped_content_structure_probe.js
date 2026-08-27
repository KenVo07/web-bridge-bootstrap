const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

(async () => {
  const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
  const url = 'https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8';
  const pages = browser.contexts().flatMap((context) => context.pages()).filter((page) => page.url() === url);
  if (pages.length !== 1) throw new Error(`expected one page, got ${pages.length}`);
  const content = pages[0].locator('main#main:visible')
    .locator('xpath=(.//section[starts-with(@data-testid, "conversation-turn-")][.//*[@data-message-author-role="user"]])[last()]')
    .locator('[data-message-author-role="user"]');
  if (await content.count() !== 1) throw new Error(`expected one content node, got ${await content.count()}`);
  const structure = await content.evaluate((root) => {
    const walk = (node, depth) => {
      if (!(node instanceof Element) || depth > 6) return null;
      const directText = [...node.childNodes]
        .filter((child) => child.nodeType === Node.TEXT_NODE)
        .map((child) => child.textContent || '').join('');
      return {
        tag: node.tagName.toLowerCase(),
        id: node.id || null,
        data_testid: node.getAttribute('data-testid'),
        data_message_author_role: node.getAttribute('data-message-author-role'),
        data_message_id: node.getAttribute('data-message-id'),
        role: node.getAttribute('role'),
        aria_label: node.getAttribute('aria-label'),
        class_tokens: [...node.classList].sort(),
        direct_text: directText,
        inner_text_length: (node.innerText || '').length,
        children: [...node.children].map((child) => walk(child, depth + 1)).filter(Boolean),
      };
    };
    return walk(root, 0);
  });
  const result = {
    schema: 'web-bridge-cdp-scoped-content-structure/v1',
    observed_at: new Date().toISOString(),
    cdp_endpoint: 'http://127.0.0.1:9222',
    observed_url: pages[0].url(),
    structure,
    scope: 'one exact latest user-authored message content node',
    send_clicks: 0,
    page_reloaded: false,
    browser_closed_or_relaunched: false,
    browser_storage_read: false,
    cookies_read_or_copied: false,
  };
  fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(result, null, 2)}\n`, { mode: 0o600 });
  process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
  process.exit(0);
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exit(1);
});
