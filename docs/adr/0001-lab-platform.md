# ADR 0001: Lab platform is Containerlab with container-based network OSes

- **Status:** Accepted
- **Date:** 2026-11-29

## Context

- The development machine is a Windows 10 Pro laptop (4-core i7-8565U, 20 GB RAM)
  running WSL2 and Docker.
- The lab must run alongside Zabbix and the agent, be torn down and rebuilt often
  (every fault-injection run), and be reproducible by anyone who clones the repo.
- **Windows 10 does not pass nested virtualization through to WSL2.** There is no
  `/dev/kvm` inside WSL on this machine (checked), and Containerlab's WSL distro
  lists VM-based network OSes as Windows 11 only.

## Options considered

| Option | For | Against |
|---|---|---|
| GNS3 + Cisco IOSv + pfSense | Real Cisco IOS and pfSense; familiar GUI | Needs a GNS3 VM with hardware virtualization. With Hyper-V on (required by WSL2/Docker), VMware and VirtualBox cannot pass VT-x to that VM, so IOSv and pfSense run slowly or not at all. The topology is a GUI project, hard to diff or rebuild from code. Cisco images need a licence. |
| Containerlab + VM images (vrnetlab: IOSv, CSR1000v) | Real vendor images, topology as code | Needs KVM, which is not available here |
| Ubuntu VM in Hyper-V with nested virtualization, then Containerlab + VMs | Gets KVM on Windows 10 Pro | A second VM's RAM and CPU on a 4-core laptop, plus another layer to maintain |
| Cisco CML / EVE-NG | Industry-standard lab platforms | Licensed and/or VM-based: same KVM problem |
| **Containerlab + container-based NOS (FRRouting, Linux)** | Runs on WSL2 without KVM. ~100 MB RAM per node. Topology and configs are text in git. Deploys in about a minute. Faults are easy to script (`containerlab tools netem`, `docker exec`). | FRR is not Cisco IOS, though vtysh is IOS-like. No per-user privilege levels on the device. No pfSense. |

## Decision

Containerlab on WSL2 (Containerlab's own WSL distro), with one custom node image built
on the official FRRouting image (Alpine). The image adds SSH, SNMP, syslog, nftables,
dnsmasq and an HTTP server, so every node is managed and monitored the same way.

## Consequences

- **Firewall:** pfSense (a FreeBSD VM) is replaced by a Linux node running nftables,
  which also routes between the server VLANs. Firewall scenarios such as "a rule
  change breaks DNS" still apply.
- **Read-only access:** FRR has no per-user privilege levels, so read-only is enforced
  in two places: the agent's SSH account has vtysh as its login shell (no Linux
  shell), and the agent will only send allow-listed show and diagnostic commands
  (phase 3).
- **CPU metrics:** containers share the WSL kernel, so HOST-RESOURCES-MIB CPU load is
  the same on every node. CPU alerts will be treated as host-level; phase 2 decides
  whether to add per-container metrics.
- **Upgrade paths that keep the same topology file:**
  - Arista cEOS (container, free registration): real switching CLI and role-based
    read-only users.
  - Cisco IOL through Containerlab's `cisco_iol` kind (container, no KVM), if Cisco
    images are available under a licence such as a CML subscription.
  - Windows 11 or a Linux host with KVM: vrnetlab VMs (IOSv, CSR1000v).
