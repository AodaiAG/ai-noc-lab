"""Minimal async client for the Zabbix 7.x JSON-RPC API."""

from __future__ import annotations

import itertools
from typing import Any

import httpx

SEVERITY_NAMES = {0: "Not classified", 1: "Information", 2: "Warning", 3: "Average", 4: "High", 5: "Disaster"}


class ZabbixError(RuntimeError):
    pass


class ZabbixAPI:
    def __init__(self, url: str, user: str, password: str, timeout: float = 20.0):
        self.url = url
        self.user = user
        self.password = password
        self._token: str | None = None
        self._ids = itertools.count(1)
        self._http = httpx.AsyncClient(timeout=timeout)

    async def __aenter__(self) -> "ZabbixAPI":
        await self.login()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def close(self) -> None:
        await self._http.aclose()

    async def login(self) -> None:
        self._token = await self.call("user.login", {"username": self.user, "password": self.password}, auth=False)

    async def call(self, method: str, params: Any = None, *, auth: bool = True) -> Any:
        headers = {"Content-Type": "application/json-rpc"}
        if auth:
            if self._token is None:
                await self.login()
            headers["Authorization"] = f"Bearer {self._token}"
        body = {"jsonrpc": "2.0", "method": method, "params": params if params is not None else {}, "id": next(self._ids)}
        resp = await self._http.post(self.url, json=body, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        if "error" in data:
            err = data["error"]
            raise ZabbixError(f"{method}: {err.get('message')} {err.get('data', '')}".strip())
        return data["result"]

    # --- helpers used by the agent and the eval harness ------------------------

    async def active_problems(self) -> list[dict]:
        """Current problems with host, trigger and latest item value, oldest first."""
        problems = await self.call("problem.get", {
            "output": ["eventid", "objectid", "name", "severity", "clock"],
            "source": 0, "object": 0, "recent": False,
            "sortfield": ["eventid"], "sortorder": "ASC",
        })
        if not problems:
            return []
        triggers = await self.call("trigger.get", {
            "triggerids": sorted({p["objectid"] for p in problems}),
            "output": ["triggerid"],
            "selectHosts": ["host"],
            "selectItems": ["key_", "lastvalue", "units"],
        })
        by_id = {t["triggerid"]: t for t in triggers}
        alerts = []
        for p in problems:
            t = by_id.get(p["objectid"], {})
            hosts = [h["host"] for h in t.get("hosts", [])]
            items = t.get("items", [])
            alerts.append({
                "event_id": p["eventid"],
                "host": hosts[0] if hosts else "unknown",
                "trigger_name": p["name"],
                "severity": SEVERITY_NAMES.get(int(p["severity"]), p["severity"]),
                "item_value": ", ".join(f"{i['key_']}={i['lastvalue']}{i.get('units', '')}" for i in items),
                "event_time": int(p["clock"]),
                "status": "PROBLEM",
            })
        return alerts

    async def host_id(self, host: str) -> str:
        hosts = await self.call("host.get", {"output": ["hostid"], "filter": {"host": [host]}})
        if not hosts:
            raise ZabbixError(f"host '{host}' is not monitored in Zabbix")
        return hosts[0]["hostid"]

    async def host_items(self, host: str) -> list[dict]:
        return await self.call("item.get", {
            "hostids": [await self.host_id(host)],
            "output": ["itemid", "key_", "name", "lastvalue", "lastclock", "units", "value_type", "state", "error"],
            "sortfield": "key_",
        })

    async def item_history(self, host: str, key: str, since: int, limit: int = 200) -> list[dict]:
        items = await self.call("item.get", {
            "hostids": [await self.host_id(host)],
            "output": ["itemid", "value_type", "units"],
            "filter": {"key_": [key]},
        })
        if not items:
            raise ZabbixError(f"no item with key '{key}' on host '{host}'")
        item = items[0]
        return await self.call("history.get", {
            "itemids": [item["itemid"]],
            "history": int(item["value_type"]),
            "time_from": since,
            "output": ["clock", "value"],
            "sortfield": "clock", "sortorder": "ASC",
            "limit": limit,
        })
