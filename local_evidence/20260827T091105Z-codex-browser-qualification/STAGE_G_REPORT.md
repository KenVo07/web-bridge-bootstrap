# Stage G — CDP-only Playwright outbound qualification

Observed 2026-08-27 UTC on `implementation/codex-browser-v3-1-1-20260827`, starting at
`93897d5fd0c1e40d17e0b9d101db19c7f6c44851`.

## Browser boundary

- Attached only with Playwright `connectOverCDP("http://127.0.0.1:9222")`.
- Did not launch, relaunch, close, or call `launchPersistentContext` on Chrome.
- Did not read or copy cookies, local storage, session storage, or authentication material.
- Exactly one ChatGPT page and one browser context were observed.
- Browser content was treated as untrusted data and only exact canary markers/attributes were used.

## Dry-run

The authenticated new-chat page had exactly one visible main container, one visible composer form, and
one scoped composer at `#prompt-textarea[contenteditable="true"]`. With the empty composer, the send
control was absent. A unique draft was inserted and produced exactly one scoped
`button[data-testid="send-button"]`; it was not clicked. The draft was cleared, the URL stayed
`https://chatgpt.com/`, conversation turns stayed at zero, and the marker did not appear in a turn.

Dry-run verdict: PASS — no send, no ACK inference, no local effect.

## One authorized live outbound canary

A disposable local SQLite bridge state created one terminal task/effect and one durable PENDING outbox
row. The outbox row and payload both used message ID
`msg-101a18b10c654aaf996c41c281fbf4e7`; the framed payload SHA-256 was
`bfa680298c89b94c97d9de3f6ef1c751a0b87395f7c624c32affcb0f009b1bbd`.

One and only one send click delivered marker
`WEB_BRIDGE_STAGE_G_20260827T091400Z_7E4F9C`. The provider created a disposable conversation and the
user-authored turn contained the exact marker once. ChatGPT later echoed the marker in its assistant
turn; this proved text-only matching is insufficient. Role-scoped selection using
`[data-message-author-role="user"]` remained unique and is the only accepted delivery identity.

## ACK and replacement semantics

- Provider/UI visibility was recorded as an observation; the outbox moved only to SENT.
- A forged acknowledgement token was rejected and state remained SENT.
- The exact durable token advanced SENT to ACKED; repetition was idempotent.
- ChatGPT replaced the temporary `/c/WEB:...` locator with a canonical `/c/<id>` locator.
- An explicit reload retained the canonical URL and exactly one user-authored marker turn.
- SQLite retained one logical conversation while transport generation advanced 0→1→2.
- After reload, tasks/effects/outbox remained 1/1/1 and no PENDING/SENT row remained, so no redelivery
  or second local effect occurred.
- Final SQLite integrity check: `ok`; unresolved ambiguous tasks/effects: 0/0.

## Verdict

```text
DEDICATED_PROFILE_AUTH=PASS
PLAYWRIGHT_OUTBOUND=GREEN
PROTECTED_BRANCH_UNCHANGED=PASS
UNRESOLVED_AMBIGUOUS_EFFECTS=0
```

Protected remote heads remained unchanged after the canary:

- `main`: `128b89514f088abbf9029b1d7cfc66b99fb084d5`
- `factory/pro-v3-1-20260827`: `676f1a6347152140df59b742662f42e040e06f12`
- `implementation/codex-v3-1-20260827`: `fc2ac8e409792367be67160460720ce11a0d4c9c`
- `factory/remediation-v3-1-1-20260827`: `5f7a4c7b8a476ec822729a6920df3ff021ef7270`
