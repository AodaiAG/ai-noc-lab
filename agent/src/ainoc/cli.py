"""Command line: ainoc <command>.

    serve        webhook receiver + Slack approvals (the live service)
    mcp          run the read-only MCP server on stdio
    diagnose     diagnose whatever is open in Zabbix right now, print JSON
    provision    configure Zabbix from inventory/lab.yaml
    fault        list / inject / clear fault scenarios
    eval         inject faults, diagnose, score (writes results/)
    check        test a command against the read-only allow-list
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys


def _settings():
    from .config import load_settings
    return load_settings()


def cmd_serve(args) -> None:
    import uvicorn

    from .webhook import create_app
    uvicorn.run(create_app(_settings()), host=args.host, port=args.port, log_level="info")


def cmd_mcp(_args) -> None:
    from .mcp_server import main
    main()


def cmd_diagnose(_args) -> None:
    from .diagnose import diagnose
    from .inventory import Inventory
    from .zabbix_api import ZabbixAPI

    settings = _settings()

    async def go():
        async with ZabbixAPI(settings.zabbix_url, settings.zabbix_user, settings.zabbix_password) as zbx:
            alerts = await zbx.active_problems()
        if not alerts:
            print("No active problems in Zabbix.")
            return
        run = await diagnose(alerts, settings, Inventory.load(settings.inventory_path))
        print(json.dumps(run.to_dict(), indent=1))

    asyncio.run(go())


def cmd_provision(args) -> None:
    from .provision import provision
    asyncio.run(provision(_settings(), reset=args.reset))


def cmd_fault(args) -> None:
    from .faults import clear, inject, load_scenarios
    from .inventory import Inventory

    settings = _settings()
    scenarios = load_scenarios(settings.scenarios_path)
    if args.action == "list" or not args.name:
        for s in scenarios.values():
            print(f"{s.name:22} {s.description}  [expect {s.expect_device} / {s.expect_category}]")
        return
    if args.name not in scenarios:
        sys.exit(f"Unknown scenario '{args.name}'. Run: ainoc fault list")
    inv = Inventory.load(settings.inventory_path)
    (inject if args.action == "inject" else clear)(inv, scenarios[args.name])
    print(f"{args.action}: {args.name} done")


def cmd_eval(args) -> None:
    from .evaluate import evaluate
    asyncio.run(evaluate(_settings(), args.scenario or None, args.trials, force=args.force))


def cmd_check(args) -> None:
    from .commands import CommandNotAllowed, validate_readonly
    try:
        print(f"allowed: {validate_readonly(args.command)}")
    except CommandNotAllowed as e:
        sys.exit(f"denied: {e}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ainoc", description="ai-noc-lab AI agent")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", help="webhook receiver + Slack approvals")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_serve)

    sub.add_parser("mcp", help="read-only MCP server on stdio").set_defaults(func=cmd_mcp)
    sub.add_parser("diagnose", help="diagnose the problems open in Zabbix now").set_defaults(func=cmd_diagnose)

    p = sub.add_parser("provision", help="configure Zabbix from the inventory")
    p.add_argument("--reset", action="store_true", help="delete all AINOC objects first")
    p.set_defaults(func=cmd_provision)

    p = sub.add_parser("fault", help="list / inject / clear fault scenarios")
    p.add_argument("action", choices=["list", "inject", "clear"])
    p.add_argument("name", nargs="?")
    p.set_defaults(func=cmd_fault)

    p = sub.add_parser("eval", help="inject faults, diagnose, score")
    p.add_argument("-s", "--scenario", action="append", help="scenario name (repeatable); default: all")
    p.add_argument("-n", "--trials", type=int, default=1)
    p.add_argument("--force", action="store_true", help="run even if problems are already open")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("check", help="test a command against the read-only allow-list")
    p.add_argument("command")
    p.set_defaults(func=cmd_check)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    args.func(args)


if __name__ == "__main__":
    main()
