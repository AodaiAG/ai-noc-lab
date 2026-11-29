"""Slack: post incidents and diagnoses, collect Approve / Reject for proposed changes.

Uses Socket Mode, so the lab needs no public URL. Without Slack tokens the
service falls back to ConsoleNotifier, which logs the same information.
"""

from __future__ import annotations

import json
import logging

from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

from .audit import audit
from .config import Settings
from .incidents import Incident, IncidentManager

log = logging.getLogger("ainoc.slack")

SECTION_LIMIT = 2900       # Slack allows 3000 characters per section text


def _clip(text: str, limit: int = SECTION_LIMIT) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _alert_lines(alerts: list[dict]) -> str:
    return "\n".join(f"• *{a.get('host', '?')}*: {a.get('trigger_name', '?')} ({a.get('severity', '?')})" for a in alerts)


def opened_blocks(inc: Incident) -> list[dict]:
    return [
        {"type": "header", "text": {"type": "plain_text", "text": f"Incident #{inc.id}: investigating"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": _clip(
            f"{len(inc.alerts)} alert(s), the AI agent is investigating with read-only commands:\n"
            + _alert_lines(inc.alerts))}},
    ]


def diagnosis_blocks(inc: Incident) -> list[dict]:
    run = inc.run
    if run is None or run.diagnosis is None:
        return [
            {"type": "header", "text": {"type": "plain_text", "text": f"Incident #{inc.id}: diagnosis failed"}},
            {"type": "section", "text": {"type": "mrkdwn", "text": _clip(
                f"{_alert_lines(inc.alerts)}\n\n*Error:* {run.error if run else 'no result'}")}},
        ]
    d = run.diagnosis
    blocks: list[dict] = [
        {"type": "header", "text": {"type": "plain_text", "text": _clip(f"Incident #{inc.id}: {d.summary}", 150)}},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*Root cause device*\n{d.root_cause_device}"},
            {"type": "mrkdwn", "text": f"*Category*\n{d.category}"},
            {"type": "mrkdwn", "text": f"*Confidence*\n{d.confidence}"},
            {"type": "mrkdwn", "text": f"*Investigation*\n{len(run.tool_calls)} tool calls, {run.duration_s:.0f}s"},
        ]},
        {"type": "section", "text": {"type": "mrkdwn", "text": _clip(f"*Root cause*\n{d.root_cause}\n\n*Impact*\n{d.impact}")}},
        {"type": "section", "text": {"type": "mrkdwn", "text": _clip(
            "*Evidence*\n" + "\n".join(f"• {e}" for e in d.evidence))}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": _clip("Alerts: " + "; ".join(
            f"{a.get('host')}: {a.get('trigger_name')}" for a in inc.alerts), 2000)}]},
    ]
    if d.has_change:
        c = d.proposed_change
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _clip(
            f"*Proposed change on {c.device}* (configure terminal)\n```{chr(10).join(c.commands)}```\n"
            f"*Why:* {c.rationale}\n*Rollback:*\n```{chr(10).join(c.rollback) or '(none given)'}```")}})
        if inc.change_status == "pending":
            blocks.append({"type": "actions", "elements": [
                {"type": "button", "style": "primary", "action_id": "ainoc_approve", "value": str(inc.id),
                 "text": {"type": "plain_text", "text": "Approve and apply"},
                 "confirm": {"title": {"type": "plain_text", "text": "Apply this change?"},
                             "text": {"type": "plain_text", "text": f"The commands will be applied to {c.device}."},
                             "confirm": {"type": "plain_text", "text": "Apply"},
                             "deny": {"type": "plain_text", "text": "Cancel"}}},
                {"type": "button", "style": "danger", "action_id": "ainoc_reject", "value": str(inc.id),
                 "text": {"type": "plain_text", "text": "Reject"}},
            ]})
        else:
            blocks.append({"type": "context", "elements": [
                {"type": "mrkdwn", "text": f"Change status: *{inc.change_status}*"}]})
    if d.manual_steps:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _clip(
            "*Manual steps (not automated)*\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(d.manual_steps, 1)))}})
    return blocks


class SlackNotifier:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.channel = settings.slack_channel
        self.app = AsyncApp(token=settings.slack_bot_token)
        self.handler = AsyncSocketModeHandler(self.app, settings.slack_app_token)
        self.manager: IncidentManager | None = None
        self.app.action("ainoc_approve")(self._on_approve)
        self.app.action("ainoc_reject")(self._on_reject)

    def bind(self, manager: IncidentManager) -> None:
        self.manager = manager

    async def start(self) -> None:
        await self.handler.connect_async()

    async def stop(self) -> None:
        await self.handler.close_async()

    async def _thread(self, inc: Incident, text: str) -> None:
        if inc.slack_ts:
            await self.app.client.chat_postMessage(channel=inc.slack_channel, thread_ts=inc.slack_ts, text=text)

    async def _refresh(self, inc: Incident) -> None:
        if inc.slack_ts:
            await self.app.client.chat_update(channel=inc.slack_channel, ts=inc.slack_ts,
                                              text=f"Incident #{inc.id}", blocks=diagnosis_blocks(inc))

    async def incident_opened(self, inc: Incident) -> None:
        resp = await self.app.client.chat_postMessage(channel=self.channel, text=f"Incident #{inc.id}: investigating",
                                                      blocks=opened_blocks(inc))
        inc.slack_channel, inc.slack_ts = resp["channel"], resp["ts"]

    async def diagnosis_ready(self, inc: Incident) -> None:
        await self._refresh(inc)

    async def related_alert(self, inc: Incident, alert: dict) -> None:
        await self._thread(inc, f"Related alert: *{alert.get('host')}*: {alert.get('trigger_name')}")

    async def resolved(self, inc: Incident) -> None:
        await self._thread(inc, f"All {len(inc.alerts)} alert(s) for incident #{inc.id} have cleared.")

    async def change_result(self, inc: Incident, user: str, ok: bool, detail: str) -> None:
        await self._refresh(inc)
        if detail == "rejected":
            await self._thread(inc, f"<@{user}> rejected the proposed change. Nothing was applied.")
        elif ok:
            await self._thread(inc, f"Change applied after approval by <@{user}>:\n```{_clip(detail, 2500)}```")
        else:
            await self._thread(inc, f"Change approved by <@{user}> FAILED:\n```{_clip(detail, 2500)}```")

    async def _on_approve(self, ack, body) -> None:
        await ack()
        user, incident_id = body["user"]["id"], int(body["actions"][0]["value"])
        audit(self.settings.audit_log, "change_approved", incident=incident_id, slack_user=user)
        inc = self.manager.incidents.get(incident_id) if self.manager else None
        if inc:
            await self._thread(inc, f"<@{user}> approved the change. Applying…")
            await self.manager.approve(incident_id, f"slack:{user}")

    async def _on_reject(self, ack, body) -> None:
        await ack()
        user, incident_id = body["user"]["id"], int(body["actions"][0]["value"])
        audit(self.settings.audit_log, "change_rejected", incident=incident_id, slack_user=user)
        if self.manager:
            await self.manager.reject(incident_id, user)


class ConsoleNotifier:
    """Used when Slack is not configured: same events, written to the log."""

    def bind(self, manager: IncidentManager) -> None:
        self.manager = manager

    async def start(self) -> None:
        log.warning("Slack is not configured (SLACK_BOT_TOKEN/SLACK_APP_TOKEN/SLACK_CHANNEL); logging to console.")

    async def stop(self) -> None:
        pass

    async def incident_opened(self, inc: Incident) -> None:
        log.info("incident #%s opened with %d alert(s)", inc.id, len(inc.alerts))

    async def diagnosis_ready(self, inc: Incident) -> None:
        log.info("incident #%s diagnosis:\n%s", inc.id, json.dumps(inc.run.to_dict() if inc.run else None, indent=1))

    async def related_alert(self, inc: Incident, alert: dict) -> None:
        log.info("incident #%s related alert: %s %s", inc.id, alert.get("host"), alert.get("trigger_name"))

    async def resolved(self, inc: Incident) -> None:
        log.info("incident #%s resolved", inc.id)

    async def change_result(self, inc: Incident, user: str, ok: bool, detail: str) -> None:
        log.info("incident #%s change by %s ok=%s: %s", inc.id, user, ok, detail)
