# Claude Code takeover — Codex workspace recovery record

Recorded at 2026-08-27T06:00:49Z, before any branch change or working-tree modification.

## Takeover identity

Local `HEAD` and tree matched the declared durable remote checkpoint exactly, and the
remote refs matched the declared authoritative identities:

- `TAKEOVER_HEAD=77192ce6b86e6d32ed12129b57424cd4edfbe1ef`
- `TAKEOVER_TREE=ab3a90bfa9cc9923df82a7678e25eb52c95ef540`
- `origin/factory/pro-v3-1-20260827=676f1a6347152140df59b742662f42e040e06f12`
- `origin/implementation/codex-v3-1-20260827=fc2ac8e409792367be67160460720ce11a0d4c9c`

See `TAKEOVER_IDENTITY.txt`, `TAKEOVER_REMOTE_REFS.txt`, `TAKEOVER_GIT_STATUS.txt`, `TAKEOVER_GIT_LOG.txt`.

## Uncommitted leftovers from the exhausted Codex session

The staged diff, unstaged diff, and stash were all empty. The only leftovers were untracked
generated files, preserved verbatim under `uncommitted_leftovers/` before anything was touched:

- `web_bridge.py` — sha256 `e79e332e282c56bf66703e743843682f9aec3dc7f768cdd4f013c28685199806`
- `factory/verification/MATERIALIZATION.json`, `factory/verification/RED_TEAM_RESULTS.json`
- Python bytecode caches (not preserved; trivially regenerated)

`web_bridge.py` was verified to be pure build output, not divergent work: materializing from
the committed `source_parts/*.inc` at `77192ce` in a fresh detached worktree produced a
byte-identical file with the same digest. `factory/RELEASE_DURABLE_HANDOFF.md` declares these
files reproducible evidence rather than committed release inputs, which is consistent with
their untracked state.

**No Codex work was lost.**
