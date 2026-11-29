#!/usr/bin/env bash
# Health checks for the running lab. Run from the repo root:  make smoke
# Exit code 0 means every check passed.
set -uo pipefail

LAB="clab-ainoc"
SNMP_COMMUNITY="ainoc-ro"
NETOPS_PASSWORD="netops-lab"
pass=0
fail=0

on() { local node=$1; shift; docker exec "$LAB-$node" "$@"; }

check() {
    local name=$1; shift
    if "$@" >/dev/null 2>&1; then
        printf '  PASS  %s\n' "$name"; pass=$((pass + 1))
    else
        printf '  FAIL  %s\n' "$name"; fail=$((fail + 1))
    fi
}

# --- individual checks -------------------------------------------------------
ospf_full() {          # ospf_full <node> <expected number of Full neighbours>
    [ "$(on "$1" vtysh -c 'show ip ospf neighbor' | grep -c Full)" -eq "$2" ]
}
has_ospf_route() {     # has_ospf_route <node> <prefix>
    on "$1" vtysh -c 'show ip route ospf' | grep -q "$2"
}
dns_answers() {
    [ "$(on client1 dig +short +time=2 +tries=1 @10.20.10.53 web1.lab.local)" = "10.20.20.80" ]
}
port_blocked() {       # port_blocked <ip> <port>: TCP connect from client1 must fail
    ! on client1 nc -z -w 2 "$1" "$2"
}
snmp_sysname() {       # r1 polls r2 over the management network
    on r1 snmpget -v2c -c "$SNMP_COMMUNITY" -Oqv 172.20.30.12 1.3.6.1.2.1.1.5.0 | grep -q r2
}
netops() {             # netops <mgmt-ip> <command>: run through the read-only shell
    on r1 sshpass -p "$NETOPS_PASSWORD" ssh -o StrictHostKeyChecking=no \
        -o UserKnownHostsFile=/dev/null -o ConnectTimeout=5 "netops@$1" "$2"
}
ssh_show()      { netops 172.20.30.12 'show version' | grep -q FRRouting; }
ssh_no_config() { netops 172.20.30.12 'configure terminal' | grep -q 'Not allowed'; }
ssh_no_shell()  { netops 172.20.30.12 'sh -c id' | grep -q 'Not allowed'; }
ssh_nft_read()  { netops 172.20.30.14 'nft list ruleset' | grep -q 'table inet fw1'; }
snmp_ospf() {          # OSPF neighbour count extend on r3 (expects 3)
    on r1 snmpget -v2c -c "$SNMP_COMMUNITY" -Oqv 172.20.30.13 \
        1.3.6.1.4.1.8072.1.3.2.3.1.1.9.111.115.112.102.95.102.117.108.108 | grep -q 3
}
zabbix_agents() {      # Zabbix agent listening on the servers and the probe
    for ip in 172.20.30.31 172.20.30.32 172.20.30.41; do on r1 nc -z -w 2 "$ip" 10050 || return 1; done
}

# --- run ---------------------------------------------------------------------
if ! docker inspect "$LAB-r1" >/dev/null 2>&1; then
    echo "Lab is not running (no container $LAB-r1). Start it with: make up" >&2
    exit 2
fi

echo "Waiting for OSPF to converge (up to 60s)..."
for _ in $(seq 1 30); do
    ospf_full r3 3 2>/dev/null && break
    sleep 2
done

echo "Routing"
check "r1  has 2 OSPF neighbours in Full"        ospf_full r1 2
check "r2  has 2 OSPF neighbours in Full"        ospf_full r2 2
check "r3  has 3 OSPF neighbours in Full"        ospf_full r3 3
check "fw1 has 1 OSPF neighbour in Full"         ospf_full fw1 1
check "r1  learns VLAN 20 (10.20.20.0/24) via OSPF" has_ospf_route r1 10.20.20.0/24

echo "Services, tested from client1 across the core and firewall"
check "ping web1 (10.20.20.80)"                   on client1 ping -c 2 -W 2 10.20.20.80
check "dns1 resolves web1.lab.local"              dns_answers
check "HTTP GET http://10.20.20.80/"              on client1 curl -sf -m 3 http://10.20.20.80/
check "fw1 blocks tcp/22 to web1"                 port_blocked 10.20.20.80 22

echo "Management plane"
check "SNMP: r1 reads sysName from r2"            snmp_sysname
check "SNMP: OSPF neighbour extend on r3 = 3"     snmp_ospf
check "Zabbix agent up on dns1, web1, client1"    zabbix_agents

echo "Read-only account (netops)"
check "runs 'show version' on r2"                 ssh_show
check "is refused 'configure terminal'"           ssh_no_config
check "is refused a shell"                        ssh_no_shell
check "can read fw1 rules (nft list ruleset)"     ssh_nft_read

echo
echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
