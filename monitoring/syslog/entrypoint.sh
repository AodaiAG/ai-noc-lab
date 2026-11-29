#!/bin/sh
set -eu
rsyslogd -f /etc/rsyslog.conf -i /var/run/rsyslogd.pid
exec zabbix_agentd -f -c /etc/zabbix/zabbix_agentd.conf
