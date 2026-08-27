# Target launcher inventory

Recorded at `2026-08-27T01:49:00Z`. This is path/source inventory only. No launcher was promoted by a version probe, and no Stage E execution was attempted after the deterministic Factory hard stop.

| Pool | Path | Kind | SHA-256 | Acceptance |
|---|---|---|---|---|
| codex-plus | `/home/khoa/.local/bin/codex-plus` | Bash account selector for `CODEX_HOME=~/.codex-plus` | `2b5e9cb914351c77678c3f30b4ac841b938635e3def8fc496d014883a03dbb9d` | YELLOW; Stage E not run |
| codex-business | `/home/khoa/.local/bin/codex-business` | Bash account selector for `CODEX_HOME=~/.codex-business` | `8aae94ba3620e585532e3f07b8e81d8eeba7c9bd0784a29da7e23007440a12d2` | YELLOW; Stage E not run |
| codex-business-2 | `/home/khoa/.local/bin/codex-business-2` -> `mlgo-codex-business-2` | Bash account selector and login attestation for `CODEX_HOME=~/.codex-business-2` | `319cc5df625fef37a10a54fe8ea20e7e70d15dd2861f5a7c9490f2f76be9dc0e` | YELLOW; Stage E not run |
| agy | `/home/khoa/.local/bin/agy` | ELF executable | `ca7ffc496be6c24bb908aab478ec5be2b8fbad76507085b885163475613332c5` | YELLOW; Stage E not run |

The three Codex launchers are distinct account/capacity selectors. Their Bash implementation also requires a compatibility-authority decision before they can be accepted as bridge adapters under the direct-argv/no-shell boundary.
