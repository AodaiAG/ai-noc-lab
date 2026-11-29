# Fault scenarios (phase 4)

Each scenario in [scenarios.yaml](scenarios.yaml) breaks the network in one
realistic way and records the ground truth: which device the fault is on and what
kind of fault it is. The evaluation injects it, waits for Zabbix to alert, lets the
agent diagnose, and scores the answer.

| Scenario | What breaks | Ground truth | What makes it hard |
|---|---|---|---|
| link-shutdown | `shutdown` on r2 eth2 | r2 / interface_down | Alerts come from both r2 and r3; the agent must find which side was shut |
| ospf-hello-mismatch | Hello interval 5s on r1 eth2 | r1 / ospf_misconfig | Links stay up; only OSPF drops. Needs a timer comparison or a diff against intended config |
| dns-service-down | dnsmasq stopped on dns1 | dns1 / service_down | The user-side alert points at DNS in general |
| firewall-blocks-dns | nft rule on fw1 drops DNS | fw1 / firewall_block | dns1 is healthy; the symptom is identical to the previous scenario from the user's side |
| wan-latency | 300 ms netem delay on r3 eth3 | r3 / latency | Nothing is down; only response time rises |
| cpu-hog | Two busy processes on r2 | r2 / high_cpu | Must attribute CPU to one container |

```bash
make faults                  # list
make fault-link-shutdown     # inject one by hand (then watch Zabbix and Slack)
make clear-link-shutdown     # clear it
make eval                    # all scenarios: inject, detect, diagnose, score, clear
.venv/bin/ainoc eval -s firewall-blocks-dns -n 3   # one scenario, three trials
```

`make eval` writes `results/eval-<timestamp>.md` (summary table) and `.json` (every
alert, tool call and diagnosis). A diagnosis counts as correct only when both the
device and the category match.
