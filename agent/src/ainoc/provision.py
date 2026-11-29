"""Configure Zabbix from inventory/lab.yaml: templates, hosts, triggers, webhook.

    ainoc provision           create whatever is missing (safe to re-run)
    ainoc provision --reset   delete every AINOC object first, then recreate

Monitoring design:
  routers, firewall, switch  SNMP v2c: interface status/traffic (LLD), ICMP,
                             per-container CPU, OSPF neighbour count (routers)
  servers, client1           Zabbix agent: availability, service processes,
                             and user-perspective DNS/HTTP/latency probes
  syslog-collector           Zabbix agent (active): critical events in syslog
"""

from __future__ import annotations

import asyncio
import logging

from .config import Settings
from .inventory import AGENT_ROLES, SNMP_ROLES, Inventory
from .zabbix_api import ZabbixAPI, ZabbixError

log = logging.getLogger("ainoc.provision")

HOST_GROUP = "AINOC Lab"
TEMPLATE_GROUP = "AINOC Templates"
MEDIA_TYPE = "AINOC Agent"
ACTION = "AINOC: send problems to the AI agent"
SYSLOG_HOST = "syslog-collector"

# Zabbix API constants
ITEM_AGENT, ITEM_SIMPLE, ITEM_AGENT_ACTIVE, ITEM_SNMP = 0, 3, 7, 20
FLOAT, LOG, UINT = 0, 2, 3
PP_MULTIPLIER, PP_CHANGE_PER_SECOND = 1, 10
SEV_WARNING, SEV_AVERAGE, SEV_HIGH, SEV_DISASTER = 2, 3, 4, 5
IFACE_AGENT, IFACE_SNMP = 1, 2

SYSLOG_KEY = 'log[/var/log/remote/network.log,"{$SYSLOG.ALERT.REGEX}",,,skip]'


def extend_oid(name: str) -> str:
    """OID of NET-SNMP-EXTEND-MIB::nsExtendOutput1Line."<name>"."""
    return "1.3.6.1.4.1.8072.1.3.2.3.1.1." + ".".join([str(len(name)), *(str(ord(c)) for c in name)])


def _pp(*steps: tuple[int, str]) -> list[dict]:
    return [{"type": t, "params": p, "error_handler": 0, "error_handler_params": ""} for t, p in steps]


def _tags(component: str) -> list[dict]:
    return [{"tag": "component", "value": component}]


