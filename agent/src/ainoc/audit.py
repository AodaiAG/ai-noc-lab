"""Append-only audit trail (JSON Lines) of everything the agent does to devices."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

_lock = threading.Lock()
log = logging.getLogger("ainoc.audit")


def audit(path: Path, action: str, **fields) -> None:
    record = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "action": action, **fields}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _lock, path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, default=str) + "\n")
    except OSError as e:
        # Never let a full disk or a permissions problem stop a diagnosis.
        log.error("cannot write audit log %s: %s; record was %s", path, e, record)
