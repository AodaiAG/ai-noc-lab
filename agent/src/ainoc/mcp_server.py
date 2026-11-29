"""MCP server: read-only tools for investigating the ai-noc-lab network.

The diagnosis agent starts this over stdio. You can also add it to any MCP
client (Claude Code, Claude Desktop) to investigate the lab interactively:

    claude mcp add ainoc -- python -m ainoc.mcp_server

Every tool is read-only: device commands go through the read-only allow-list
and the netops account; nothing here can change configuration.
stdout carries the MCP protocol, so this module never prints.
"""

from __future__ import annotations

import asyncio
import functools
import json
import time
from datetime import datetime, timezone
from functools import lru_cache

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .audit import audit
from .commands import READONLY_HELP, CommandNotAllowed
from .config import Settings, load_settings
from .devices import ReadOnlySessions, truncate
from .inventory import Inventory
from .syslog_store import device_logs
from .zabbix_api import ZabbixAPI

mcp = MCPServer(
    name="ainoc",
    instructions=(
        "Read-only tools for the ai-noc-lab network: topology, Zabbix alerts and metrics, "
        "device show commands, central syslog and each device's intended configuration."
    ),
)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INTENDED_FILES = ("frr.conf", "nftables.nft", "setup.sh", "dnsmasq.conf")


@lru_cache(maxsize=1)
def _ctx() -> tuple[Settings, Inventory, ReadOnlySessions]:
    settings = load_settings()
    inventory = Inventory.load(settings.inventory_path)
    return settings, inventory, ReadOnlySessions(inventory, settings)


def _zabbix(settings: Settings) -> ZabbixAPI:
    return ZabbixAPI(settings.zabbix_url, settings.zabbix_user, settings.zabbix_password)


def reported(fn):
    """Turn failures into ToolError so the model sees the reason and can adapt.

    MCPServer only forwards the message of a ToolError; any other exception is
    reported to the client as a generic crash.
    """
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError(str(e) if isinstance(e, ValueError) else f"{type(e).__name__}: {e}") from e
    return wrapper


def _iso(ts: int | str) -> str:
    return datetime.fromtimestamp(int(ts), timezone.utc).isoformat(timespec="seconds")


@mcp.tool(annotations=READ_ONLY)
@reported
async def list_devices() -> str:
    """Lab topology and inventory: every device with its role, management and loopback
    IPs, interfaces (IP, peer device:interface), the list of links, the services
    (DNS, web) and the expected number of OSPF neighbours per router. Start here."""
    _, inventory, _ = _ctx()
    return json.dumps(inventory.summary(), indent=1)


@mcp.tool(annotations=READ_ONLY)
@reported
async def get_active_alerts() -> str:
    """All problems currently open in Zabbix (oldest first): host, trigger name,
    severity, when it started, and the latest value of the item behind it."""
    settings, _, _ = _ctx()
    async with _zabbix(settings) as zbx:
        alerts = await zbx.active_problems()
    for a in alerts:
        a["started"] = _iso(a.pop("event_time"))
    return json.dumps(alerts, indent=1) if alerts else "No active problems."


@mcp.tool(annotations=READ_ONLY)
@reported
async def list_metrics(device: str) -> str:
    """Everything Zabbix monitors on one device: item key, name, latest value and when
    it was collected. Use the keys with get_metric_history."""
    settings, inventory, _ = _ctx()
    inventory.device(device)
    async with _zabbix(settings) as zbx:
        items = await zbx.host_items(device)
    rows = [
        {
            "key": i["key_"],
            "name": i["name"],
            "last_value": f"{i['lastvalue']}{i.get('units', '')}",
            "collected": _iso(i["lastclock"]) if int(i.get("lastclock") or 0) else "never",
            **({"error": i["error"]} if i.get("error") else {}),
        }
        for i in items
    ]
    return json.dumps(rows, indent=1)


