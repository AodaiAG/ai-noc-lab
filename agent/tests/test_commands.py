import pytest

from ainoc.commands import CommandNotAllowed, validate_change, validate_readonly


@pytest.mark.parametrize("cmd", [
    "show ip ospf neighbor",
    "show   ip ospf   interface eth2",          # whitespace is normalised
    "show running-config",
    "show ip route 10.20.20.0/24",
    "ip -br addr",
    "ip route get 10.20.20.80",
    "bridge vlan show",
    "tc qdisc show",
    "nft list ruleset",
    "ps",
    "ping 10.20.20.80",
    "traceroute 10.20.10.53",
    "dig @10.20.10.53 web1.lab.local",
    "dig web1.lab.local A",
    "nc -z 10.20.10.53 53",
    "curl -I http://10.20.20.80/",
    "logs",
    "logs 200",
])
def test_allowed(cmd):
    assert validate_readonly(cmd) == " ".join(cmd.split())


@pytest.mark.parametrize("cmd", [
    "configure terminal",
    "conf t",
    "write memory",
    "show ip route; configure terminal",       # chaining
    "show ip route | include ospf",            # pipes
    "show $(id)",                              # substitution
    "show `id`",
    "show ip route > /tmp/x",
    "ip link set eth1 down",
    "ip route add 0.0.0.0/0 via 1.2.3.4",
    "nft flush ruleset",
    "nft add rule inet fw1 forward drop",
    "tc qdisc del dev eth3 root",
    "ping -f 10.0.0.1",                        # options
    "ping 10.0.0.1 10.0.0.2",
    "dig -f /etc/shadow",
    "curl -o /tmp/x http://10.20.20.80/",
    "curl -I file:///etc/passwd",
    "nc -l 4444",
    "logs 100000",
    "start-shell",
    "bash",
    "sh -c id",
    "",
    "show",
    'show "ip route"',
])
def test_denied(cmd):
    with pytest.raises(CommandNotAllowed):
        validate_readonly(cmd)


def test_change_interface_no_shutdown():
    assert validate_change(["interface eth2", "no shutdown"]) == ["interface eth2", "no shutdown"]


def test_change_ospf_timers():
    assert validate_change(["interface eth2", "no ip ospf hello-interval"])
    assert validate_change(["interface eth2.10", "ip ospf hello-interval 10", "ip ospf dead-interval 40", "exit"])


@pytest.mark.parametrize("commands", [
    [],
    ["no shutdown"],                                   # must start with interface
    ["interface eth2", "shutdown"],                    # only restoring changes
    ["interface eth2", "ip address 1.2.3.4/24"],
    ["router ospf", "no network 10.0.0.0/8 area 0"],
    ["interface eth2", "no shutdown", "end", "write memory"],
    ["interface eth2"] + ["no shutdown"] * 10,        # too long
])
def test_change_denied(commands):
    with pytest.raises(CommandNotAllowed):
        validate_change(commands)
