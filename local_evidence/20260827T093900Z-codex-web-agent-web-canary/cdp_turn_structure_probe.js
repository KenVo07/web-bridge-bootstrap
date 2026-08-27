const fs = require('fs');
const { chromium } = require(process.env.WB_PLAYWRIGHT_MODULE);

(async () => {
  const browser = await chromium.connectOverCDP('http://127.0.0.1:9222');
  const expectedUrl = 'https://chatgpt.com/c/6a90002a-c910-83ec-a21c-e4b7e1d445a8';
  const pages = browser.contexts().flatMap((context) => context.pages())
    .filter((page) => page.url() === expectedUrl);
  if (pages.length !== 1) throw new Error(`expected one exact page, got ${pages.length}`);
  const page = pages[0];
  const conversation = page.locator('main#main:visible');
  const turns = conversation.locator('section[data-testid^="conversation-turn-"]');
  const structures = [];
  for (let index = 0; index < await turns.count(); index += 1) {
    structures.push(await turns.nth(index).evaluate((turn) => {
      const describe = (element) => element ? ({
        tag: element.tagName.toLowerCase(),
        id: element.id || null,
        data_testid: element.getAttribute('data-testid'),
        role: element.getAttribute('role'),
        class_tokens: [...element.classList].sort(),
      }) : null;
      const author = turn.querySelector('[data-message-author-role]');
      const ancestors = [];
      let cursor = turn.parentElement;
      for (let depth = 0; cursor && depth < 4; depth += 1, cursor = cursor.parentElement) {
        ancestors.push(describe(cursor));
      }
      return {
        turn: describe(turn),
        author_role: author && author.getAttribute('data-message-author-role'),
        provider_message_id_present: Boolean(author && author.getAttribute('data-message-id')),
        parent_child_count: turn.parentElement ? turn.parentElement.children.length : null,
        child_index: turn.parentElement ? [...turn.parentElement.children].indexOf(turn) : null,
        previous_sibling: describe(turn.previousElementSibling),
        next_sibling: describe(turn.nextElementSibling),
        ancestors,
      };
    }));
  }
  const result = {
    schema: 'web-bridge-cdp-turn-structure-probe/v1',
    observed_at: new Date().toISOString(),
    cdp_endpoint: 'http://127.0.0.1:9222',
    observed_url: page.url(),
    page_match_count: pages.length,
    conversation_match_count: await conversation.count(),
    turn_count: await turns.count(),
    structures,
    message_text_read: false,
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
