"""Measure interface deltas only between observations of the same data session."""
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path


@dataclass(frozen=True)
class Link:
    modem: str
    sim_path: str
    iccid: str
    operator: str
    iface: str
    bearers: tuple[str, ...]

    @property
    def session(self):
        return self.modem, self.sim_path, self.iccid, self.iface, self.bearers


@dataclass
class Reading:
    link: Link
    index: int
    rx: int
    tx: int
    clock: float
    wall: float
    operator_uncertain: bool = False


def read_counter(iface, root=Path("/sys/class/net")):
    if not iface or iface in (".", "..") or "/" in iface:
        return None
    device = root / iface
    try:
        index = int((device / "ifindex").read_text())
        rx = int((device / "statistics/rx_bytes").read_text())
        tx = int((device / "statistics/tx_bytes").read_text())
        if int((device / "ifindex").read_text()) == index:
            return index, rx, tx
    except (OSError, ValueError):
        pass
    return None


def daily_parts(start, end, rx, tx):
    """Estimate the midnight split by elapsed wall time; preserve both byte totals."""
    last = datetime.fromtimestamp(end).date()
    first = datetime.fromtimestamp(start).date()
    if first < last and 0 < end - start <= 60:
        boundary = datetime.combine(last, time.min).timestamp()
        share = max(0, min(1, (boundary-start)/(end-start)))
        a, b = int(rx*share), int(tx*share)
        yield first.isoformat(), a, b
        rx, tx = rx-a, tx-b
    yield last.isoformat(), rx, tx


class Meter:
    def __init__(self):
        self.previous = {}

    def invalidate(self, path=None):
        if path is None:
            self.previous.clear()
        else:
            self.previous = {iface: r for iface, r in self.previous.items()
                             if path not in (r.link.modem, r.link.sim_path, *r.link.bearers)}

    def operator_changed(self, path, code):
        # Several PLMN changes can arrive before the next counter read.
        for reading in self.previous.values():
            if reading.link.modem == path and reading.link.operator != code:
                reading.operator_uncertain = True

    def sample(self, links, clock, wall, counter=read_counter):
        current, rates, deltas = {}, {}, []
        by_iface = {}
        for link in links:
            by_iface.setdefault(link.iface, set()).add(link)
        for iface, owners in by_iface.items():
            if len(owners) != 1:
                continue
            link, = owners
            values = counter(iface)
            if values is None:
                continue
            now = Reading(link, *values, clock, wall)
            current[iface] = now
            old = self.previous.get(iface)
            if old is None or now.index != old.index or old.link.session != link.session:
                continue
            elapsed = clock - old.clock
            rx, tx = now.rx-old.rx, now.tx-old.tx
            if not 0 < elapsed <= 60 or min(rx, tx) < 0:
                continue
            rate = rates.setdefault(link.modem, [0.0, 0.0])
            rate[0] += rx / elapsed
            rate[1] += tx / elapsed
            if rx or tx:
                operator = link.operator
                if old.operator_uncertain or operator != old.link.operator:
                    operator = "unknown"
                for day, down, up in daily_parts(old.wall, wall, rx, tx):
                    deltas.append((link.iccid, operator, day, down, up))
        self.previous = current
        return rates, deltas
