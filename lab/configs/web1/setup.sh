#!/bin/sh
# web1: internal web server, on VLAN 20.
set -eu

ip addr replace 10.20.20.80/24 dev eth1
ip link set eth1 up
ip route replace 10.0.0.0/8 via 10.20.20.1 dev eth1

mkdir -p /srv/www
echo "web1 OK" > /srv/www/index.html
busybox-extras httpd -p 80 -h /srv/www
