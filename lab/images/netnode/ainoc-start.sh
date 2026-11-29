#!/bin/sh
# Entrypoint for ai-noc-lab nodes: start the management-plane services, install
# this node's FRR config, then hand off to FRR's own start script (watchfrr).
#
# Mounts provided by lab/ainoc.clab.yml (both read-only):
#   /config-common  files shared by every node (FRR daemons, vtysh.conf)
#   /config         this node's files (frr.conf, setup.sh, service configs)
set -eu

: "${SNMP_COMMUNITY:=ainoc-ro}"
: "${SNMP_ALLOWED_NET:=172.20.30.0/24}"
: "${SYSLOG_SERVER:=}"
: "${NETOPS_PASSWORD:=netops-lab}"

# --- FRR configuration --------------------------------------------------------
# Copied rather than mounted into /etc/frr, so nothing on the device can write
# back to the repo: "write memory" only changes the container's copy.
for dir in /config-common /config; do
    for f in daemons vtysh.conf frr.conf; do
        if [ -f "$dir/$f" ]; then
            cp "$dir/$f" "/etc/frr/$f"
        fi
    done
done
chown -R frr:frr /etc/frr

# --- Kernel: behave like a router ---------------------------------------------
sysctl -qw net.ipv4.ip_forward=1 || true
sysctl -qw net.ipv4.conf.all.rp_filter=0 || true
sysctl -qw net.ipv4.conf.default.rp_filter=0 || true

# --- Syslog -------------------------------------------------------------------
# FRR and dnsmasq log to /dev/log. Keep a local copy in /var/log/messages and
# forward to the collector (phase 2) when one is configured.
if [ -n "$SYSLOG_SERVER" ]; then
    syslogd -O /var/log/messages -L -R "$SYSLOG_SERVER:514"
else
    syslogd -O /var/log/messages
fi

# --- SNMP: read-only, answered only for the management network ----------------
mkdir -p /etc/snmp
cat > /etc/snmp/snmpd.conf <<EOF
agentAddress udp:161
rocommunity $SNMP_COMMUNITY $SNMP_ALLOWED_NET
sysLocation ai-noc-lab
sysContact noc@lab.invalid
EOF
snmpd -Lsd -p /var/run/snmpd.pid

# --- SSH ----------------------------------------------------------------------
echo "netops:$NETOPS_PASSWORD" | chpasswd >/dev/null
ssh-keygen -A >/dev/null
/usr/sbin/sshd -o UseDNS=no -o PermitRootLogin=no -o PasswordAuthentication=yes

exec /usr/lib/frr/docker-start
