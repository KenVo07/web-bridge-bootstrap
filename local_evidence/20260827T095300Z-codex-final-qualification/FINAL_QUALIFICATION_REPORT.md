# Web Bridge V3.1.1 final local qualification

## Source identity

- Factory authority: `factory/remediation-v3-1-1-20260827`
- SOURCE_HEAD: `5f7a4c7b8a476ec822729a6920df3ff021ef7270`
- SOURCE_TREE: `e91fe81cc837d8774109e90e12d2c5a5fa28e76b`
- Takeover base: `implementation/claude-v3-1-1-20260827`
- TAKEOVER_HEAD: `56150f225a89b64cdb4e5dedf4ea80322c23a573`
- TAKEOVER_TREE: `990ca6cfbfd5f614b483bd356d0e5fe9cdb40692`
- Qualification branch: `implementation/codex-browser-v3-1-1-20260827`
- Qualified implementation commit before this report: `3dfe0d66c0dc6d3895b2f19d56d7fbea077664bd`
- Qualified implementation tree: `8638d8c130f4746df41b7ef9983ba5461fc47b1e`

The final branch HEAD is the commit containing this report and its sealed
manifest; it is reported after the final push because a Git commit cannot embed
its own object ID.

## Historical evidence reconciliation

The Claude qualification remains preserved, including the original top-level
`PRODUCT_CANARY.json` failure. That attempt rejected a replay carrying a clean
worktree precondition after the real-agent marker had intentionally dirtied the
disposable worktree. `PRODUCT_CANARY_STEP6.json` then separated the two cases:
the dirty-precondition replay was correctly rejected with no durable changes,
and the same semantic retry without that precondition was duplicate-suppressed
onto the original task. Counts remained one task, one effect, and one outbox.
The combined historical product-loop replay verdict is therefore PASS; no
historical file was rewritten.

Stage G subsequently proved the authenticated CDP-only outbound seam:
one exact canonical page, unique composer and send control, dry-run no-send,
one harmless live result, author-role-scoped UI evidence, SENT-not-ACKED,
forged-ACK rejection, exact-ACK acceptance, and reload without a duplicate
local effect. `PLAYWRIGHT_OUTBOUND=GREEN`.

## Bounded inbound implementation

The source now provides only an explicit pull operation. It attaches to an
operator-launched browser by CDP, requires one exact existing conversation
page/container, selects one latest user-authored turn, separately scopes one
provider identity node and one message body node, and reads only that body.
There is no MutationObserver, background surveillance, navigation during poll,
generic page scraping, cookie/storage access, or browser-owned durable state.

The strict frame parser remains authoritative. Prose is inert; surrounding
prose, multiple/nested frames, duplicate keys, unknown fields, expiration,
wrong conversation, and selector ambiguity cannot execute. Stable provider
message identity is bound when available; otherwise a deterministic digest of
logical conversation plus normalized content is used. SQLite semantic
deduplication prevents replay under both the same and a new provider identity.

Required fake-backed adversarial coverage passes, including zero/multiple
page/container/message/identity/content matches, CRLF normalization, page
replacement, deterministic identity fallback, and proof that CDP mode does not
invoke persistent-browser launch.

## Live selector corrections and safe failures

The one authorized Web command was sent exactly once. Its first poll exposed
that a following-sibling CSS rule matched two user turns because ChatGPT wraps
each turn separately. The bridge stopped before dispatch with zero tasks and
zero effects. Attribute-only inspection produced a conversation-scoped XPath
whose node-set `last()` selects exactly one newest user-authored turn.

The first resume then exposed ChatGPT's long-message disclosure control: the
author container's `innerText` appended `Show more`. The strict parser again
stopped before dispatch with zero tasks/effects/outbox. The bounded correction
separates the stable author identity node from a union selecting either the
unique collapsible body or the short-message author body. Live evidence then
showed one identity, one body, one begin marker, one end marker, no disclosure
label, and no non-whitespace outside the frame. Both corrections were covered
by regressions and followed by full clean-copy gates.

