# Browser qualification resume — authenticated-state compatibility stop

Recorded 2026-08-27 UTC on `implementation/codex-browser-v3-1-1-20260827`.

## Observed sequence

1. Before opening the profile, no Google Chrome/Chromium process and no profile singleton ownership
   lock existed.
2. Direct headed `/usr/bin/google-chrome` using the exact dedicated user-data directory and
   `--profile-directory=Default`, observed read-only through Playwright CDP, showed an authenticated
   ChatGPT page at 2026-08-27T08:01:28.750Z: zero login/signup controls and two account/profile
   controls. `DEDICATED_PROFILE_AUTH=PASS` at this point.
3. A headed Playwright `chromium.launchPersistentContext` probe using `channel: "chrome"` and the same
   profile then showed a guest ChatGPT surface at 2026-08-27T08:03:01.561Z: two login controls, one
   signup control, and zero account/profile controls.
4. A second direct headed system-Chrome launch with read-only CDP observation showed the guest surface
   again at 2026-08-27T08:04:44.413Z. The authenticated session was therefore no longer visible even
   outside Playwright's installed-channel launcher.

The temporal association is conclusive; the mechanism is not. This evidence does not claim that
Playwright deleted a cookie. It proves only that `launchPersistentContext` with the installed channel
is not compatible with preserving this authenticated profile on the observed host/version and must not
be used again for this canary.

## Safety result

- No composer was modified.
- No send control was clicked.
- No visible UI state was interpreted as an acknowledgement.
- No browser storage or cookie value was read or copied.
- No local bridge task/effect/outbox row was created.
- No Factory source changed and completed deterministic gates were not rerun.
- The authenticated screenshot was hashed, excluded from the evidence bundle because it contained
  unrelated sidebar content, and removed from `/tmp`.
- Stale singleton symlinks produced by the diagnostic were removed only after their PID and socket
  target were confirmed absent. No Chrome process currently owns the profile.

## Required next action

Stop condition A applies again. The operator must reauthenticate the same profile one more time and
close Chrome. On the next resume, do not call `launchPersistentContext` for this profile. Use direct
system Google Chrome with a loopback-only remote-debugging port and attach Playwright through CDP.

```text
DEDICATED_PROFILE_AUTH=FAIL
PLAYWRIGHT_OUTBOUND=YELLOW
PLAYWRIGHT_INBOUND=YELLOW
CHATGPT_WEB_LOCAL_AGENT_WEB_CANARY=BLOCKED
LOCAL_RELEASE_READINESS=FAIL
```
