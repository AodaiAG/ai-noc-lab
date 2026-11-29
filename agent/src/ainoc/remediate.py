"""Apply a change the human approved in Slack. Never called by the model.

Uses the separate "netadmin" account (login shell: vtysh, which behaves like
Cisco IOS, hence Netmiko device_type "cisco_ios"). The change is re-validated
against the change allow-list right before it is sent.
"""

from __future__ import annotations

from netmiko import ConnectHandler

from .audit import audit
from .commands import CommandNotAllowed, validate_change
from .config import Settings
from .inventory import Inventory


class ChangeFailed(RuntimeError):
    pass


def apply_change(settings: Settings, inventory: Inventory, device: str, commands: list[str],
                 approved_by: str) -> str:
    dev = inventory.device(device)
    if not dev.runs_frr:
        raise CommandNotAllowed(f"{device} is a {dev.role}; automated changes are limited to routers and the firewall")
    lines = validate_change(commands)

    audit(settings.audit_log, "change_start", device=device, commands=lines, approved_by=approved_by)
    conn = ConnectHandler(
        device_type="cisco_ios",
        host=dev.mgmt_ip,
        username=settings.netadmin_user,
        password=settings.netadmin_password,
        conn_timeout=10,
        auth_timeout=10,
        fast_cli=False,
    )
    try:
        output = conn.send_config_set(lines)
    finally:
        conn.disconnect()

    errors = [line for line in output.splitlines() if line.lstrip().startswith("%")]
    audit(settings.audit_log, "change_done", device=device, commands=lines, approved_by=approved_by,
          ok=not errors, output=output[-2000:])
    if errors:
        raise ChangeFailed("\n".join(errors))
    return output
