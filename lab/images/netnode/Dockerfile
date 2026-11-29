# ai-noc-lab network node image
#
# One image for every node in the lab: routers, firewall, switch and servers.
# Base: the official FRRouting image (Alpine 3.22). Added on top:
#   SSH     two accounts (below); root login and all SSH forwarding are off
#   SNMP    net-snmp agent, read-only community, mgmt network only, plus
#           extends for OSPF neighbour count and per-container CPU
#   syslog  busybox syslogd; forwards to the collector when SYSLOG_SERVER is set
#   Zabbix  agent for servers and the user probe (ZABBIX_AGENT=yes)
#   tools   nftables (fw1), iproute2/bridge/tc (sw1 VLANs, latency faults),
#           dnsmasq (dns1), busybox httpd (web1), dig/curl/nc/tcpdump
ARG FRR_VERSION=10.6.2
FROM quay.io/frrouting/frr:${FRR_VERSION}

# The two test -x checks fail the build early if the base image layout changes.
RUN apk add --no-cache \
        openssh-server openssh-keygen openssh-client-default sshpass doas \
        net-snmp net-snmp-tools zabbix-agent \
        nftables iproute2 \
        dnsmasq busybox-extras \
        bind-tools curl netcat-openbsd tcpdump \
    && test -x /usr/lib/frr/docker-start \
    && test -x /usr/bin/vtysh

COPY ainoc-start.sh /usr/local/bin/ainoc-start
COPY ainoc-rsh /usr/local/bin/ainoc-rsh
COPY libexec/ /usr/local/libexec/ainoc/

# Accounts (passwords are set at container start from the environment):
#   netops    read-only diagnostics for the AI agent. Login shell is ainoc-rsh,
#             an allow-list shell; doas lets it run exactly one privileged
#             read: "nft list ruleset".
#   netadmin  configuration changes, used only after a human approves them in
#             Slack. Login shell is vtysh.
# vtysh needs the frr/frrvty groups to reach the FRR daemons' sockets.
RUN chmod 0755 /usr/local/bin/ainoc-start /usr/local/bin/ainoc-rsh /usr/local/libexec/ainoc/* \
    && adduser -D -s /usr/local/bin/ainoc-rsh netops \
    && adduser -D -s /usr/bin/vtysh netadmin \
    && for u in netops netadmin; do addgroup "$u" frr && addgroup "$u" frrvty; done \
    && printf '%s\n' /usr/local/bin/ainoc-rsh /usr/bin/vtysh >> /etc/shells \
    && echo 'permit nopass netops as root cmd /usr/sbin/nft args list ruleset' > /etc/doas.conf \
    && chmod 0400 /etc/doas.conf \
    && doas -C /etc/doas.conf

# The base image's ENTRYPOINT (tini) is kept and runs this as its child.
CMD ["/usr/local/bin/ainoc-start"]
