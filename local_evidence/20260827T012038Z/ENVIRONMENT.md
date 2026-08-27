# Local Host Environment — Web Bridge Bootstrap V3.1 Qualification

## System Summary

- **Host Name / OS**: Linux khoa-pc (Ubuntu 24.04.4 LTS / noble)
- **Kernel**: 7.0.0-28-generic #28~24.04.1-Ubuntu SMP PREEMPT_DYNAMIC x86_64
- **Architecture**: x86_64

## Runtime & Toolchain Versions

- **Python**: 3.12.3 (`/usr/bin/python3`)
- **Git**: 2.43.0 (`/usr/bin/git`)
- **SQLite (Python module)**: 3.45.1
- **Browser**: Google Chrome 146.0.7680.80 (`/usr/bin/google-chrome`)
- **Playwright Python Package**: Not installed (`None`)
- **Codex CLI**: `codex-cli 0.146.0` (`/home/khoa/.local/bin/codex`)
- **AGY CLI**: `1.1.21` (`/home/khoa/.local/bin/agy`)

## Security & Isolation

- **Process containment**: Direct argv invocation (`shell=False`)
- **Credential scrubbing**: Environment allowlist filtered, secrets scrubbed
- **Storage**: Private isolated state and artifact directories
