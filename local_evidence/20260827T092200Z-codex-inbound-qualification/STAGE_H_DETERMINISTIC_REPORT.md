# Stage H bounded inbound deterministic qualification

- Qualification branch: `implementation/codex-browser-v3-1-1-20260827`
- Factory authority HEAD: `5f7a4c7b8a476ec822729a6920df3ff021ef7270`
- Takeover base HEAD: `56150f225a89b64cdb4e5dedf4ea80322c23a573`
- Browser attachment: CDP only, `http://127.0.0.1:9222`

## TDD record

The focused RED run executed before implementation. All 14 tests failed because
`web_bridge.bounded_inbound_commands` did not exist (`AttributeError`); no
behavioral assertion passed accidentally. After adding the bounded seam, the
focused suite passed. A fifteenth fake-backed transport test then exercised the
exact CDP URL and selector plumbing and proved that CDP mode never invokes the
persistent-browser launch path.

## Required adversarial coverage

1. Prose without a frame: inert.
2. Prose surrounding a frame: rejected by the strict parser.
3. Exactly one valid frame: accepted and rebound to the observed provider ID.
4. Two frames: rejected.
5. Nested frame: rejected.
6. Duplicate JSON key: rejected.
7. Unknown command field: rejected.
8. Expired command: no task or effect created.
9. Reloaded same provider message: duplicate; one task/effect.
10. Same semantic intent with a new provider identity: duplicate; one effect.
11. Wrong page/container/logical conversation: inert or rejected.
12. Multiple page/container/message/content matches: RED; no execution.
13. Page replacement: logical conversation-scoped fallback identity retained.
14. Provider message identity absent: deterministic content identity, never random.

Line ending normalization (`CRLF`/`CR` to `LF`), author-role scoping, exact
machine-local selector use, stable provider-ID binding, and CDP-only connection
selection also have fake/regression coverage.

## Live read-only selector evidence

The attached, authenticated ChatGPT page was observed without reading message
text. The exact canonical URL matched one page. `main#main:visible` matched one
conversation container. The newest user-authored-turn selector matched one turn;
`[data-message-author-role="user"]` matched one content node carrying one stable
`data-message-id`. No send, navigation, reload, cookie/storage access, browser
launch, or browser close occurred. See `CDP_INBOUND_SELECTOR_PROBE.json` and
`CDP_INBOUND_ATTRIBUTES.json`.

## Source-change gates

- Deterministic materialization: PASS (`5a938aa300b03678828133c4948d20cc9f76926c40851444ad1d13967d46da21`)
- Compilation: PASS
- Full unit/integration/recovery suite: PASS, 58/58
- Red-team: PASS, 12/12
- Clean-copy factory verifier: PASS
- Source manifest SHA-256: `4b313f8fe66e0d602d676121d6930d3801a3054d8d07335dc4bc28cc3ebf10e3`

Deterministic Stage H verdict: `PASS`. Live command ingestion and the full
Web→local→agent→Web product canary remain to be executed.
