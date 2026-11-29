#!/bin/sh
# client1: an end user on the client LAN behind r1. Used to test services the
# way users reach them, across the routed core and the firewall.
set -eu

ip addr replace 10.10.0.10/24 dev eth1
ip link set eth1 up
ip route replace 10.0.0.0/8 via 10.10.0.1 dev eth1
