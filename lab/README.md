# Lab reference

Topology file: [ainoc.clab.yml](ainoc.clab.yml). Every node runs the same image
([images/netnode](images/netnode/Dockerfile)): FRRouting plus SSH, SNMP and syslog,
so every node can be monitored and diagnosed the same way.

```mermaid
graph TD
    client1["client1<br/>10.10.0.10"] -- "10.10.0.0/24" --- r1
    r1 -- "10.0.12.0/30" --- r2
    r1 -- "10.0.13.0/30" --- r3
    r2 -- "10.0.23.0/30" --- r3
    r3 -- "10.0.34.0/30" --- fw1
    fw1 -- "trunk: VLAN 10, 20" --- sw1
    sw1 -- "access VLAN 10" --- dns1["dns1<br/>10.20.10.53"]
    sw1 -- "access VLAN 20" --- web1["web1<br/>10.20.20.80"]
```

## Nodes

| Node | Role | Mgmt IP | Loopback | Configured by |
|---|---|---|---|---|
| r1 | Core router, client LAN gateway | 172.20.30.11 | 10.255.0.1 | `configs/r1/frr.conf` |
| r2 | Core router | 172.20.30.12 | 10.255.0.2 | `configs/r2/frr.conf` |
| r3 | Core router, uplink to firewall | 172.20.30.13 | 10.255.0.3 | `configs/r3/frr.conf` |
| fw1 | Firewall (nftables), gateway for VLAN 10/20 | 172.20.30.14 | 10.255.0.4 | `frr.conf`, `setup.sh`, `nftables.nft` |
| sw1 | L2 switch (VLAN-aware Linux bridge) | 172.20.30.21 | – | `setup.sh` |
| dns1 | DNS for `lab.local` (dnsmasq) | 172.20.30.31 | – | `setup.sh`, `dnsmasq.conf` |
| web1 | Web server (busybox httpd) | 172.20.30.32 | – | `setup.sh` |
| client1 | End user, runs service probes | 172.20.30.41 | – | `setup.sh` |

The monitoring stack joins the same network: Zabbix server `.100`, Zabbix web `.101`,
syslog collector `.102`, AI agent `.110` (see [monitoring/](../monitoring/README.md)).
dns1, web1 and client1 also run a Zabbix agent; the network devices are polled over SNMP.

## Data plane

| Segment | Subnet | Addresses |
|---|---|---|
| r1 – r2 | 10.0.12.0/30 | r1 eth1 .1, r2 eth1 .2 |
| r1 – r3 | 10.0.13.0/30 | r1 eth2 .1, r3 eth1 .2 |
| r2 – r3 | 10.0.23.0/30 | r2 eth2 .1, r3 eth2 .2 |
| r3 – fw1 | 10.0.34.0/30 | r3 eth3 .1, fw1 eth1 .2 |
| Client LAN | 10.10.0.0/24 | r1 eth3 .1, client1 .10 |
| VLAN 10 servers-infra | 10.20.10.0/24 | fw1 eth2.10 .1, dns1 .53 |
| VLAN 20 servers-web | 10.20.20.0/24 | fw1 eth2.20 .1, web1 .80 |

OSPF: single area 0, point-to-point links, LAN/VLAN interfaces passive.
`eth0` on every node is the out-of-band management network and is not in OSPF.

**fw1 policy** ([nftables.nft](configs/fw1/nftables.nft)): towards the server VLANs only
DNS (53) to dns1, HTTP/HTTPS to web1, ping and traceroute are allowed; everything else
is dropped and counted.

## Access (lab-only credentials)

| What | How |
|---|---|
| Router CLI | `make cli-r1` (vtysh as root, full access) |
| Linux shell | `make sh-fw1` |
| SSH, read-only (AI agent) | `netops` / `netops-lab` → [ainoc-rsh](images/netnode/ainoc-rsh), a restricted shell that only runs allow-listed read commands (type `help`) |
| SSH, changes (after approval) | `netadmin` / `netadmin-lab` → vtysh |
| SNMP v2c | community `ainoc-ro`, answered only from 172.20.30.0/24 |

SSH has root login and all forwarding disabled. Try the restricted shell:
`docker exec -it clab-ainoc-r1 ssh netops@172.20.30.12`, then `show ip ospf neighbor`
(works) and `configure terminal` (refused).

## How node config works

Each node gets two read-only mounts: `configs/common` → `/config-common` and
`configs/<node>` → `/config`. At start the entrypoint copies FRR files into
`/etc/frr`, so nothing on a device can modify the repo. Interface work that needs
the links to exist first (VLAN sub-interfaces, the bridge, server IPs) runs from
`setup.sh` after Containerlab has wired the links.

To change a device: edit its file under `configs/` and run `make up` (redeploys the lab).

## Handy commands

```bash
make inspect                                   # nodes, state, mgmt IPs
docker exec clab-ainoc-r3 vtysh -c 'show ip ospf neighbor'
docker exec clab-ainoc-fw1 nft list table inet fw1
docker exec clab-ainoc-sw1 bridge vlan show
docker exec clab-ainoc-client1 dig @10.20.10.53 web1.lab.local
docker exec clab-ainoc-r1 tail -f /var/log/messages     # local syslog
```
