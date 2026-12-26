"""Failed logins: who is asking, and how long they have to wait. Only in memory: a restart forgets them."""
import math
import threading
from ipaddress import ip_address, ip_network
from time import monotonic


def read_proxies(text):
    """The addresses or networks of TRUSTED_PROXIES. What cannot be read is left out: trusting less is safe."""
    networks = []
    for part in filter(None, (p.strip() for p in text.split(','))):
        try:
            networks.append(ip_network(part, strict=False))
        except ValueError:
            print(f'WARNING: TRUSTED_PROXIES has {part!r}, which is not an address or a network. It is ignored.')
    return networks


def _address(text):
    try:
        ip = ip_address((text or '').strip())
    except ValueError:
        return None
    return getattr(ip, 'ipv4_mapped', None) or ip


def client_address(remote, forwarded, proxies):
    """X-Forwarded-For only counts if one of our proxies sent the request. Each proxy adds at the end who asked it, so
    it is read backwards up to the first address that is not ours: anything before that could be invented."""
    ip = _address(remote)
    if ip is None:
        return remote or '?'
    for hop in reversed(forwarded.split(',')):
        if not any(ip in network for network in proxies):
            break
        before = _address(hop)
        if before is None:
            break
        ip = before
    # one home or server has a whole /64 of IPv6 addresses to choose from
    return str(ip_network((ip.packed, 64), strict=False)) if ip.version == 6 else str(ip)


class Attempts:
    """After `limit` failures in `window` seconds, a client waits until the oldest one is that old."""

    def __init__(self, limit, window, max_clients=1000):
        self.limit, self.window, self.max_clients = limit, window, max_clients
        self._failures = {}         # client -> times of its last failures. The client that failed last goes at the end
        self._lock = threading.Lock()

    def wait(self, client):
        """Seconds left, or 0 if it can try."""
        with self._lock:
            times = self._failures.get(client, ())
            return max(0, math.ceil(times[0] + self.window - monotonic())) if len(times) >= self.limit else 0

    def failed(self, client):
        with self._lock:
            times = self._failures.pop(client, [])
            self._failures[client] = (times + [monotonic()])[-self.limit:]
            while len(self._failures) > self.max_clients:
                del self._failures[next(iter(self._failures))]