def templates(inv: Inventory) -> dict[str, dict]:
    dns, web = inv.services["dns"], inv.services["web"]
    return {
        "AINOC Network Device": {
            "items": [
                {"name": "ICMP reachability", "key_": "icmpping", "type": ITEM_SIMPLE, "value_type": UINT,
                 "delay": "30s"},
                {"name": "Container CPU utilisation", "key_": "cpu.container.util", "type": ITEM_SNMP,
                 "snmp_oid": extend_oid("cpu_usec"), "value_type": FLOAT, "units": "%", "delay": "30s",
                 # usage_usec per second / 10_000 = percent of one core
                 "preprocessing": _pp((PP_CHANGE_PER_SECOND, ""), (PP_MULTIPLIER, "0.0001"))},
            ],
            "triggers": [
                {"description": "{HOST.NAME} is unreachable (ICMP)", "priority": SEV_DISASTER, "tags": _tags("availability"),
                 "expression": "max(/AINOC Network Device/icmpping,#3)=0"},
                {"description": "High CPU on {HOST.NAME} (over 80% for 1m)", "priority": SEV_AVERAGE, "tags": _tags("cpu"),
                 "expression": "min(/AINOC Network Device/cpu.container.util,1m)>80"},
            ],
            "discovery": {
                "rule": {"name": "Network interfaces", "key_": "net.if.discovery", "type": ITEM_SNMP,
                         "snmp_oid": "discovery[{#IFNAME},1.3.6.1.2.1.2.2.1.2]", "delay": "5m",
                         # data interfaces only: eth1.., VLAN sub-interfaces; not eth0 (mgmt), lo, br0
                         "filter": {"evaltype": 0, "conditions": [
                             {"macro": "{#IFNAME}", "value": r"^eth[1-9][0-9]*(\.[0-9]+)?$", "operator": 8}]}},
                "items": [
                    {"name": "Interface {#IFNAME}: operational status", "key_": "net.if.status[{#IFNAME}]",
                     "type": ITEM_SNMP, "snmp_oid": "1.3.6.1.2.1.2.2.1.8.{#SNMPINDEX}", "value_type": UINT,
                     "delay": "30s"},
                    {"name": "Interface {#IFNAME}: bits received", "key_": "net.if.in[{#IFNAME}]",
                     "type": ITEM_SNMP, "snmp_oid": "1.3.6.1.2.1.31.1.1.1.6.{#SNMPINDEX}", "value_type": FLOAT,
                     "units": "bps", "delay": "1m",
                     "preprocessing": _pp((PP_CHANGE_PER_SECOND, ""), (PP_MULTIPLIER, "8"))},
                    {"name": "Interface {#IFNAME}: bits sent", "key_": "net.if.out[{#IFNAME}]",
                     "type": ITEM_SNMP, "snmp_oid": "1.3.6.1.2.1.31.1.1.1.10.{#SNMPINDEX}", "value_type": FLOAT,
                     "units": "bps", "delay": "1m",
                     "preprocessing": _pp((PP_CHANGE_PER_SECOND, ""), (PP_MULTIPLIER, "8"))},
                ],
                "triggers": [
                    # 1 = up; anything else (down, lowerLayerDown...) is a problem
                    {"description": "Interface {#IFNAME} is down on {HOST.NAME}", "priority": SEV_HIGH,
                     "tags": _tags("interface"),
                     "expression": "last(/AINOC Network Device/net.if.status[{#IFNAME}])<>1"},
                ],
            },
        },
        "AINOC OSPF": {
            "macros": [{"macro": "{$OSPF.NEIGHBORS.EXPECTED}", "value": "0"}],
            "items": [
                {"name": "OSPF neighbours in Full state", "key_": "ospf.neighbors.full", "type": ITEM_SNMP,
                 "snmp_oid": extend_oid("ospf_full"), "value_type": UINT, "delay": "30s"},
            ],
            "triggers": [
                {"description": "OSPF neighbours below expected on {HOST.NAME}", "priority": SEV_HIGH,
                 "tags": _tags("ospf"),
                 "expression": "last(/AINOC OSPF/ospf.neighbors.full)<{$OSPF.NEIGHBORS.EXPECTED}"},
            ],
        },
        "AINOC Linux Server": {
            "items": [
                {"name": "Zabbix agent ping", "key_": "agent.ping", "type": ITEM_AGENT, "value_type": UINT,
                 "delay": "30s"},
            ],
            "triggers": [
                {"description": "Zabbix agent on {HOST.NAME} is unreachable", "priority": SEV_AVERAGE,
                 "tags": _tags("availability"), "expression": "nodata(/AINOC Linux Server/agent.ping,2m)=1"},
            ],
        },
        "AINOC DNS Server": {
            "items": [
                {"name": f"Processes: {dns.process}", "key_": f"proc.num[{dns.process}]", "type": ITEM_AGENT,
                 "value_type": UINT, "delay": "30s"},
            ],
            "triggers": [
                {"description": f"{dns.process} is not running on {{HOST.NAME}}", "priority": SEV_HIGH,
                 "tags": _tags("service"), "expression": f"last(/AINOC DNS Server/proc.num[{dns.process}])=0"},
            ],
        },
        "AINOC Web Server": {
            "items": [
                {"name": f"Processes: {web.process}", "key_": f"proc.num[,,,{web.process}]", "type": ITEM_AGENT,
                 "value_type": UINT, "delay": "30s"},
            ],
            "triggers": [
                {"description": "Web server process is not running on {HOST.NAME}", "priority": SEV_HIGH,
                 "tags": _tags("service"), "expression": f"last(/AINOC Web Server/proc.num[,,,{web.process}])=0"},
            ],
        },
        "AINOC User Probe": {
            "macros": [
                {"macro": "{$PROBE.DNS.SERVER}", "value": dns.ip},
                {"macro": "{$PROBE.DNS.NAME}", "value": dns.test_name or "web1.lab.local"},
                {"macro": "{$PROBE.WEB.IP}", "value": web.ip},
            ],
            "items": [
                {"name": "DNS resolution from the client LAN", "type": ITEM_AGENT, "value_type": UINT, "delay": "30s",
                 "key_": "net.dns[{$PROBE.DNS.SERVER},{$PROBE.DNS.NAME},A,2,1]"},
                {"name": "HTTP to web1 from the client LAN", "type": ITEM_AGENT, "value_type": UINT, "delay": "30s",
                 "key_": "net.tcp.service[http,{$PROBE.WEB.IP},80]"},
                {"name": "HTTP response time to web1", "type": ITEM_AGENT, "value_type": FLOAT, "units": "s",
                 "delay": "30s", "key_": "net.tcp.service.perf[http,{$PROBE.WEB.IP},80]"},
            ],
            "triggers": [
                {"description": "DNS resolution failing from {HOST.NAME}", "priority": SEV_HIGH, "tags": _tags("dns"),
                 "expression": "max(/AINOC User Probe/net.dns[{$PROBE.DNS.SERVER},{$PROBE.DNS.NAME},A,2,1],#2)=0"},
                {"description": "Web service unreachable from {HOST.NAME}", "priority": SEV_HIGH, "tags": _tags("web"),
                 "expression": "max(/AINOC User Probe/net.tcp.service[http,{$PROBE.WEB.IP},80],#2)=0"},
                {"description": "High latency to web1 from {HOST.NAME} (over 150 ms)", "priority": SEV_AVERAGE,
                 "tags": _tags("latency"),
                 "expression": "avg(/AINOC User Probe/net.tcp.service.perf[http,{$PROBE.WEB.IP},80],1m)>0.15"},
            ],
        },
        "AINOC Syslog": {
            "macros": [{"macro": "{$SYSLOG.ALERT.REGEX}", "value": "AdjChg|exiting on receipt|segfault|Out of memory"}],
            "items": [
                {"name": "Critical network events in syslog", "key_": SYSLOG_KEY, "type": ITEM_AGENT_ACTIVE,
                 "value_type": LOG, "delay": "10s"},
            ],
            "triggers": [
                {"description": "Network event in syslog: {ITEM.LASTVALUE}", "priority": SEV_WARNING,
                 "tags": _tags("syslog"), "expression": f"count(/AINOC Syslog/{SYSLOG_KEY},2m)>0"},
            ],
        },
    }


