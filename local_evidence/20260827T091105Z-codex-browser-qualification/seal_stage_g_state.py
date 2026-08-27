from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
from pathlib import Path


def run(argv: list[str], cwd: Path) -> str:
    completed = subprocess.run(
        argv,
        cwd=cwd,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
    )
    return completed.stdout.strip()


def main() -> None:
    runtime = Path(os.environ["WB_STAGE_G_RUNTIME"]).resolve()
    database = runtime / "state" / "bridge.sqlite3"
    project = runtime / "project"
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        outbox = connection.execute(
            "SELECT message_id,state,attempts,ack_token,sent_at,acked_at FROM outbox"
        ).fetchone()
        conversation = connection.execute(
            "SELECT conversation_id,logical_key,physical_locator,generation,status FROM conversations"
        ).fetchone()
        sessions = [dict(row) for row in connection.execute(
            "SELECT provider,physical_locator,generation,status FROM transport_sessions ORDER BY generation"
        )]
        evidence = {
            "schema": "web-bridge-stage-g-final-state/v1",
            "database_path": str(database),
            "database_sha256": hashlib.sha256(database.read_bytes()).hexdigest(),
            "sqlite_integrity_check": connection.execute("PRAGMA integrity_check").fetchone()[0],
            "counts": {
                "tasks": connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],
                "effects": connection.execute("SELECT COUNT(*) FROM effects").fetchone()[0],
                "outbox": connection.execute("SELECT COUNT(*) FROM outbox").fetchone()[0],
                "ambiguous_tasks": connection.execute(
                    "SELECT COUNT(*) FROM tasks WHERE state='AMBIGUOUS'"
                ).fetchone()[0],
                "ambiguous_effects": connection.execute(
                    "SELECT COUNT(*) FROM effects WHERE state='AMBIGUOUS'"
                ).fetchone()[0],
            },
            "outbox": {
                "message_id": outbox["message_id"],
                "state": outbox["state"],
                "attempts": outbox["attempts"],
                "ack_token_sha256": hashlib.sha256(outbox["ack_token"].encode()).hexdigest(),
                "sent_at": outbox["sent_at"],
                "acked_at": outbox["acked_at"],
            },
            "conversation": dict(conversation),
            "transport_sessions": sessions,
            "project": {
                "branch": run(["git", "branch", "--show-current"], project),
                "head": run(["git", "rev-parse", "HEAD"], project),
                "tree": run(["git", "rev-parse", "HEAD^{tree}"], project),
                "status": run(
                    ["git", "status", "--porcelain=v1", "--untracked-files=all"], project
                ).splitlines(),
            },
        }
    finally:
        connection.close()
    Path(os.environ["WB_EVIDENCE_PATH"]).write_text(
        json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
