# Central syslog collector: rsyslog receives UDP/514 from every lab node and
# writes one file per device. A Zabbix agent on the same box watches the
# combined log for critical events (OSPF adjacency changes, service exits).
FROM alpine:3.22

RUN apk add --no-cache rsyslog zabbix-agent \
    && mkdir -p /var/log/remote /var/lib/rsyslog /var/run/zabbix \
    && chown zabbix:zabbix /var/run/zabbix

COPY rsyslog.conf /etc/rsyslog.conf
COPY zabbix_agentd.conf /etc/zabbix/zabbix_agentd.conf
COPY entrypoint.sh /entrypoint.sh
RUN chmod 0755 /entrypoint.sh

EXPOSE 514/udp 10050/tcp
ENTRYPOINT ["/entrypoint.sh"]