def role_templates(role: str, services: tuple[str, ...]) -> list[str]:
    if role in ("router", "firewall"):
        return ["AINOC Network Device", "AINOC OSPF"]
    if role == "switch":
        return ["AINOC Network Device"]
    names = ["AINOC Linux Server"]
    if role == "client":
        names.append("AINOC User Probe")
    if "dns" in services:
        names.append("AINOC DNS Server")
    if "web" in services:
        names.append("AINOC Web Server")
    return names


WEBHOOK_SCRIPT = """\
var params = JSON.parse(value);
var request = new HttpRequest();
request.addHeader('Content-Type: application/json');
var response = request.post(params.URL, JSON.stringify(params));
if (request.getStatus() < 200 || request.getStatus() >= 300) {
    throw 'AINOC agent returned HTTP ' + request.getStatus() + ': ' + response;
}
return 'OK';
"""

WEBHOOK_PARAMS = {
    "event_id": "{EVENT.ID}",
    "event_value": "{EVENT.VALUE}",
    "event_status": "{EVENT.STATUS}",
    "host": "{HOST.HOST}",
    "trigger_name": "{EVENT.NAME}",
    "severity": "{EVENT.SEVERITY}",
    "item_value": "{ITEM.LASTVALUE}",
    "event_time": "{EVENT.DATE} {EVENT.TIME}",
    "trigger_id": "{TRIGGER.ID}",
}


