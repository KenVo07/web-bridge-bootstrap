from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import web_bridge as wb


def row_dict(store: wb.Store, message_id: str) -> dict[str, object]:
    row = store.connection.execute(
        "SELECT message_id,state,attempts,sent_at,acked_at FROM outbox WHERE message_id=?",
        (message_id,),
    ).fetchone()
    if row is None:
        raise RuntimeError(f"missing outbox row {message_id}")
    return dict(row)


def main() -> None:
    runtime = Path(os.environ["WB_STAGE_G_RUNTIME"]).resolve()
    prepared = json.loads(Path(os.environ["WB_PREPARED_EVIDENCE"]).read_text(encoding="utf-8"))
    evidence_path = Path(os.environ["WB_EVIDENCE_PATH"]).resolve()
    exact_token = (runtime / "ack_token.txt").read_text(encoding="utf-8")
    store = wb.Store(runtime / "state" / "bridge.sqlite3")
    try:
        message_id = prepared["message_id"]
        before_mark_sent = row_dict(store, message_id)
        store.mark_sent(message_id)
        after_mark_sent = row_dict(store, message_id)

        forged_token = "ack-forged-stage-g-20260827T091400Z"
        forged_accepted = store.acknowledge(forged_token)
        after_forged = row_dict(store, message_id)

        exact_accepted = store.acknowledge(exact_token)
        after_exact = row_dict(store, message_id)
        exact_repeated = store.acknowledge(exact_token)
        after_exact_repeat = row_dict(store, message_id)

        evidence = {
            "schema": "web-bridge-stage-g-ack/v1",
            "observed_at": wb.utcnow(),
            "message_id": message_id,
            "ack_token_sha256": hashlib.sha256(exact_token.encode()).hexdigest(),
            "before_mark_sent": before_mark_sent,
            "after_provider_ui_without_ack": after_mark_sent,
            "forged_token_sha256": hashlib.sha256(forged_token.encode()).hexdigest(),
            "forged_accepted": forged_accepted,
            "after_forged": after_forged,
            "exact_accepted": exact_accepted,
            "after_exact": after_exact,
            "exact_repeated_idempotent": exact_repeated,
            "after_exact_repeat": after_exact_repeat,
            "sent_not_inferred_acked": after_mark_sent["state"] == "SENT",
            "forged_did_not_advance": not forged_accepted and after_forged["state"] == "SENT",
            "exact_advanced_to_acked": exact_accepted and after_exact["state"] == "ACKED",
        }
        evidence_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(evidence, indent=2))
    finally:
        store.close()


if __name__ == "__main__":
    main()
