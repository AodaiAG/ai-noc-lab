#!/bin/sh
# sw1: layer-2 access switch built from a VLAN-aware Linux bridge.
#   eth1  trunk to fw1 eth2   tagged VLAN 10, 20
#   eth2  access VLAN 10      dns1
#   eth3  access VLAN 20      web1
set -eu

ip link add br0 type bridge vlan_filtering 1
ip link set br0 up

for port in eth1 eth2 eth3; do
    ip link set "$port" master br0
    ip link set "$port" up
    bridge vlan del dev "$port" vid 1    # no default VLAN on any port
done

bridge vlan add dev eth1 vid 10
bridge vlan add dev eth1 vid 20
bridge vlan add dev eth2 vid 10 pvid untagged
bridge vlan add dev eth3 vid 20 pvid untagged
