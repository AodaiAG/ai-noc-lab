"""Command allow-lists: what the agent may run, and what an approved change may contain.

Read-only rules mirror lab/images/netnode/ainoc-rsh, the restricted login shell
on every device. The agent checks here first; the device checks again. Either
check alone blocks a write.
"""

from __future__ import annotations

import re


class CommandNotAllowed(ValueError):
    pass


# --- read-only diagnostics ------------------------------------------------------

_ALLOWED_CHARS = re.compile(r"^[A-Za-z0-9 ./:_=@,+-]*$")
_HOST = re.compile(r"^[A-Za-z0-9.:_-]+$")

EXACT_COMMANDS = frozenset({
    "ip addr", "ip -br addr", "ip link", "ip -br link", "ip -s link", "ip route", "ip neigh",
    "bridge vlan show", "bridge link show", "bridge fdb show",
    "tc qdisc show", "tc -s qdisc show",
    "nft list ruleset",
    "ps", "top", "uptime", "netstat -lntu",
})

READONLY_HELP = """\
Allowed read-only commands (enforced by the agent and again by the device):
  show <...>                     any FRR operational command, e.g. show ip ospf neighbor,
                                 show ip ospf interface eth2, show ip route, show interface brief,
                                 show running-config
  ip addr | ip -br addr | ip link | ip -br link | ip -s link | ip route | ip neigh
  ip route get <ip>
  bridge vlan show | bridge link show | bridge fdb show
  tc qdisc show | tc -s qdisc show
  nft list ruleset
  ps | top | uptime | netstat -lntu
  ping <host> | traceroute <host>
  dig [@server] <name> [type]
  nc -z <host> <port>
  curl -I <http-url>
  logs [lines]                   last lines of the device's local syslog (max 500)
Not allowed: configuration commands, shell syntax (; | & $ > < quotes), anything else."""


def _is_host(token: str) -> bool:
    return bool(_HOST.match(token)) and not token.startswith("-")


def validate_readonly(command: str) -> str:
    """Return the normalised command, or raise CommandNotAllowed."""
    if not _ALLOWED_CHARS.match(command):
        raise CommandNotAllowed("unsupported characters (shell syntax and quotes are not allowed)")
    words = command.split()
    if not words:
        raise CommandNotAllowed("empty command")
    line = " ".join(words)

    if line in EXACT_COMMANDS:
        return line

    verb, args = words[0], words[1:]
    if verb == "show" and args:
        return line
    if verb in ("ping", "traceroute") and len(args) == 1 and _is_host(args[0]):
        return line
    if verb == "ip" and len(args) == 3 and args[:2] == ["route", "get"] and _is_host(args[2]):
        return line
    if verb == "dig" and 1 <= len(args) <= 3 and not any(a.startswith("-") for a in args):
        return line
    if verb == "nc" and len(args) == 3 and args[0] == "-z" and _is_host(args[1]) and args[2].isdigit():
        return line
    if verb == "curl" and len(args) == 2 and args[0] == "-I" and re.match(r"^https?://", args[1]):
        return line
    if verb == "logs" and (not args or (len(args) == 1 and args[0].isdigit() and int(args[0]) <= 500)):
        return line
    raise CommandNotAllowed(f"'{line}' is not on the read-only allow-list")


# --- approved changes (FRR configuration only) ----------------------------------

_CHANGE_PATTERNS = [
    re.compile(p)
    for p in (
        r"interface eth\d+(\.\d+)?",
        r"no shutdown",
        r"(no )?ip ospf (hello|dead)-interval( \d{1,5})?",
        r"ip ospf area (0|0\.0\.0\.0)",
        r"ip ospf network point-to-point",
        r"no ip ospf passive",
        r"exit",
    )
]
MAX_CHANGE_LINES = 10


def validate_change(commands: list[str]) -> list[str]:
    """Check a proposed FRR config change. Commands run inside 'configure terminal'.

    Deliberately narrow: bring an interface back up, fix OSPF interface settings.
    Anything else is reported to the human as a manual step instead.
    """
    lines = [" ".join(c.split()) for c in commands if c.strip()]
    if not lines:
        raise CommandNotAllowed("no commands in the proposed change")
    if len(lines) > MAX_CHANGE_LINES:
        raise CommandNotAllowed(f"too many lines (max {MAX_CHANGE_LINES})")
    if not lines[0].startswith("interface "):
        raise CommandNotAllowed("a change must start with 'interface <name>'")
    for line in lines:
        if not any(p.fullmatch(line) for p in _CHANGE_PATTERNS):
            raise CommandNotAllowed(f"'{line}' is not an allowed change command")
    return lines
