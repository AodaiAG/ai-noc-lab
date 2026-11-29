"""Read-only SSH sessions to lab devices (Netmiko).

The agent logs in as "netops", whose login shell on every device is ainoc-rsh,
an allow-list shell (Netmiko device_type "linux"). Commands are validated here
first and again by the device. Connections are reused per device.
"""

from __future__ import annotations

import re
import threading

from netmiko import ConnectHandler
from netmiko.exceptions import NetmikoTimeoutException

from .commands import validate_readonly
from .config import Settings
from .inventory import Inventory

MAX_OUTPUT_CHARS = 15_000


def truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n[output truncated: {len(text) - limit} more characters]"


def prompt_pattern(device: str) -> str:
    """ainoc-rsh prints 'ainoc:<host>$ '; distinctive so output can't match it."""
    return rf"ainoc:{re.escape(device)}\$"


class ReadOnlySessions:
    def __init__(self, inventory: Inventory, settings: Settings):
        self.inventory = inventory
        self.settings = settings
        self._conns: dict[str, object] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, device: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(device, threading.Lock())

    def _connect(self, device: str):
        dev = self.inventory.device(device)
        conn = ConnectHandler(
            device_type="linux",
            host=dev.mgmt_ip,
            username=self.settings.netops_user,
            password=self.settings.netops_password,
            conn_timeout=10,
            auth_timeout=10,
            banner_timeout=10,
            fast_cli=False,
        )
        self._conns[device] = conn
        return conn

    def _drop(self, device: str) -> None:
        conn = self._conns.pop(device, None)
        if conn is not None:
            try:
                conn.disconnect()
            except Exception:
                pass

    def run(self, device: str, command: str) -> str:
        """Run one allow-listed command and return its output (blocking)."""
        cmd = validate_readonly(command)
        self.inventory.device(device)
        with self._lock(device):
            for attempt in (1, 2):
                conn = self._conns.get(device) or self._connect(device)
                try:
                    output = conn.send_command(cmd, expect_string=prompt_pattern(device), read_timeout=30)
                    return truncate(output)
                except (OSError, EOFError, NetmikoTimeoutException):
                    self._drop(device)          # stale session: reconnect once
                    if attempt == 2:
                        raise
        raise RuntimeError("unreachable")

    def close(self) -> None:
        for device in list(self._conns):
            self._drop(device)