class Provisioner:
    def __init__(self, zbx: ZabbixAPI, inv: Inventory, settings: Settings):
        self.zbx, self.inv, self.settings = zbx, inv, settings

    async def _get_id(self, method: str, field: str, name: str, id_key: str, **extra) -> str | None:
        found = await self.zbx.call(method, {"output": [id_key], "filter": {field: [name]}, **extra})
        return found[0][id_key] if found else None

    async def global_macro(self, macro: str, value: str) -> None:
        found = await self.zbx.call("usermacro.get", {"globalmacro": True, "output": ["globalmacroid"],
                                                      "filter": {"macro": macro}})
        if not found:
            await self.zbx.call("usermacro.createglobal", {"macro": macro, "value": value})

    async def group(self, kind: str, name: str) -> str:
        gid = await self._get_id(f"{kind}.get", "name", name, "groupid")
        if gid:
            return gid
        return (await self.zbx.call(f"{kind}.create", {"name": name}))["groupids"][0]

    async def template(self, name: str, spec: dict, tgroup: str) -> str:
        tid = await self._get_id("template.get", "host", name, "templateid")
        if tid:
            log.info("template %s exists", name)
            return tid
        tid = (await self.zbx.call("template.create", {
            "host": name, "groups": [{"groupid": tgroup}], "macros": spec.get("macros", []),
        }))["templateids"][0]
        if spec.get("items"):
            await self.zbx.call("item.create", [{**i, "hostid": tid} for i in spec["items"]])
        if spec.get("triggers"):
            await self.zbx.call("trigger.create", spec["triggers"])
        if disc := spec.get("discovery"):
            rule_id = (await self.zbx.call("discoveryrule.create", {**disc["rule"], "hostid": tid}))["itemids"][0]
            await self.zbx.call("itemprototype.create",
                                [{**i, "hostid": tid, "ruleid": rule_id} for i in disc["items"]])
            await self.zbx.call("triggerprototype.create", disc["triggers"])
        log.info("template %s created", name)
        return tid

    async def host(self, name: str, ip: str, iface_type: int, template_ids: list[str], group_id: str,
                   macros: list[dict], role: str) -> None:
        if await self._get_id("host.get", "host", name, "hostid"):
            log.info("host %s exists", name)
            return
        iface = {"type": iface_type, "main": 1, "useip": 1, "ip": ip, "dns": "",
                 "port": "161" if iface_type == IFACE_SNMP else "10050"}
        if iface_type == IFACE_SNMP:
            iface["details"] = {"version": 2, "bulk": 1, "community": "{$SNMP_COMMUNITY}"}
        await self.zbx.call("host.create", {
            "host": name, "groups": [{"groupid": group_id}], "interfaces": [iface],
            "templates": [{"templateid": t} for t in template_ids], "macros": macros,
            "tags": [{"tag": "role", "value": role}],
        })
        log.info("host %s created", name)

    async def webhook(self, group_id: str) -> None:
        mt_id = await self._get_id("mediatype.get", "name", MEDIA_TYPE, "mediatypeid")
        if not mt_id:
            params = [{"name": "URL", "value": self.settings.webhook_url}]
            params += [{"name": k, "value": v} for k, v in WEBHOOK_PARAMS.items()]
            mt_id = (await self.zbx.call("mediatype.create", {
                "name": MEDIA_TYPE, "type": 4, "script": WEBHOOK_SCRIPT, "timeout": "30s",
                "parameters": params, "status": 0,
                "message_templates": [
                    {"eventsource": 0, "recovery": 0, "subject": "Problem: {EVENT.NAME}",
                     "message": "{HOST.HOST}: {EVENT.NAME} ({EVENT.SEVERITY})"},
                    {"eventsource": 0, "recovery": 1, "subject": "Resolved: {EVENT.NAME}",
                     "message": "{HOST.HOST}: {EVENT.NAME} resolved"},
                ],
            }))["mediatypeids"][0]
            log.info("media type %s created -> %s", MEDIA_TYPE, self.settings.webhook_url)

        users = await self.zbx.call("user.get", {"output": ["userid"], "filter": {"username": self.settings.zabbix_user},
                                                 "selectMedias": ["mediatypeid", "sendto", "active", "severity", "period"]})
        if not users:
            raise ZabbixError(f"Zabbix user {self.settings.zabbix_user} not found")
        user = users[0]
        medias = user.get("medias", [])
        if not any(m["mediatypeid"] == mt_id for m in medias):
            keep = [{k: m[k] for k in ("mediatypeid", "sendto", "active", "severity", "period")} for m in medias]
            keep.append({"mediatypeid": mt_id, "sendto": "ainoc", "active": 0, "severity": 63,
                         "period": "1-7,00:00-24:00"})
            await self.zbx.call("user.update", {"userid": user["userid"], "medias": keep})

        if not await self._get_id("action.get", "name", ACTION, "actionid"):
            await self.zbx.call("action.create", {
                "name": ACTION, "eventsource": 0, "status": 0, "esc_period": "1h",
                "filter": {"evaltype": 0, "conditions": [{"conditiontype": 0, "operator": 0, "value": group_id}]},
                "operations": [{"operationtype": 0, "opmessage": {"default_msg": 1, "mediatypeid": mt_id},
                                "opmessage_usr": [{"userid": user["userid"]}]}],
                "recovery_operations": [{"operationtype": 11, "opmessage": {"default_msg": 1}}],
            })
            log.info("action created")

    async def reset(self) -> None:
        log.warning("deleting all AINOC objects")
        if aid := await self._get_id("action.get", "name", ACTION, "actionid"):
            await self.zbx.call("action.delete", [aid])
        if mid := await self._get_id("mediatype.get", "name", MEDIA_TYPE, "mediatypeid"):
            await self.zbx.call("mediatype.delete", [mid])
        if gid := await self._get_id("hostgroup.get", "name", HOST_GROUP, "groupid"):
            hosts = await self.zbx.call("host.get", {"output": ["hostid"], "groupids": [gid]})
            if hosts:
                await self.zbx.call("host.delete", [h["hostid"] for h in hosts])
            await self.zbx.call("hostgroup.delete", [gid])
        names = list(templates(self.inv))
        found = await self.zbx.call("template.get", {"output": ["templateid"], "filter": {"host": names}})
        if found:
            await self.zbx.call("template.delete", [t["templateid"] for t in found])
        if tg := await self._get_id("templategroup.get", "name", TEMPLATE_GROUP, "groupid"):
            await self.zbx.call("templategroup.delete", [tg])

    async def run(self) -> None:
        await self.global_macro("{$SNMP_COMMUNITY}", "ainoc-ro")
        tgroup = await self.group("templategroup", TEMPLATE_GROUP)
        hgroup = await self.group("hostgroup", HOST_GROUP)
        tids = {name: await self.template(name, spec, tgroup) for name, spec in templates(self.inv).items()}

        for dev in self.inv.devices.values():
            macros = []
            if dev.ospf_neighbors_expected is not None:
                macros.append({"macro": "{$OSPF.NEIGHBORS.EXPECTED}", "value": str(dev.ospf_neighbors_expected)})
            if dev.role in SNMP_ROLES:
                iface = IFACE_SNMP
            elif dev.role in AGENT_ROLES:
                iface = IFACE_AGENT
            else:
                continue
            await self.host(dev.name, dev.mgmt_ip, iface, [tids[t] for t in role_templates(dev.role, dev.services)],
                            hgroup, macros, dev.role)

        await self.host(SYSLOG_HOST, self.inv.monitoring["syslog_collector"], IFACE_AGENT, [tids["AINOC Syslog"]],
                        hgroup, [], "syslog")
        await self.webhook(hgroup)


async def wait_for_api(zbx: ZabbixAPI, timeout: float = 300) -> str:
    """Zabbix needs a minute or two on first start (database schema import)."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        try:
            return await zbx.call("apiinfo.version", {}, auth=False)
        except Exception as e:
            if loop.time() > deadline:
                raise ZabbixError(f"Zabbix API at {zbx.url} not reachable: {e}") from e
            log.info("waiting for Zabbix API at %s ...", zbx.url)
            await asyncio.sleep(5)


async def provision(settings: Settings, reset: bool = False) -> None:
    inv = Inventory.load(settings.inventory_path)
    zbx = ZabbixAPI(settings.zabbix_url, settings.zabbix_user, settings.zabbix_password)
    try:
        version = await wait_for_api(zbx)
        log.info("Zabbix %s at %s", version, settings.zabbix_url)
        await zbx.login()
        p = Provisioner(zbx, inv, settings)
        if reset:
            await p.reset()
        await p.run()
        log.info("done. Hosts and triggers are in group '%s'; alerts go to %s", HOST_GROUP, settings.webhook_url)
    finally:
        await zbx.close()
