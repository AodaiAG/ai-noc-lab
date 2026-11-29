"""Scoring, syslog filtering, provisioning data, fault scenarios, Slack blocks."""

import asyncio
from datetime import datetime, timedelta, timezone

from ainoc.diagnose import CATEGORIES, Diagnosis, DiagnosisRun, ProposedChange, output_schema
from ainoc.evaluate import score, summary_markdown
from ainoc.faults import load_scenarios
from ainoc.incidents import IncidentManager
from ainoc.provision import extend_oid, role_templates, templates
from ainoc.slack_bot import diagnosis_blocks
from ainoc.syslog_store import filter_lines


def make_diagnosis(device="r2", category="interface_down", commands=None) -> Diagnosis:
    return Diagnosis(
        summary="r2 eth2 shut down", root_cause="admin shutdown", root_cause_device=device,
        category=category, confidence="high", evidence=["show interface eth2: administratively down"],
        impact="r2-r3 link down",
        proposed_change=ProposedChange(device=device if commands else "", commands=commands or [],
                                       rationale="restore link" if commands else "", rollback=[]),
        manual_steps=[],
    )


def test_score():
    assert score(make_diagnosis(), "r2", "interface_down") == {"device_ok": True, "category_ok": True, "correct": True}
    assert score(make_diagnosis(device="r3"), "r2", "interface_down")["correct"] is False
    assert score(None, "r2", "interface_down") == {"device_ok": False, "category_ok": False, "correct": False}


def test_summary_markdown():
    run = DiagnosisRun(make_diagnosis(), None, "claude-opus-5-5", 42.0, [{"tool": "list_devices", "input": {}}])
    results = [{"scenario": "link-shutdown", "trial": 1, "detected": True, "detection_s": 31.0,
                "expect": {"device": "r2", "category": "interface_down"}, "run": run.to_dict(),
                **score(run.diagnosis, "r2", "interface_down")}]
    md = summary_markdown(results, "claude-opus-5-5", "now")
    assert "1/1 (100%)" in md and "| link-shutdown | 1 | 31.0 |" in md


def test_output_schema_enums(inventory):
    schema = output_schema(sorted(inventory.devices))
    assert schema["properties"]["category"]["enum"] == list(CATEGORIES)
    assert "unknown" in schema["properties"]["root_cause_device"]["enum"]
    assert set(schema["required"]) == set(schema["properties"])


def test_syslog_filter():
    now = datetime.now(timezone.utc)
    old = (now - timedelta(hours=2)).isoformat()
    new = (now - timedelta(minutes=1)).isoformat()
    lines = [f"{old} 172.20.30.11 ospfd[1]: AdjChg: old", f"{new} 172.20.30.11 ospfd[1]: AdjChg: Full -> Deleted",
             f"{new} 172.20.30.11 zebra[2]: hello", "garbage line"]
    out = filter_lines(lines, now - timedelta(minutes=30), pattern="adjchg")
    assert out == [lines[1]]


def test_extend_oid():
    assert extend_oid("ospf_full") == "1.3.6.1.4.1.8072.1.3.2.3.1.1.9.111.115.112.102.95.102.117.108.108"


def test_trigger_expressions_reference_template_items(inventory):
    for name, spec in templates(inventory).items():
        keys = {i["key_"] for i in spec.get("items", [])}
        for trig in spec.get("triggers", []):
            assert f"/{name}/" in trig["expression"], trig
            assert any(f"/{name}/{k}" in trig["expression"] for k in keys), trig
        if disc := spec.get("discovery"):
            proto_keys = {i["key_"] for i in disc["items"]}
            for trig in disc["triggers"]:
                assert any(f"/{name}/{k}" in trig["expression"] for k in proto_keys), trig


def test_every_device_gets_templates(inventory):
    names = set(templates(inventory))
    for dev in inventory.devices.values():
        assigned = role_templates(dev.role, dev.services)
        assert assigned and set(assigned) <= names, dev.name


def test_scenarios_are_consistent(repo_root, inventory):
    scenarios = load_scenarios(repo_root / "faults" / "scenarios.yaml")
    assert len(scenarios) >= 6
    for s in scenarios.values():
        assert s.expect_device in inventory.devices, s.name
        assert s.expect_category in CATEGORIES, s.name
        for node, *argv in s.inject + s.clear:
            assert node in inventory.devices and argv, s.name


def test_slack_blocks_with_change():
    class Inc:
        id, alerts, change_status = 7, [{"host": "r3", "trigger_name": "Interface eth2 is down", "severity": "High"}], "pending"
        run = DiagnosisRun(make_diagnosis(commands=["interface eth2", "no shutdown"]), None, "m", 30.0)
    blocks = diagnosis_blocks(Inc())
    actions = [b for b in blocks if b["type"] == "actions"]
    assert actions and actions[0]["elements"][0]["action_id"] == "ainoc_approve"
    assert all(len(b.get("text", {}).get("text", "")) <= 3000 for b in blocks)


class FakeNotifier:
    def __init__(self):
        self.events = []

    async def incident_opened(self, inc): self.events.append(("opened", inc.id, len(inc.alerts)))
    async def diagnosis_ready(self, inc): self.events.append(("diagnosed", inc.id))
    async def related_alert(self, inc, alert): self.events.append(("related", inc.id, alert["event_id"]))
    async def resolved(self, inc): self.events.append(("resolved", inc.id))
    async def change_result(self, inc, user, ok, detail): self.events.append(("change", inc.id, ok, detail))


def test_incident_grouping_and_approval():
    applied = []

    async def fake_diagnose(alerts):
        return DiagnosisRun(make_diagnosis(commands=["interface eth2", "no shutdown"]), None, "m", 1.0)

    def fake_apply(device, commands, user):
        applied.append((device, commands, user))
        return "ok"

    async def scenario():
        notifier = FakeNotifier()
        mgr = IncidentManager(0.05, fake_diagnose, fake_apply, notifier)
        a = await mgr.on_problem({"event_id": "1", "host": "r2"})
        b = await mgr.on_problem({"event_id": "2", "host": "r3"})
        dup = await mgr.on_problem({"event_id": "1", "host": "r2"})
        assert a is b is dup and len(a.alerts) == 2
        await asyncio.sleep(0.2)
        assert ("opened", 1, 2) in notifier.events and ("diagnosed", 1) in notifier.events
        late = await mgr.on_problem({"event_id": "3", "host": "r1"})     # after diagnosis: related
        assert late is a and ("related", 1, "3") in notifier.events
        await mgr.approve(1, "slack:U1")
        assert applied == [("r2", ["interface eth2", "no shutdown"], "slack:U1")]
        assert a.change_status == "applied"
        await mgr.approve(1, "slack:U1")                                 # second click: no-op
        assert len(applied) == 1
        for eid in ("1", "2", "3"):
            await mgr.on_recovery(eid)
        assert a.state == "resolved" and ("resolved", 1) in notifier.events

    asyncio.run(scenario())
