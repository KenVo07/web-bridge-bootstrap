from __future__ import annotations

import json
import os
from pathlib import Path

import web_bridge as wb


def counts(store: wb.Store) -> dict[str, int]:
    return {
        "tasks": store.connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],
        "effects": store.connection.execute("SELECT COUNT(*) FROM effects").fetchone()[0],
        "outbox": store.connection.execute("SELECT COUNT(*) FROM outbox").fetchone()[0],
        "pending_or_sent_outbox": store.connection.execute(
            "SELECT COUNT(*) FROM outbox WHERE state IN ('PENDING','SENT')"
        ).fetchone()[0],
    }


def conversation(store: wb.Store, conversation_id: str) -> dict[str, object]:
    row = store.connection.execute(
        "SELECT conversation_id,logical_key,physical_locator,generation,status "
        "FROM conversations WHERE conversation_id=?",
        (conversation_id,),
    ).fetchone()
    if row is None:
        raise RuntimeError(f"missing conversation {conversation_id}")
    return dict(row)


def main() -> None:
    runtime = Path(os.environ["WB_STAGE_G_RUNTIME"]).resolve()
    prepared = json.loads(Path(os.environ["WB_PREPARED_EVIDENCE"]).read_text(encoding="utf-8"))
    outbound = json.loads(Path(os.environ["WB_OUTBOUND_EVIDENCE"]).read_text(encoding="utf-8"))
    phase = os.environ["WB_PHASE"]
    before_path = runtime / "rotation_before.json"
    store = wb.Store(runtime / "state" / "bridge.sqlite3")
    try:
        conversation_id = prepared["conversation_id"]
        if phase == "before":
            snapshot = {
                "observed_at": wb.utcnow(),
                "counts_before": counts(store),
                "conversation_before": conversation(store, conversation_id),
            }
            snapshot["session_id"] = store.rotate_transport(
                conversation_id, "playwright-cdp", outbound["url_after"]
            )
            snapshot["conversation_after_rotation"] = conversation(store, conversation_id)
            before_path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(snapshot, indent=2))
            return

        if phase != "after":
            raise RuntimeError(f"unknown phase {phase}")
        before = json.loads(before_path.read_text(encoding="utf-8"))
        reload_evidence = json.loads(
            Path(os.environ["WB_RELOAD_EVIDENCE"]).read_text(encoding="utf-8")
        )
        canonical_url = reload_evidence["after_reload"]["url"]
        session_id = store.rotate_transport(
            conversation_id, "playwright-cdp", canonical_url
        )
        after_counts = counts(store)
        evidence = {
            "schema": "web-bridge-stage-g-page-replacement/v1",
            "observed_at": wb.utcnow(),
            "conversation_id": conversation_id,
            "initial_delivery_url": outbound["url_after"],
            "canonical_url_after_reload": canonical_url,
            "before_reload": before,
            "after_reload_session_id": session_id,
            "conversation_after_reload": conversation(store, conversation_id),
            "counts_after_reload": after_counts,
            "logical_conversation_retained": (
                conversation(store, conversation_id)["conversation_id"] == conversation_id
                and conversation(store, conversation_id)["logical_key"] == conversation_id
            ),
            "no_duplicate_local_effect": after_counts["tasks"] == 1 and after_counts["effects"] == 1,
            "no_redelivery_after_ack": after_counts["pending_or_sent_outbox"] == 0,
        }
        Path(os.environ["WB_EVIDENCE_PATH"]).write_text(
            json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(evidence, indent=2))
    finally:
        store.close()


if __name__ == "__main__":
    main()
