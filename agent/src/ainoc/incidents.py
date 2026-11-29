"""Group alerts into incidents, diagnose each incident once, track approvals.

A first alert opens an incident and starts a short collection window, because a
single fault usually raises several alerts within seconds (both ends of a link,
every OSPF neighbour, service probes). When the window closes, all collected
alerts are diagnosed together. Alerts that arrive shortly after are attached to
the same incident as related alerts instead of starting a new investigation.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Protocol

from .diagnose import DiagnosisRun

log = logging.getLogger("ainoc.incidents")

FOLLOW_UP_SECONDS = 600


@dataclass
class Incident:
    id: int
    created: float
    alerts: list[dict] = field(default_factory=list)
    state: str = "collecting"           # collecting | diagnosing | diagnosed | resolved
    resolved_events: set[str] = field(default_factory=set)
    run: DiagnosisRun | None = None
    change_status: str | None = None    # pending | applying | applied | failed | rejected
    slack_channel: str | None = None
    slack_ts: str | None = None

    @property
    def event_ids(self) -> set[str]:
        return {str(a["event_id"]) for a in self.alerts}

    @property
    def change(self):
        if self.run and self.run.diagnosis and self.run.diagnosis.has_change:
            return self.run.diagnosis.proposed_change
        return None


class Notifier(Protocol):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def incident_opened(self, inc: Incident) -> None: ...
    async def diagnosis_ready(self, inc: Incident) -> None: ...
    async def related_alert(self, inc: Incident, alert: dict) -> None: ...
    async def resolved(self, inc: Incident) -> None: ...
    async def change_result(self, inc: Incident, user: str, ok: bool, detail: str) -> None: ...


DiagnoseFn = Callable[[list[dict]], Awaitable[DiagnosisRun]]
ApplyFn = Callable[[str, list[str], str], str]          # (device, commands, approved_by) -> output


class IncidentManager:
    def __init__(self, window: float, diagnose_fn: DiagnoseFn, apply_fn: ApplyFn, notifier: Notifier):
        self.window = window
        self.diagnose_fn = diagnose_fn
        self.apply_fn = apply_fn
        self.notifier = notifier
        self.incidents: dict[int, Incident] = {}
        self._next_id = 1
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()

    def _find_by_event(self, event_id: str) -> Incident | None:
        return next((i for i in self.incidents.values() if event_id in i.event_ids), None)

    def _latest_open(self) -> Incident | None:
        open_ = [i for i in self.incidents.values() if i.state != "resolved"]
        return max(open_, key=lambda i: i.created) if open_ else None

    async def on_problem(self, alert: dict) -> Incident:
        event_id = str(alert["event_id"])
        related_to: Incident | None = None
        async with self._lock:
            if existing := self._find_by_event(event_id):
                return existing                       # duplicate delivery
            inc = self._latest_open()
            if inc and inc.state == "collecting":
                inc.alerts.append(alert)
                return inc
            if inc and time.monotonic() - inc.created < FOLLOW_UP_SECONDS:
                inc.alerts.append(alert)
                related_to = inc
            else:
                inc = Incident(id=self._next_id, created=time.monotonic(), alerts=[alert])
                self._next_id += 1
                self.incidents[inc.id] = inc
                task = asyncio.create_task(self._investigate(inc))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        if related_to:
            await self.notifier.related_alert(related_to, alert)
        return inc

    async def _investigate(self, inc: Incident) -> None:
        try:
            await asyncio.sleep(self.window)
            async with self._lock:
                inc.state = "diagnosing"
            await self.notifier.incident_opened(inc)
            inc.run = await self.diagnose_fn(list(inc.alerts))
            inc.state = "resolved" if inc.state == "resolved" else "diagnosed"
            if inc.change:
                inc.change_status = "pending"
            await self.notifier.diagnosis_ready(inc)
        except Exception:
            log.exception("investigation of incident %s failed", inc.id)

    async def on_recovery(self, event_id: str) -> Incident | None:
        async with self._lock:
            inc = self._find_by_event(str(event_id))
            if inc is None:
                return None
            inc.resolved_events.add(str(event_id))
            all_clear = inc.event_ids <= inc.resolved_events and inc.state != "resolved"
            if all_clear:
                inc.state = "resolved"
        if all_clear:
            await self.notifier.resolved(inc)
        return inc

    async def approve(self, incident_id: int, user: str) -> None:
        inc = self.incidents.get(incident_id)
        if inc is None or inc.change is None or inc.change_status != "pending":
            return
        change = inc.change
        inc.change_status = "applying"
        try:
            output = await asyncio.to_thread(self.apply_fn, change.device, change.commands, user)
        except Exception as e:
            inc.change_status = "failed"
            await self.notifier.change_result(inc, user, False, f"{type(e).__name__}: {e}")
            return
        inc.change_status = "applied"
        await self.notifier.change_result(inc, user, True, output)

    async def reject(self, incident_id: int, user: str) -> None:
        inc = self.incidents.get(incident_id)
        if inc is None or inc.change_status != "pending":
            return
        inc.change_status = "rejected"
        await self.notifier.change_result(inc, user, False, "rejected")
