from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import subprocess
from pathlib import Path

import web_bridge as wb


MARKER = "WEB_BRIDGE_STAGE_G_20260827T091400Z_7E4F9C"
UTC = dt.timezone.utc


def run(argv: list[str], cwd: Path | None = None) -> str:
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
    evidence_path = Path(os.environ["WB_EVIDENCE_PATH"]).resolve()
    if any(runtime.iterdir()):
        raise RuntimeError(f"runtime directory must start empty: {runtime}")

    project = runtime / "project"
    state = runtime / "state"
    effects = state / "effects"
    project.mkdir()
    run(["git", "init"], project)
    run(["git", "config", "user.email", "stage-g@example.invalid"], project)
    run(["git", "config", "user.name", "Stage G Canary"], project)
    (project / "README.md").write_text("disposable Stage G outbound canary\n", encoding="utf-8")
    run(["git", "add", "README.md"], project)
    run(["git", "commit", "-m", "seed disposable Stage G canary"], project)
    run(["git", "checkout", "-b", "canary/stage-g-browser"], project)

    store = wb.Store(state / "bridge.sqlite3")
    try:
        store.register_project(
            "stage-g-project",
            project,
            "canary/stage-g-browser",
            ["main", "master"],
        )
        issued = dt.datetime.now(UTC)
        command = wb.CommandEnvelope.from_object(
            {
                "protocol_version": 1,
                "command_id": "stage-g-command-20260827T091400Z",
                "project_id": "stage-g-project",
                "conversation_id": "stage-g-conversation-20260827T091400Z",
                "action": "doctor",
                "payload": {},
                "idempotency_key": "stage-g-idempotency-20260827T091400Z",
                "issued_at": issued.isoformat().replace("+00:00", "Z"),
                "deadline": (issued + dt.timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
                "preconditions": {},
                "source": {
                    "provider": "stage-g-canary",
                    "message_id": "stage-g-source-20260827T091400Z",
                },
            }
        )
        accepted = store.accept(command, effects)
        task = accepted["task"]
        store.mark_effect_running(
            task["effect_key"],
            {"pid": None, "boot_id": None, "start_ticks": None},
        )
        result = wb.EffectResult(
            protocol_version=1,
            effect_key=task["effect_key"],
            task_id=task["task_id"],
            status="SUCCEEDED",
            started_at=wb.utcnow(),
            finished_at=wb.utcnow(),
            exit_code=0,
            stdout_artifact=None,
            stderr_artifact=None,
            data={
                "marker": MARKER,
                "purpose": "harmless disposable Playwright outbound qualification",
            },
            error=None,
        )
        message_id = store.complete_effect(result)
        row = store.connection.execute(
            "SELECT * FROM outbox WHERE message_id=?", (message_id,)
        ).fetchone()
        payload = json.loads(row["payload_json"])
        framed = f"{wb.RESULT_BEGIN}\n{wb.canonical_json(payload)}\n{wb.RESULT_END}"
        (runtime / "framed_result.txt").write_text(framed, encoding="utf-8")
        (runtime / "ack_token.txt").write_text(row["ack_token"], encoding="utf-8")

        evidence = {
            "schema": "web-bridge-stage-g-outbox/v1",
            "created_at": wb.utcnow(),
            "runtime_dir": str(runtime),
            "database_path": str(state / "bridge.sqlite3"),
            "project_root": str(project),
            "project_branch": run(["git", "branch", "--show-current"], project),
            "project_head": run(["git", "rev-parse", "HEAD"], project),
            "project_tree": run(["git", "rev-parse", "HEAD^{tree}"], project),
            "project_status": run(["git", "status", "--porcelain=v1", "--untracked-files=all"], project).splitlines(),
            "task_id": task["task_id"],
            "effect_key": task["effect_key"],
            "task_state": store.task(task["task_id"])["state"],
            "effect_state": store.effect(task["effect_key"])["state"],
            "message_id": message_id,
            "payload_message_id": payload["message_id"],
            "conversation_id": row["conversation_id"],
            "marker": MARKER,
            "outbox_state": row["state"],
            "outbox_attempts": row["attempts"],
            "ack_token_sha256": hashlib.sha256(row["ack_token"].encode()).hexdigest(),
            "payload_sha256": hashlib.sha256(row["payload_json"].encode()).hexdigest(),
            "framed_result_sha256": hashlib.sha256(framed.encode()).hexdigest(),
            "outbox_rows": store.connection.execute("SELECT COUNT(*) FROM outbox").fetchone()[0],
            "tasks": store.connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],
            "effects": store.connection.execute("SELECT COUNT(*) FROM effects").fetchone()[0],
        }
        evidence_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(evidence, indent=2))
    finally:
        store.close()


if __name__ == "__main__":
    main()
