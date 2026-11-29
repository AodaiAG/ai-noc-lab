#!/bin/sh
# dns1: DNS server for the lab.local zone, on VLAN 10.
set -eu

ip addr replace 10.20.10.53/24 dev eth1
ip link set eth1 up
ip route replace 10.0.0.0/8 via 10.20.10.1 dev eth1

dnsmasq --conf-file=/config/dnsmasq.conf
