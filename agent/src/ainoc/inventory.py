"""The lab inventory (inventory/lab.yaml): devices, links, services."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

FRR_ROLES = {"router", "firewall"}       # nodes whose config lives in FRR
SNMP_ROLES = {"router", "firewall", "switch"}
AGENT_ROLES = {"server", "client"}


@dataclass(frozen=True)
class Interface:
    name: str
    ip: str | None = None
    peer: str | None = None              # "device:interface"
    note: str | None = None


@dataclass(frozen=True)
class Device:
    name: str
    role: str
    mgmt_ip: str
    loopback: str | None = None
    ospf_neighbors_expected: int | None = None
    services: tuple[str, ...] = ()
    interfaces: dict[str, Interface] = field(default_factory=dict)

    @property
    def runs_frr(self) -> bool:
        return self.role in FRR_ROLES


@dataclass(frozen=True)
class Service:
    name: str
    host: str
    ip: str
    port: int
    process: str
    test_name: str | None = None


class Inventory:
    def __init__(self, data: dict):
        self.raw = data
        self.lab = data["lab"]
        self.monitoring = data.get("monitoring", {})
        self.devices: dict[str, Device] = {}
        for name, d in data["devices"].items():
            interfaces = {
                ifname: Interface(name=ifname, **(spec or {}))
                for ifname, spec in (d.get("interfaces") or {}).items()
            }
            self.devices[name] = Device(
                name=name,
                role=d["role"],
                mgmt_ip=d["mgmt_ip"],
                loopback=d.get("loopback"),
                ospf_neighbors_expected=d.get("ospf_neighbors_expected"),
                services=tuple(d.get("services", ())),
                interfaces=interfaces,
            )
        self.services: dict[str, Service] = {
            name: Service(name=name, **spec) for name, spec in (data.get("services") or {}).items()
        }

    @classmethod
    def load(cls, path: Path) -> "Inventory":
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")))

    def device(self, name: str) -> Device:
        try:
            return self.devices[name]
        except KeyError:
            known = ", ".join(sorted(self.devices))
            raise ValueError(f"Unknown device '{name}'. Known devices: {known}") from None

    def by_mgmt_ip(self, ip: str) -> Device | None:
        return next((d for d in self.devices.values() if d.mgmt_ip == ip), None)

    def container(self, device: str) -> str:
        self.device(device)
        return f"{self.lab['container_prefix']}{device}"

    def links(self) -> list[tuple[str, str]]:
        """Each physical link once, as ("r1:eth1", "r2:eth1")."""
        seen: set[frozenset[str]] = set()
        out: list[tuple[str, str]] = []
        for dev in self.devices.values():
            for ifname, iface in dev.interfaces.items():
                if not iface.peer:
                    continue
                pair = frozenset({f"{dev.name}:{ifname}", iface.peer})
                if pair not in seen:
                    seen.add(pair)
                    out.append((f"{dev.name}:{ifname}", iface.peer))
        return out

    def summary(self) -> dict:
        """Compact view for the model: roles, addresses, links, services."""
        return {
            "devices": {
                d.name: {
                    "role": d.role,
                    "mgmt_ip": d.mgmt_ip,
                    **({"loopback": d.loopback} if d.loopback else {}),
                    **(
                        {"ospf_neighbors_expected": d.ospf_neighbors_expected}
                        if d.ospf_neighbors_expected is not None
                        else {}
                    ),
                    **({"services": list(d.services)} if d.services else {}),
                    "interfaces": {
                        i.name: {k: v for k, v in vars(i).items() if v and k != "name"}
                        for i in d.interfaces.values()
                    },
                }
                for d in self.devices.values()
            },
            "links": [f"{a} <-> {b}" for a, b in self.links()],
            "services": {s.name: vars(s) for s in self.services.values()},
            "notes": [
                "eth0 on every node is the out-of-band management network (not in OSPF).",
                "Routing: OSPF area 0 between r1, r2, r3 and fw1; point-to-point links.",
                "fw1 runs nftables (table inet fw1) and routes VLAN 10 and VLAN 20 for the servers.",
                "sw1 is a VLAN-aware Linux bridge: eth1 trunk to fw1, eth2 access VLAN 10, eth3 access VLAN 20.",
                "client1 is an end user on the client LAN; Zabbix runs DNS/HTTP/latency probes from it.",
            ],
        }