@mcp.tool(annotations=READ_ONLY)
@reported
async def get_metric_history(device: str, item_key: str, minutes: int = 30) -> str:
    """Values of one Zabbix item over the last N minutes (max 240), oldest first.
    Useful to see when something changed, e.g. item_key 'ospf.neighbors.full' or
    'net.if.status[eth2]'."""
    settings, inventory, _ = _ctx()
    inventory.device(device)
    minutes = max(1, min(int(minutes), 240))
    async with _zabbix(settings) as zbx:
        history = await zbx.item_history(device, item_key, since=int(time.time()) - minutes * 60)
    if not history:
        return f"No values for {item_key} on {device} in the last {minutes} minutes."
    return "\n".join(f"{_iso(h['clock'])}  {h['value']}" for h in history)


@mcp.tool(annotations=READ_ONLY)
@reported
async def run_show_command(device: str, command: str) -> str:
    """Run one read-only command on a lab device over SSH and return its output.

    Routers and the firewall run FRRouting: use 'show ...' commands (vtysh syntax,
    similar to Cisco IOS), e.g. 'show ip ospf neighbor', 'show ip ospf interface eth2',
    'show interface brief', 'show ip route', 'show running-config'.
    Linux-level reads: 'ip -br addr', 'ip -br link', 'ip route', 'bridge vlan show',
    'tc qdisc show', 'nft list ruleset' (firewall rules on fw1), 'ps', 'top',
    'netstat -lntu', 'logs 100'. Reachability: 'ping <ip>', 'traceroute <ip>',
    'dig @<server> <name>', 'nc -z <ip> <port>', 'curl -I http://<ip>/'.
    Anything else is rejected; the error lists the full allow-list."""
    settings, inventory, sessions = _ctx()
    try:
        output = await asyncio.to_thread(sessions.run, device, command)
    except CommandNotAllowed as e:
        audit(settings.audit_log, "readonly_command_denied", device=device, command=command, reason=str(e))
        raise ValueError(f"{e}\n\n{READONLY_HELP}") from None
    except ValueError:
        raise
    except Exception as e:
        audit(settings.audit_log, "readonly_command_error", device=device, command=command, error=repr(e))
        raise RuntimeError(f"SSH to {device} failed: {type(e).__name__}: {e}") from None
    audit(settings.audit_log, "readonly_command", device=device, command=command)
    return f"{device}$ {command}\n{output}"


@mcp.tool(annotations=READ_ONLY)
@reported
async def get_syslog(device: str, minutes: int = 30, pattern: str = "") -> str:
    """Syslog lines the device sent to the central collector in the last N minutes
    (max 1440), optionally filtered by a case-insensitive regex. FRR logs OSPF
    adjacency changes here ('AdjChg'); dnsmasq logs starts and exits."""
    settings, inventory, _ = _ctx()
    dev = inventory.device(device)
    minutes = max(1, min(int(minutes), 1440))
    lines = device_logs(settings.syslog_dir, dev.mgmt_ip, minutes, pattern or None)
    if not lines:
        return f"No syslog lines from {device} ({dev.mgmt_ip}) in the last {minutes} minutes" + (
            f" matching '{pattern}'." if pattern else ".")
    return truncate("\n".join(lines))


@mcp.tool(annotations=READ_ONLY)
@reported
async def get_intended_config(device: str) -> str:
    """The configuration this device is supposed to have, from the lab repository
    (source of truth): FRR config, firewall rules, setup script, service config.
    Compare with 'show running-config' or 'nft list ruleset' to spot changes."""
    settings, inventory, _ = _ctx()
    inventory.device(device)
    parts = []
    for name in INTENDED_FILES:
        path = settings.lab_configs_dir / device / name
        if path.is_file():
            parts.append(f"===== {device}/{name} =====\n{path.read_text(encoding='utf-8')}")
    return "\n".join(parts) if parts else f"No intended configuration files for {device}."


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
