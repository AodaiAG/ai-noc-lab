"""The inventory must agree with the topology file and the device configs."""

import ipaddress
import re

import yaml


def test_devices_match_topology(repo_root, inventory):
    topo = yaml.safe_load((repo_root / "lab" / "ainoc.clab.yml").read_text())
    nodes = topo["topology"]["nodes"]
    assert set(nodes) == set(inventory.devices)
    for name, node in nodes.items():
        assert inventory.devices[name].mgmt_ip == node["mgmt-ipv4"], name


def test_links_match_topology(repo_root, inventory):
    topo = yaml.safe_load((repo_root / "lab" / "ainoc.clab.yml").read_text())
    clab_links = {frozenset(link["endpoints"]) for link in topo["topology"]["links"]}
    inv_links = {frozenset(pair) for pair in inventory.links()}
    assert inv_links == clab_links


def test_peers_are_symmetric(inventory):
    for dev in inventory.devices.values():
        for ifname, iface in dev.interfaces.items():
            if iface.peer:
                peer_dev, peer_if = iface.peer.split(":")
                assert inventory.devices[peer_dev].interfaces[peer_if].peer == f"{dev.name}:{ifname}"


def test_router_addresses_match_frr_configs(repo_root, inventory):
    for dev in inventory.devices.values():
        conf = repo_root / "lab" / "configs" / dev.name / "frr.conf"
        if not conf.exists():
            continue
        configured = dict(re.findall(r"^interface (\S+)\n(?:.*\n)*? ip address (\S+)", conf.read_text(), re.M))
        for ifname, iface in dev.interfaces.items():
            if iface.ip:
                assert configured.get(ifname) == iface.ip, f"{dev.name} {ifname}"
        assert configured.get("lo") == f"{dev.loopback}/32"


def test_p2p_peers_share_subnet(inventory):
    for a, b in inventory.links():
        da, ia = a.split(":")
        db, ib = b.split(":")
        ipa, ipb = inventory.devices[da].interfaces[ia].ip, inventory.devices[db].interfaces[ib].ip
        if ipa and ipb:
            assert ipaddress.ip_interface(ipa).network == ipaddress.ip_interface(ipb).network, (a, b)


def test_expected_ospf_neighbours_match_links(inventory):
    """Expected count = links to other OSPF speakers (routers and the firewall)."""
    for dev in inventory.devices.values():
        if dev.ospf_neighbors_expected is None:
            continue
        neighbours = {
            iface.peer.split(":")[0]
            for iface in dev.interfaces.values()
            if iface.peer and inventory.devices[iface.peer.split(":")[0]].runs_frr
        }
        assert len(neighbours) == dev.ospf_neighbors_expected, dev.name


def test_summary_is_json_serialisable(inventory):
    import json
    json.dumps(inventory.summary())
