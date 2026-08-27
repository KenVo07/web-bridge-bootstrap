# Codex browser qualification takeover — stop-condition report

Recorded on 2026-08-27 (UTC) for `KenVo07/web-bridge-bootstrap`.

## Recovery and remote identity

- The untouched starting branch was `implementation/claude-v3-1-1-20260827` at HEAD
  `56150f225a89b64cdb4e5dedf4ea80322c23a573`, tree
  `990ca6cfbfd5f614b483bd356d0e5fe9cdb40692`.
- `git fetch origin --prune` followed by `git ls-remote` independently confirmed the corrected Factory
  branch at HEAD `5f7a4c7b8a476ec822729a6920df3ff021ef7270`, tree
  `e91fe81cc837d8774109e90e12d2c5a5fa28e76b`, and the Claude qualification checkpoint at the exact
  requested HEAD/tree.
- The new branch `implementation/codex-browser-v3-1-1-20260827` was created directly from the exact
  Claude checkpoint. No protected branch was checked out or modified.
- Before switching, all ten untracked generated artifacts were preserved in place and in
  `/tmp/web-bridge-takeover-uncommitted-20260827T074236Z.tar.gz`, SHA-256
  `ae9fea2ddbe9027ac162d4bdc4cdc299f6ba6059b0474a26b8a6f16ec497378d`.

## Dedicated profile lock and authentication result

Initial inspection found no Google Chrome/Chromium process and no `SingletonLock`, `SingletonCookie`,
or `SingletonSocket` in `~/.local/share/web-bridge/chatgpt-canary-profile`. The separate
`Default/LOCK` regular file was not a Chrome process singleton.

The exact dedicated profile was then opened headed in both required ways:

1. Playwright 1.62.0 using the installed `chrome` channel (Google Chrome 146.0.7680.80), and
2. `/usr/bin/google-chrome` launched directly with the exact user-data directory and
   `--profile-directory=Default`, with Playwright connected only for read-only CDP observation.

The direct system-Chrome observation is conclusive. At `https://chatgpt.com/` it found:

- exact `Log in` button matches: 2;
- exact `Sign up for free` button matches: 1;
- authenticated profile/account selector matches: 0;
- exact current guest composer match: 1;
- exact current guest send-button match: 1.

Therefore `DEDICATED_PROFILE_AUTH=FAIL`. This is stop condition A from the takeover authority and the
`Login/profile unavailable` YELLOW branch in `docs/COMPATIBILITY_AUTHORITY.md`. The old
`#prompt-textarea`/`data-testid=send-button` assumptions also drifted, but no compatibility correction
is authorized until the required authenticated surface is visible.

No composer was modified, no send control was clicked, no message was sent, no acknowledgement was
inferred, no browser storage or cookies were read/copied, and no local bridge effect was created.
Temporary singleton symlinks left by the CDP diagnostic were removed only after their recorded PID and
socket target were both confirmed absent; the dedicated profile has no current Chrome owner.

## Preserved and reconciled qualification state

The Claude evidence remains authoritative as recorded evidence, not rewritten history:

- deterministic Factory, 43/43 unit tests, 12/12 red-team, clean-copy verifier: PASS;
- spool E2E, containment, fake adapter, crash/recovery canaries: PASS;
- `codex-business-2`: GREEN;
- original `PRODUCT_CANARY.json` top-level result: FAIL because replay fields were incomplete;
- supplemental `PRODUCT_CANARY_STEP6.json`: PASS, proving the retry was rejected under the dirty-tree
  precondition and duplicate-suppressed without it, with tasks/effects/outbox all remaining one;
- unresolved ambiguous effects: 0;
- protected branches unchanged: PASS.

No Factory source changed in this takeover, so completed deterministic qualification was not rerun.

## Verdict at required stop

```text
SOURCE_HEAD=5f7a4c7b8a476ec822729a6920df3ff021ef7270
TAKEOVER_HEAD=56150f225a89b64cdb4e5dedf4ea80322c23a573
QUALIFICATION_BRANCH=implementation/codex-browser-v3-1-1-20260827
DEDICATED_PROFILE_AUTH=FAIL
PLAYWRIGHT_OUTBOUND=YELLOW
PLAYWRIGHT_INBOUND=YELLOW
REAL_AGENT_ENDPOINT=codex-business-2
CHATGPT_WEB_LOCAL_AGENT_WEB_CANARY=BLOCKED
CRASH_RECOVERY_CANARIES=PASS
PROTECTED_BRANCH_UNCHANGED=PASS
UNRESOLVED_AMBIGUOUS_EFFECTS=0
LOCAL_RELEASE_READINESS=FAIL
```

Required next operator action: reauthenticate ChatGPT in the same profile, close Chrome cleanly, and
resume this branch. Credentials must remain manual; do not copy cookies or create another profile.
