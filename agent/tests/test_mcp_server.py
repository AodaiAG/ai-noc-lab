"""Start the real MCP server over stdio (as the agent does) and call the tools
that need no running lab. Also checks conversion to Claude tool definitions."""

import asyncio
import json
import os
import sys

from anthropic.lib.tools.mcp import async_mcp_tool
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

EXPECTED_TOOLS = {
    "list_devices", "get_active_alerts", "list_metrics", "get_metric_history",
    "run_show_command", "get_syslog", "get_intended_config",
}


def _text(result) -> str:
    return "".join(getattr(c, "text", "") for c in result.content)


def test_mcp_server_round_trip(repo_root, tmp_path):
    env = {**os.environ, "AINOC_REPO_ROOT": str(repo_root), "AINOC_AUDIT_LOG": str(tmp_path / "audit.jsonl")}
    params = StdioServerParameters(command=sys.executable, args=["-m", "ainoc.mcp_server"], env=env)

    async def go():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                assert {t.name for t in tools} == EXPECTED_TOOLS
                for t in tools:
                    assert t.annotations and t.annotations.read_only_hint is True, t.name
                    assert t.description, t.name
                    async_mcp_tool(t, session)        # converts to a Claude tool without error

                devices = json.loads(_text(await session.call_tool("list_devices", {})))
                assert "r1" in devices["devices"] and devices["links"]

                intended = _text(await session.call_tool("get_intended_config", {"device": "fw1"}))
                assert "nftables.nft" in intended and "router-id 10.255.0.4" in intended

                denied = await session.call_tool("run_show_command", {"device": "r1", "command": "configure terminal"})
                assert denied.is_error and "not on the read-only allow-list" in _text(denied)

                unknown = await session.call_tool("get_intended_config", {"device": "nope"})
                assert unknown.is_error and "Unknown device" in _text(unknown)

    asyncio.run(go())
    audit = (tmp_path / "audit.jsonl").read_text()
    assert "readonly_command_denied" in audit
