"""Evaluation harness: inject each fault, let Zabbix detect it, let the agent
diagnose it, score the diagnosis against the known cause, clear, repeat.

    ainoc eval                         every scenario once
    ainoc eval -s link-shutdown -n 3   one scenario, three trials

Writes results/eval-<timestamp>.json (full detail, including every diagnosis)
and results/eval-<timestamp>.md (summary table for the README).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone

from .config import Settings
from .diagnose import Diagnosis, diagnose
from .faults import Scenario, clear, inject, load_scenarios
from .inventory import Inventory
from .zabbix_api import ZabbixAPI

log = logging.getLogger("ainoc.eval")

DETECT_TIMEOUT = 240      # seconds for Zabbix to raise the first alert
RECOVER_TIMEOUT = 420     # seconds for every alert to clear after the fault is removed
POLL = 10                 # (the syslog trigger alone needs 2 minutes of quiet to clear)


def score(diagnosis: Diagnosis | None, expect_device: str, expect_category: str) -> dict:
    """Correct = right device AND right category. Both parts are reported separately."""
    device_ok = diagnosis is not None and diagnosis.root_cause_device == expect_device
    category_ok = diagnosis is not None and diagnosis.category == expect_category
    return {"device_ok": device_ok, "category_ok": category_ok, "correct": device_ok and category_ok}


async def new_problems(zbx: ZabbixAPI, baseline: set[str]) -> list[dict]:
    return [a for a in await zbx.active_problems() if a["event_id"] not in baseline]


async def wait_for_alerts(zbx: ZabbixAPI, settle: float, baseline: set[str]) -> tuple[list[dict], float | None]:
    """Wait for problems that were not open before the fault was injected."""
    start = time.monotonic()
    while time.monotonic() - start < DETECT_TIMEOUT:
        if await new_problems(zbx, baseline):
            detected = time.monotonic() - start
            await asyncio.sleep(settle)            # let related alerts arrive, as the live service does
            return await new_problems(zbx, baseline), detected
        await asyncio.sleep(POLL)
    return [], None


async def wait_for_clear(zbx: ZabbixAPI, timeout: float = RECOVER_TIMEOUT) -> bool:
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        if not await zbx.active_problems():
            return True
        await asyncio.sleep(POLL)
    return False


async def run_trial(zbx: ZabbixAPI, scenario: Scenario, trial: int, settings: Settings, inv: Inventory) -> dict:
    baseline = {a["event_id"] for a in await zbx.active_problems()}
    if baseline:
        log.warning("[%s #%d] %d problem(s) already open; they are excluded from this trial",
                    scenario.name, trial, len(baseline))
    log.info("[%s #%d] injecting: %s", scenario.name, trial, scenario.description)
    inject(inv, scenario)
    try:
        alerts, detected = await wait_for_alerts(zbx, settings.correlation_window, baseline)
        result = {"scenario": scenario.name, "trial": trial, "detected": detected is not None,
                  "detection_s": round(detected, 1) if detected is not None else None,
                  "alerts": alerts, "expect": {"device": scenario.expect_device, "category": scenario.expect_category}}
        if not alerts:
            log.warning("[%s #%d] no alert within %ss: monitoring missed it", scenario.name, trial, DETECT_TIMEOUT)
            return {**result, **score(None, scenario.expect_device, scenario.expect_category), "run": None}
        log.info("[%s #%d] %d alert(s); diagnosing", scenario.name, trial, len(alerts))
        run = await diagnose(alerts, settings, inv)
        s = score(run.diagnosis, scenario.expect_device, scenario.expect_category)
        d = run.diagnosis
        log.info("[%s #%d] %s: device=%s category=%s (%s)", scenario.name, trial,
                 "CORRECT" if s["correct"] else "WRONG",
                 d.root_cause_device if d else "-", d.category if d else "-", run.error or "ok")
        return {**result, **s, "run": run.to_dict()}
    finally:
        log.info("[%s #%d] clearing", scenario.name, trial)
        clear(inv, scenario)
        if not await wait_for_clear(zbx):
            log.warning("[%s #%d] alerts still open after %ss; next trial may be affected",
                        scenario.name, trial, RECOVER_TIMEOUT)


def summary_markdown(results: list[dict], model: str, started: str) -> str:
    total = len(results)
    correct = sum(r["correct"] for r in results)
    detected = sum(r["detected"] for r in results)
    lines = [
        f"# Agent evaluation, {started}",
        "",
        f"Model: `{model}`. Correct = right root-cause device **and** right category.",
        "",
        f"**Diagnosis accuracy: {correct}/{total}"
        + (f" ({100 * correct / total:.0f}%)" if total else "") + f"**. Detected by monitoring: {detected}/{total}.",
        "",
        "| Scenario | Trial | Detected (s) | Expected | Diagnosed | Device | Category | Diagnosis time (s) | Tool calls |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        run = r.get("run") or {}
        d = run.get("diagnosis") or {}
        diagnosed = f"{d['root_cause_device']} / {d['category']}" if d else (run.get("error") or "no alert")
        lines.append(
            f"| {r['scenario']} | {r['trial']} | {r['detection_s'] if r['detected'] else 'missed'} "
            f"| {r['expect']['device']} / {r['expect']['category']} | {diagnosed} "
            f"| {'yes' if r['device_ok'] else 'no'} | {'yes' if r['category_ok'] else 'no'} "
            f"| {run.get('duration_s', '-')} | {len(run.get('tool_calls', [])) if run else '-'} |"
        )
    return "\n".join(lines) + "\n"


async def evaluate(settings: Settings, names: list[str] | None, trials: int, force: bool = False) -> list[dict]:
    inv = Inventory.load(settings.inventory_path)
    scenarios = load_scenarios(settings.scenarios_path)
    selected = [scenarios[n] for n in names] if names else list(scenarios.values())
    started = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    results: list[dict] = []

    async with ZabbixAPI(settings.zabbix_url, settings.zabbix_user, settings.zabbix_password) as zbx:
        if (open_now := await zbx.active_problems()) and not force:
            raise SystemExit(f"{len(open_now)} problem(s) already open in Zabbix; fix them first or use --force.")
        for scenario in selected:
            for trial in range(1, trials + 1):
                results.append(await run_trial(zbx, scenario, trial, settings, inv))

    settings.results_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    (settings.results_dir / f"eval-{stamp}.json").write_text(
        json.dumps({"started": started, "model": settings.model, "results": results}, indent=1, default=str),
        encoding="utf-8")
    md = summary_markdown(results, settings.model, started)
    (settings.results_dir / f"eval-{stamp}.md").write_text(md, encoding="utf-8")
    print(md)
    return results
