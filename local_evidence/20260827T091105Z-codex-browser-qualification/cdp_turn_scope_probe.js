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
  const turns = page.locator('main:visible [data-testid^="conversation-turn-"]');
  const markerTurns = turns.filter({ hasText: outbound.marker });
  const items = [];
  for (let index = 0; index < await markerTurns.count(); index += 1) {
    const turn = markerTurns.nth(index);
    const roleNodes = turn.locator('[data-message-author-role]');
    const roles = [];
    for (let roleIndex = 0; roleIndex < await roleNodes.count(); roleIndex += 1) {
      roles.push(await roleNodes.nth(roleIndex).getAttribute('data-message-author-role'));
    }
    items.push({
      data_testid: await turn.getAttribute('data-testid'),
      role_node_count: await roleNodes.count(),
      author_roles: roles,
      visible: await turn.isVisible(),
    });
  }
  const userMarkerTurns = turns
    .filter({ has: page.locator('[data-message-author-role="user"]') })
    .filter({ hasText: outbound.marker });
  const assistantMarkerTurns = turns
    .filter({ has: page.locator('[data-message-author-role="assistant"]') })
    .filter({ hasText: outbound.marker });
  const evidence = {
    schema: 'web-bridge-cdp-turn-scope/v1',
    observed_at: new Date().toISOString(),
    url: page.url(),
    total_turns: await turns.count(),
    marker_turns: await markerTurns.count(),
    user_marker_turns: await userMarkerTurns.count(),
    assistant_marker_turns: await assistantMarkerTurns.count(),
    marker_turn_attributes: items,
    send_clicks: 0,
    page_reloaded: false,
    browser_closed_or_relaunched: false,
    browser_storage_read: false,
    cookies_read_or_copied: false,
  };
  fs.writeFileSync(process.env.WB_EVIDENCE_PATH, `${JSON.stringify(evidence, null, 2)}\n`, { mode: 0o600 });
  process.stdout.write(`${JSON.stringify(evidence, null, 2)}\n`);
  process.exit(evidence.user_marker_turns === 1 ? 0 : 2);
})().catch((error) => {
  process.stderr.write(`${error.stack || error}\n`);
  process.exit(1);
});