## Real ChatGPT Web → local → agent → Web canary

The resumed canary reused the already-sent exact command and sent no second
command. It used the disposable repository under `/tmp` on the non-protected
`canary/web-bridge-e2e` branch.

Observed durable flow:

1. The bounded poll extracted exactly one complete command and rebound stable
   ChatGPT message identity `bfff4a58-c3f9-4c43-aa7b-1ffa7557ed7a`.
2. Strict dispatch created one task and one effect. Same-message replay and a
   real page reload were both duplicate-suppressed before launch; counts stayed
   1/1/0 and logical transport generation reached 2.
3. `codex-business-2` (`codex-cli 0.146.0`, authenticated preflight PASS)
   launched once. Conservative reconciliation first observed `STILL_RUNNING`,
   then `INGESTED`; no launch-gap ambiguity was created.
4. The real endpoint returned the exact unique marker
   `WEB-BRIDGE-E2E-20260827-094133`. The disposable Git branch, HEAD, and clean
   status were unchanged.
5. Terminal ingestion atomically created one PENDING outbox row. One CDP result
   send produced exact author-role-scoped ChatGPT UI text whose SHA-256 equals
   the durable result-frame SHA-256 and contains the unique marker.
6. UI visibility moved the row only to SENT. A forged acknowledgement returned
   false and state remained SENT. The exact durable token advanced it to ACKED.
7. Final reload made the latest RESULT turn inert to command polling. SQLite
   remained `ok`, counts were 1 task / 1 effect / 1 outbox, and unresolved
   ambiguous effects were zero.

Total live sends for this end-to-end canary: one Web command plus one durable
result. Chrome was never launched, closed, or replaced; all access used
`connect_over_cdp()` at `http://127.0.0.1:9222`. Cookies and browser storage were
never read or changed, and no authentication-persistence test was repeated.

## Final deterministic qualification

- Materialized runtime SHA-256: `7c719acde3dd2ddc76fe3d9bab8e5c503d8780929d59c19c00e786701d8a2aaf`
- Compilation: PASS
- Unit/integration/recovery tests: 58/58 PASS
- Red-team: 12/12 PASS
- Clean-copy factory verifier: PASS
- Final source manifest SHA-256: `3f4ef0a774e53490d88b3080f3541fc1f7b58897b33b42af341ff2e6214cd362`

## Protected remote refs

- `main`: `128b89514f088abbf9029b1d7cfc66b99fb084d5`
- `factory/pro-v3-1-20260827`: `676f1a6347152140df59b742662f42e040e06f12`
- `implementation/codex-v3-1-20260827`: `fc2ac8e409792367be67160460720ce11a0d4c9c`
- `factory/remediation-v3-1-1-20260827`: `5f7a4c7b8a476ec822729a6920df3ff021ef7270`
- `implementation/claude-v3-1-1-20260827`: `56150f225a89b64cdb4e5dedf4ea80322c23a573`

## Final verdict

```text
DETERMINISTIC_FACTORY_GATES=PASS
SPOOL_E2E=PASS
CRASH_RECOVERY_CANARIES=PASS
AT_LEAST_ONE_REAL_LOCAL_AGENT=GREEN
DEDICATED_PROFILE_AUTH=PASS
PLAYWRIGHT_OUTBOUND=GREEN
PLAYWRIGHT_INBOUND=GREEN
REAL_AGENT_ENDPOINT=codex-business-2
CHATGPT_WEB_LOCAL_AGENT_WEB_CANARY=PASS
PROTECTED_BRANCH_UNCHANGED=PASS
UNRESOLVED_AMBIGUOUS_EFFECTS=0
LOCAL_RELEASE_READINESS=PASS
```

The aggregate bundle identity is stored in `EVIDENCE_BUNDLE_SHA256.txt`; its
manifest covers the preserved Claude qualification, Stage G, deterministic
Stage H, the complete product-canary attempts/corrections, and this final report.
