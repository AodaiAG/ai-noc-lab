# ai-noc-lab network node image
#
# One image for every node in the lab: routers, firewall, switch and servers.
# Base: the official FRRouting image (Alpine 3.22). Added on top:
#   SSH     "netops" account for read-only diagnostics; logs straight into vtysh
#   SNMP    net-snmp agent, read-only community, restricted to the mgmt network
#   syslog  busybox syslogd; forwards to the collector when SYSLOG_SERVER is set
#   tools   nftables (fw1), iproute2/bridge (sw1 VLANs), dnsmasq (dns1),
#           busybox httpd (web1), dig/curl/nc/tcpdump/sshpass for troubleshooting
ARG FRR_VERSION=10.6.2
FROM quay.io/frrouting/frr:${FRR_VERSION}

# The two test -x checks fail the build early if the base image layout changes.
RUN apk add --no-cache \
        openssh-server openssh-keygen openssh-client-default sshpass \
        net-snmp net-snmp-tools \
        nftables iproute2 \
        dnsmasq busybox-extras \
        bind-tools curl netcat-openbsd tcpdump \
    && test -x /usr/lib/frr/docker-start \
    && test -x /usr/bin/vtysh

# Read-only diagnostics account for the AI agent (phase 3).
# Its login shell is vtysh, so an SSH session gets the router CLI, not a Linux
# shell. vtysh needs the frr/frrvty groups to reach the FRR daemons' sockets.
# The password is set at container start from NETOPS_PASSWORD.
RUN adduser -D -s /usr/bin/vtysh netops \
    && addgroup netops frr \
    && addgroup netops frrvty \
    && echo /usr/bin/vtysh >> /etc/shells

COPY ainoc-start.sh /usr/local/bin/ainoc-start
RUN chmod 0755 /usr/local/bin/ainoc-start

# The base image's ENTRYPOINT (tini) is kept and runs this as its child.
CMD ["/usr/local/bin/ainoc-start"]
