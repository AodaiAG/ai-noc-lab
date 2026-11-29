# AI-NOC Lab: AI-assisted network monitoring

A reproducible network lab where a monitoring stack detects faults and an AI agent
investigates them the way a NOC engineer would: it runs read-only diagnostics on the
affected devices, pulls related alerts and logs, and posts a root-cause summary to
Slack. A human approves any change.

> **Status: phase 1 (lab) in progress.** Phases 2–4 below are planned and not built yet.

## How it fits together

```mermaid
flowchart LR
    subgraph LAB["Containerlab network"]
        R["r1 · r2 · r3<br/>FRR, OSPF"] --- FW["fw1<br/>nftables"] --- SW["sw1<br/>VLAN switch"] --- SRV["dns1 · web1"]
    end
    LAB -- "SNMP, syslog" --> Z["Zabbix"]
    Z -- "alert webhook" --> A["AI agent<br/>Python, LLM, MCP"]
    A -- "read-only SSH<br/>show commands" --> LAB
    A -- "root-cause summary" --> S["Slack"]
    S -- "approve / reject" --> H(("On-call<br/>engineer"))
```

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| 1. Lab | Containerlab topology: 3 FRR routers in OSPF area 0, nftables firewall routing two server VLANs, VLAN-aware switch, DNS and web servers, a client. SSH, SNMP and syslog on every node. | In progress |
| 2. Monitoring | Zabbix polling SNMP and receiving syslog. Triggers for link down, OSPF adjacency loss, latency, CPU, and DNS/HTTP service checks. | Planned |
| 3. AI agent | Zabbix webhook → agent → read-only diagnostics over SSH (Netmiko), exposed as MCP tools → root-cause summary in Slack with approve/reject. | Planned |
| 4. Proof | Scripted fault injection (interface down, OSPF mismatch, DNS outage, latency), diagnosis-accuracy scoring, 2-minute demo video. | Planned |

## The lab

Eight nodes, all containers, deployed from a single topology file in about a minute.
Full addressing plan, credentials and commands: [lab/README.md](lab/README.md).

```mermaid
graph TD
    client1["client1<br/>10.10.0.10"] --- r1
    r1 --- r2
    r1 --- r3
    r2 --- r3
    r3 --- fw1["fw1<br/>firewall"]
    fw1 -- "802.1Q trunk" --- sw1
    sw1 -- "VLAN 10" --- dns1["dns1<br/>10.20.10.53"]
    sw1 -- "VLAN 20" --- web1["web1<br/>10.20.20.80"]
```

## Quick start

Needs Docker and [Containerlab](https://containerlab.dev) on Linux, or WSL2 on Windows
([setup guide](docs/setup-windows.md)).

```bash
git clone https://github.com/AodaiAG/ai-noc-lab.git
cd ai-noc-lab
make up        # build the node image and deploy the lab
make smoke     # health checks: OSPF, DNS, HTTP, firewall policy, SNMP, SSH
make cli-r1    # router CLI on r1
make down      # tear it all down
```

## Design principles

- **Networking first.** The lab and monitoring have to stand on their own; the AI
  layer is built on top of them, not instead of them.
- **Read-only by design.** The agent's SSH account lands in the router CLI, not a
  Linux shell. The agent will only be allowed to run show and diagnostic commands
  and can only *propose* changes, which a human approves in Slack.
- **Everything as code.** Topology, device configs and fault scenarios live in this
  repo; `make up` rebuilds the same network every time.
- **Measured, not claimed.** Phase 4 scores the agent's diagnoses against faults
  injected on purpose.

Why Containerlab with FRRouting rather than GNS3 with Cisco IOSv:
[ADR 0001](docs/adr/0001-lab-platform.md).

## Repository layout

```
lab/
  ainoc.clab.yml        topology: nodes, links, management IPs
  images/netnode/       node image: FRR + SSH + SNMP + syslog + nftables
  configs/<node>/       per-node FRR config and setup script
  scripts/smoke-test.sh lab health checks
docs/
  adr/                  architecture decision records
  setup-windows.md      Windows 10/11 + WSL2 setup
```
