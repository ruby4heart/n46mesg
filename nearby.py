"""Finds the plugin of an AstrBot that runs on the same server as this program.

Most run AstrBot in Docker.  Its container has an address of its own, which the
server reaches without any port being opened or passed on, but the address
changes now and then.  So nobody is asked for it: this looks at every address
that a container can have here, at the few ports on which the plugin waits.
"""

from __future__ import annotations

import errno
import ipaddress
import selectors
import socket
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path


PORTS = range(6190, 6200)  # the plugin takes the first one that is free
SELF = "127.0.0.1"
FIRST_ADDRESSES = 30  # Docker counts up from the beginning of a network
MOST_NETWORKS = 12
ANSWER_SECONDS = 0.8  # on the same machine
AT_ONCE = 300
BRIDGES = ("docker", "br-", "podman", "cni", "veth", "lxdbr", "nerdctl")


def container_networks(routes: str) -> list[ipaddress.IPv4Network]:
    """The networks of containers, from /proc/net/route."""
    found = []
    for line in routes.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 8 or not parts[0].startswith(BRIDGES):
            continue
        try:
            place, mask = (socket.inet_ntoa(int(parts[at], 16).to_bytes(4, "little")) for at in (1, 7))
            network = ipaddress.IPv4Network(f"{place}/{mask}")
        except (ValueError, OSError, OverflowError):
            continue
        if network.is_private and 16 <= network.prefixlen <= 30:
            found.append(network)
    return found[:MOST_NETWORKS]


def seen_neighbours(table: str, networks: Iterable[ipaddress.IPv4Network]) -> list[str]:
    """Addresses that have answered this machine, from /proc/net/arp."""
    networks, found = list(networks), []
    for line in table.splitlines()[1:]:
        parts = line.split()
        try:
            address, known = ipaddress.IPv4Address(parts[0]), int(parts[2], 16) & 2
        except (ValueError, IndexError):
            continue
        if known and any(address in network for network in networks):
            found.append(str(address))
    return found


def possible_addresses(proc: Path = Path("/proc/net")) -> list[str]:
    def read(name: str) -> str:
        try:
            return (proc / name).read_text(encoding="ascii", errors="replace")
        except OSError:
            return ""

    networks = container_networks(read("route"))
    addresses = [SELF, *seen_neighbours(read("arp"), networks)]
    for network in networks:
        addresses += [str(network[at]) for at in range(1, min(FIRST_ADDRESSES + 1, network.num_addresses - 1))]
    return list(dict.fromkeys(addresses))


def answering(places: list[tuple[str, int]], seconds: float = ANSWER_SECONDS) -> Iterator[tuple[str, int]]:
    """Those places at which something takes a connection."""
    for start in range(0, len(places), AT_ONCE):
        with selectors.DefaultSelector() as waiting:
            try:
                for place in places[start:start + AT_ONCE]:
                    line = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    line.setblocking(False)
                    waiting.register(line, selectors.EVENT_WRITE, place)
                    if line.connect_ex(place) not in {0, errno.EINPROGRESS, errno.EWOULDBLOCK, errno.ECONNREFUSED}:
                        waiting.unregister(line).fileobj.close()
                open_ones, until = [], time.monotonic() + seconds
                while waiting.get_map() and (left := until - time.monotonic()) > 0:
                    for key, _ in waiting.select(left):
                        if key.fileobj.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) == 0:
                            open_ones.append(key.data)
                        waiting.unregister(key.fileobj).fileobj.close()
            finally:
                for key in list(waiting.get_map().values()):
                    key.fileobj.close()
        yield from sorted(open_ones, key=places.index)


def find(is_plugin: Callable[[str, int], bool], addresses: list[str] | None = None, ports: Iterable[int] = PORTS) -> tuple[str, int] | None:
    """Where our plugin waits; everything that takes a connection is asked."""
    ports = list(ports)
    places = [(address, port) for address in (possible_addresses() if addresses is None else addresses) for port in ports]
    for place in answering(places):
        if is_plugin(*place):
            return place
    return None
