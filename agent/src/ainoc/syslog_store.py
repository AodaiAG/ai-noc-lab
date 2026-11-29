"""Read device logs written by the central syslog collector (monitoring/syslog).

Lines look like: 2026-11-29T16:40:01.123456+00:00 172.20.30.11 ospfd[123]: AdjChg: ...
One file per source IP: <syslog_dir>/<mgmt_ip>.log
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

TAIL_BYTES = 2_000_000


def _read_tail(path: Path, max_bytes: int = TAIL_BYTES) -> list[str]:
    with path.open("rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - max_bytes))
        data = f.read().decode("utf-8", errors="replace")
    lines = data.splitlines()
    return lines[1:] if size > max_bytes else lines    # first line may be partial


def filter_lines(lines: list[str], since: datetime, pattern: str | None = None, max_lines: int = 200) -> list[str]:
    regex = re.compile(pattern, re.IGNORECASE) if pattern else None
    out = []
    for line in lines:
        stamp, _, _rest = line.partition(" ")
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when < since:
            continue
        if regex and not regex.search(line):
            continue
        out.append(line)
    return out[-max_lines:]


def device_logs(syslog_dir: Path, mgmt_ip: str, minutes: int, pattern: str | None = None,
                max_lines: int = 200) -> list[str]:
    path = syslog_dir / f"{mgmt_ip}.log"
    if not path.is_file():
        return []
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    return filter_lines(_read_tail(path), since, pattern, max_lines)
