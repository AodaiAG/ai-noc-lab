# Monitoring (phase 2)

Zabbix 7.4 and a central syslog collector, joined to the lab's management
network. Everything in Zabbix is created from [inventory/lab.yaml](../inventory/lab.yaml)
by `ainoc provision`: nothing is clicked together by hand.

```bash
make up              # the lab first: it creates the management network
make monitoring-up   # Zabbix server, web UI, PostgreSQL, syslog collector
make provision       # templates, hosts, triggers, webhook to the AI agent
```

UI: <http://localhost:8080> (Admin / zabbix). The first start takes a minute or
two while Zabbix creates its database. Interface items are discovered every 5
minutes, so give it about 5 minutes after `make provision` before `make eval`.

| Address | Container |
|---|---|
| 172.20.30.100 | zabbix-server (polls SNMP, agents, ICMP) |
| 172.20.30.101 | zabbix-web (UI + API, published on port 8080) |
| 172.20.30.102 | syslog collector (rsyslog UDP/514 + Zabbix agent) |
| 172.20.30.110 | AI agent service (optional, `make agent-up`) |

## What is monitored

Network devices are polled over **SNMP**, like real routers and switches. Servers
and the user probe run a **Zabbix agent**.

| Template | Applied to | Items | Triggers |
|---|---|---|---|
| AINOC Network Device | r1-r3, fw1, sw1 | ICMP; per-container CPU; interface status and traffic (discovered over IF-MIB) | Device unreachable; CPU over 80% for 1 min; interface down |
| AINOC OSPF | r1-r3, fw1 | Neighbours in Full state (SNMP extend) | Below the expected count from the inventory |
| AINOC Linux Server | dns1, web1, client1 | Agent ping | Agent unreachable |
| AINOC DNS Server / Web Server | dns1 / web1 | Process count | Service process not running |
| AINOC User Probe | client1 | DNS lookup, HTTP check, HTTP response time, all through the routed core and firewall | DNS failing; web unreachable; latency over 150 ms |
| AINOC Syslog | syslog-collector | Combined syslog, filtered for OSPF adjacency changes and service exits | Network event in syslog |

Two details that matter for the fault scenarios:

- **CPU is measured per container** (cgroup counter via an SNMP extend). The usual
  HOST-RESOURCES-MIB CPU load is the shared kernel's, so it would be the same on
  every node and a CPU fault on r2 would light up all of them.
- **Service checks run from client1**, the user's side of the network, so a firewall
  rule that blocks DNS shows up even though dns1 itself is healthy.

## Alerts to the agent

`ainoc provision` creates a webhook media type, **AINOC Agent**, and an action that
sends every problem and recovery in the *AINOC Lab* host group to
`AINOC_WEBHOOK_URL` (default `http://172.20.30.110:8000/alert`, the agent container).

## Syslog

Every node forwards syslog to 172.20.30.102. Files land in `monitoring/data/syslog/`:
one per device (`<mgmt-ip>.log`) plus `network.log`. The agent reads them with its
`get_syslog` tool.
