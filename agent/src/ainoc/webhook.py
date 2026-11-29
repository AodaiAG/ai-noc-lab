"""HTTP service: receives Zabbix webhooks, runs incidents, talks to Slack.

    ainoc serve --port 8000
    POST /alert      Zabbix media type "AINOC Agent" (created by `ainoc provision`)
    GET  /incidents  current incidents and their diagnoses (debugging)
    GET  /healthz
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict

from .config import Settings, load_settings
from .diagnose import diagnose
from .incidents import IncidentManager
from .inventory import Inventory
from .remediate import apply_change
from .slack_bot import ConsoleNotifier, SlackNotifier

log = logging.getLogger("ainoc.webhook")


class ZabbixEvent(BaseModel):
    """Body sent by the webhook media type; field names match its parameters."""

    model_config = ConfigDict(extra="allow")

    event_id: str
    event_value: str = "1"          # "1" = problem, "0" = recovery
    event_status: str = ""
    host: str = ""
    trigger_name: str = ""
    severity: str = ""
    item_value: str = ""
    event_time: str = ""
    trigger_id: str = ""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    inventory = Inventory.load(settings.inventory_path)
    notifier = SlackNotifier(settings) if settings.slack_enabled else ConsoleNotifier()

    async def diagnose_fn(alerts: list[dict]):
        return await diagnose(alerts, settings, inventory)

    def apply_fn(device: str, commands: list[str], approved_by: str) -> str:
        return apply_change(settings, inventory, device, commands, approved_by)

    manager = IncidentManager(settings.correlation_window, diagnose_fn, apply_fn, notifier)
    notifier.bind(manager)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await notifier.start()
        yield
        await notifier.stop()

    app = FastAPI(title="ai-noc-lab agent", lifespan=lifespan)

    @app.post("/alert")
    async def alert(event: ZabbixEvent) -> dict:
        if event.event_value == "0":
            inc = await manager.on_recovery(event.event_id)
            return {"status": "recovery", "incident": inc.id if inc else None}
        inc = await manager.on_problem({
            "event_id": event.event_id,
            "host": event.host,
            "trigger_name": event.trigger_name,
            "severity": event.severity,
            "item_value": event.item_value,
            "event_time": event.event_time,
            "status": "PROBLEM",
        })
        log.info("event %s (%s: %s) -> incident #%s", event.event_id, event.host, event.trigger_name, inc.id)
        return {"status": "accepted", "incident": inc.id}

    @app.get("/incidents")
    async def incidents() -> list[dict]:
        return [
            {
                "id": i.id,
                "state": i.state,
                "alerts": i.alerts,
                "resolved_events": sorted(i.resolved_events),
                "change_status": i.change_status,
                "result": i.run.to_dict() if i.run else None,
            }
            for i in manager.incidents.values()
        ]

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True, "slack": settings.slack_enabled, "model": settings.model}

    return app
