#!/bin/sh
# fw1: firewall and inter-VLAN gateway for the server VLANs.
# Creates the 802.1Q sub-interfaces on the trunk to sw1 (FRR assigns their IPs
# from frr.conf) and loads the nftables policy.
set -eu

ip link set eth2 up
for vid in 10 20; do
    ip link add link eth2 name "eth2.$vid" type vlan id "$vid"
    ip link set "eth2.$vid" up
done

nft -f /config/nftables.nft
