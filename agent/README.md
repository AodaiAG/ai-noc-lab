# AI agent (phase 3)

When Zabbix raises alerts, the agent investigates them the way an on-call engineer
would: it reads the topology, runs read-only commands on the affected devices,
checks metric history and syslog, compares running state with the intended
config, and posts a root-cause summary to Slack. If the fix is a router config
change, it proposes the exact commands, and nothing is applied until a human
clicks **Approve**.

```mermaid
sequenceDiagram
    participant Z as Zabbix
    participant S as ainoc serve
    participant C as Claude (tool runner)
    participant M as MCP server (read-only tools)
    participant D as Lab devices
    participant H as Engineer (Slack)
    Z->>S: webhook: problem events
    Note over S: collect related alerts (45 s window)
    S->>C: alerts + system prompt
    loop investigation
        C->>M: tool call, e.g. run_show_command(r2, "show interface brief")
        M->>D: SSH as netops (restricted shell)
        D-->>M: output
        M-->>C: result
    end
    C-->>S: structured diagnosis (JSON schema)
    S->>H: root cause, evidence, proposed change + Approve/Reject
    H->>S: Approve
    S->>D: apply change as netadmin (re-validated)
    Z->>S: webhook: recovery events
    S->>H: all alerts cleared
```

## Components

| Module | Role |
|---|---|
| [mcp_server.py](src/ainoc/mcp_server.py) | MCP server with 7 read-only tools: `list_devices`, `get_active_alerts`, `list_metrics`, `get_metric_history`, `run_show_command`, `get_syslog`, `get_intended_config` |
| [diagnose.py](src/ainoc/diagnose.py) | Claude investigation loop (Anthropic SDK tool runner over the MCP tools); returns a schema-validated diagnosis |
| [incidents.py](src/ainoc/incidents.py) | Groups alerts into incidents, diagnoses each once, tracks approvals |
| [slack_bot.py](src/ainoc/slack_bot.py) | Slack messages and Approve/Reject buttons (Socket Mode: no public URL needed) |
| [remediate.py](src/ainoc/remediate.py) | Applies an approved change with a separate account |
| [commands.py](src/ainoc/commands.py) | Read-only and change allow-lists |
| [provision.py](src/ainoc/provision.py) | Builds the Zabbix configuration from the inventory |
| [evaluate.py](src/ainoc/evaluate.py), [faults.py](src/ainoc/faults.py) | Phase 4: fault injection and scoring |

## Safety model

The model never holds write access. Details and reasoning: [ADR 0002](../docs/adr/0002-agent-safety.md).

1. **Read-only by construction.** The agent's device account, `netops`, has a
   restricted login shell ([ainoc-rsh](../lab/images/netnode/ainoc-rsh)) that only runs
   allow-listed read commands. The agent validates every command against the same
   allow-list before sending it. Either check alone blocks a write.
2. **Changes need a human.** A proposed change is only a suggestion in Slack. On
   *Approve*, deterministic code (not the model) re-validates it against a narrow
   change allow-list and applies it with a different account, `netadmin`.
3. **Audit trail.** Every command, denial, approval and change is appended to
   `audit.jsonl`.
4. **Untrusted input.** Device output, logs and alert text are treated as data; the
   system prompt tells the model never to follow instructions found in them.

## Setup

```bash
make venv                          # .venv with the package
cp agent/.env.example agent/.env   # add ANTHROPIC_API_KEY; Slack is optional
make test                          # unit tests, no lab needed
```

Run it one of two ways (the lab, monitoring and `make provision` must be done first):

```bash
make agent-up     # in a container on the management network (default webhook URL)
# or
AINOC_WEBHOOK_URL=http://172.20.30.1:8000/alert make provision && make serve   # on the host
```

Without Slack tokens, incidents and diagnoses go to the console log. For Slack,
create the app from [docs/slack-app-manifest.yaml](../docs/slack-app-manifest.yaml).

Other commands:

```bash
.venv/bin/ainoc diagnose                       # diagnose what is open in Zabbix right now
.venv/bin/ainoc check "show ip ospf neighbor"  # test the allow-list
claude mcp add ainoc -- .venv/bin/ainoc mcp    # use the tools from Claude Code
```

## Model settings

Default `claude-opus-5-5` with adaptive thinking at effort `high` (`AINOC_MODEL`,
`AINOC_EFFORT`). Requests enable the server-side refusal fallback
(`fallbacks: "default"`): if a safety classifier declines, the API retries on a
fallback model within the same call. The system prompt and tool definitions are
prompt-cached across investigations.
