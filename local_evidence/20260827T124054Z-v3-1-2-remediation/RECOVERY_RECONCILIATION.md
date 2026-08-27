# V3.1.2 Recovery Reconciliation

Claude Code takeover from the interrupted Codex worktree, 2026-08-27.

## Situation at takeover

The previous Codex executor exhausted workspace credits mid-remediation. Remote
inspection found no durable V3.1.2 branch or commit, so the local dirty worktree
at `~/Projects/web-bridge-bootstrap` was the only copy of the interrupted work.

State recorded before any mutating git operation:

| Property | Value |
|---|---|
| Branch | `factory/remediation-v3-1-2-20260827` (local only, unpushed) |
| HEAD | `810b549f6604930613c1dde3e5eedfebfdc3add5` |
| HEAD tree | `294d1fbf40b029cf42b2a51051f2a7a8e9eee58d` |
| Staged changes | none |
| Tracked modifications | 11 files, +371 / -103 |
| Untracked | 5 `.pyc`, 4 `factory/verification/*.json`, `web_bridge.py` |

The branch already carried four commits on top of V3.1.1 `BASE_HEAD`
(`75408a0…`), so the interrupted work was partly committed and partly loose in
the worktree. `BASE_HEAD^{tree}` was confirmed to equal the declared
`BASE_TREE` `d3a8b97906a3675529258b39c2643e7b8c7ab751`, and `BASE_HEAD` was
confirmed to be a linear ancestor of the branch.

## Preservation performed

No `reset --hard`, `clean -fd`, `checkout -- .`, `restore .`, or `stash` was
issued at any point.

1. A recovery package was written **outside** the repository at
   `~/web-bridge-recovery-20260827T112500Z/`, containing branch/HEAD/tree
   metadata, full reflog, `git status` in three formats, four binary-safe
   patches (tracked, staged, committed-since-base, full-worktree-vs-base), a
   `git bundle --all`, and the reviewed untracked source and verification
   outputs.
2. Every file was SHA-256'd into `SHA256SUMS.txt`; the manifest digest is
   `907ad85206622c02931e715f1ec468205db21cd256b97ec8c01bd5593299b393`.

Untracked files were inspected individually before staging. The set contained
only build outputs — no credentials, cookies, Chrome profile data, browser
storage, local secret configs, virtualenvs, or unrelated projects. A regex sweep
for secret material over the staged diff returned only test names and the
product's own environment-scrubbing allowlist.

## Durable recovery checkpoint

`recovery/codex-v3-1-2-interrupted-20260827` was branched from the dirty
worktree without mutating a single file, then committed with the tracked
modifications plus the two reviewed build outputs (`web_bridge.py` and the four
`factory/verification/*.json` files from the interrupted executor's final run).
`__pycache__` bytecode was excluded.

| Property | Value |
|---|---|
| Recovery HEAD | `cc84b5f365a9a2c8fc42a3e65f2b47c1b2902c8a` |
| Recovery tree | `76514ddb2f45a23f4dd5c14f955db9718297a2ca` |
| Remote read-back | **PASS** (`git ls-remote` + independent `git fetch`) |

Normalization began only after that read-back passed.

## Normalization

`factory/remediation-v3-1-2-20260827` already descended linearly from the exact
V3.1.1 `BASE_HEAD`, so it was retained rather than rebuilt; reconstructing it
would have discarded correct history for no gain. The reviewed source, test and
doc changes were restored onto it from the recovery checkpoint by explicit path,
leaving the recovery-only build outputs behind.

The decisive check: re-running `materialize.py` on the normalized source
produced `web_bridge.py` with SHA-256
`c02fbbfa826d5fa18ec5f391c169716792a6c40ad805a827f1875583daaaea69` — **bit-identical**
to the `web_bridge.py` preserved from the interrupted worktree. The
reconstruction reproduces the interrupted executor's source exactly; nothing was
rewritten from memory.

## Reconciliation against the reported executor state

The interrupted transcript's final claims were re-run independently rather than
trusted. Every one reproduced:

| Claim | Independently observed |
|---|---|
| targeted regressions PASS | 84/84 `unittest discover` OK |
| full unittest discovery OK | OK, 84 tests |
| materialize + py_compile succeed | both exit 0 |
| red-team total = 15, all PASS | 15/15 PASS |
| `factory_verification = PASS` | PASS |

No historical V3.1.1 evidence was rewritten. No protected branch was touched.
