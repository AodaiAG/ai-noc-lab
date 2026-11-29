# AI-NOC Lab: AI-assisted network monitoring

A reproducible network lab where a monitoring stack detects faults and an AI agent
investigates them the way a NOC engineer would: it runs read-only diagnostics on the
affected devices, pulls related alerts and logs, and posts a root-cause summary to
Slack. A human approves any change.

> **Status:** all four phases are implemented and the agent's logic is unit-tested
> (71 tests). The full stack has **not yet been run end to end**; evaluation results
> will be published in [results/](results/) after the first run.

## How it fits together

```mermaid
flowchart LR
    subgraph LAB["Containerlab network"]
        R["r1 · r2 · r3<br/>FRR, OSPF"] --- FW["fw1<br/>nftables"] --- SW["sw1<br/>VLAN switch"] --- SRV["dns1 · web1"]
    end
    LAB -- "SNMP, agent, syslog" --> Z["Zabbix"]
    Z -- "alert webhook" --> A["AI agent<br/>Python, Claude, MCP"]
    A -- "read-only SSH<br/>(restricted shell)" --> LAB
    A -- "root cause + proposed fix" --> S["Slack"]
    S -- "approve / reject" --> H(("On-call<br/>engineer"))
    H -. "approved change<br/>(separate account)" .-> LAB
```

## Phases

| Phase | What it does | Where | Status |
|---|---|---|---|
| 1. Lab | 8 containers: 3 FRR routers in OSPF area 0, nftables firewall routing two server VLANs, VLAN switch, DNS and web servers, a client. SSH, SNMP, syslog on every node. | [lab/](lab/) | Built, not yet run |
| 2. Monitoring | Zabbix 7.4: SNMP for network gear, agents for servers, user-side DNS/HTTP/latency probes, central syslog. Configured as code from the inventory. | [monitoring/](monitoring/) | Built, not yet run |
| 3. AI agent | Zabbix webhook → incident grouping → Claude investigates through 7 read-only MCP tools (Netmiko over SSH) → Slack summary with Approve/Reject. | [agent/](agent/) | Built, unit-tested |
| 4. Proof | 6 scripted faults (link shutdown, OSPF timer mismatch, DNS down, firewall blocking DNS, latency, CPU), scored on root-cause device and category. | [faults/](faults/) | Built; results pending |

## Quick start

Needs Docker and [Containerlab](https://containerlab.dev) on Linux, or WSL2 on Windows
([setup guide](docs/setup-windows.md)).

```bash
git clone https://github.com/AodaiAG/ai-noc-lab.git && cd ai-noc-lab
make up              # 1. build the node image, deploy the lab
make smoke           #    health checks (OSPF, DNS, HTTP, firewall, SNMP, read-only shell)
make monitoring-up   # 2. Zabbix + syslog collector -> http://localhost:8080
make provision       #    hosts, templates, triggers, webhook
cp agent/.env.example agent/.env   # 3. add ANTHROPIC_API_KEY (Slack optional)
make agent-up        #    the agent service
make eval            # 4. inject every fault, diagnose, score -> results/
```

`make help` lists everything; `make fault-link-shutdown` breaks one thing by hand.

## Design principles

- **Networking first.** The lab and monitoring stand on their own; the AI layer is
  built on top of them, not instead of them.
- **Read-only by construction.** The agent's device account has a restricted login
  shell that only runs allow-listed read commands; the agent checks the same
  allow-list before sending anything. Changes are proposals that a human approves in
  Slack, applied by plain code with a separate account. Every command is audited.
  ([ADR 0002](docs/adr/0002-agent-safety.md))
- **Everything as code.** Topology, device configs, the Zabbix configuration and the
  fault scenarios all live in this repo, driven by one inventory file.
- **Measured, not claimed.** Phase 4 scores the agent against faults injected on
  purpose, including pairs with identical symptoms (DNS server down vs. firewall
  blocking DNS).

Why Containerlab with FRRouting instead of GNS3 with Cisco IOSv:
[ADR 0001](docs/adr/0001-lab-platform.md).

## Repository layout

```
inventory/lab.yaml      source of truth: devices, links, services
lab/                    phase 1: topology, node image, device configs, smoke test
monitoring/             phase 2: Zabbix + syslog (docker compose)
agent/                  phase 3: Python package `ainoc` (MCP server, diagnosis, Slack, provisioning)
faults/                 phase 4: fault scenarios
results/                evaluation reports
docs/                   ADRs, Windows setup, Slack app manifest
```
