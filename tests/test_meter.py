import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from wwan_x1.meter import Link, Meter, daily_parts, read_counter


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.meter = Meter()
        self.link = Link("/m/0", "/s/0", "cardA", "00102", "wwan0", ("/b/1",))
        self.counts = (1, 1000, 600)
        self.now = 1
        self.sample(self.link)

    def sample(self, *links):
        self.now += 3
        return self.meter.sample(links, self.now, self.now, lambda _: self.counts)

    def test_separate_rx_tx_and_rate(self):
        self.counts = (1, 1120, 630)
        rates, rows = self.sample(self.link, self.link)
        self.assertEqual(rates[self.link.modem], [40, 10])
        self.assertEqual(rows[0][-2:], (120, 30))
        self.assertEqual(self.sample(self.link)[1], [])

    def test_identity_boundaries(self):
        for change in (dict(iccid="cardB"), dict(modem="/m/2"), dict(bearers=("/b/9",)),
                       dict(sim_path="/s/2"), dict(iface="wwan2")):
            with self.subTest(change=change):
                self.sample(self.link)
                self.counts = (1, self.counts[1]+800, self.counts[2]+80)
                self.assertEqual(self.sample(replace(self.link, **change)), ({}, []))

    def test_plmn_transition_preserves_bytes_and_rate(self):
        new = replace(self.link, operator="00201")
        self.counts = (1, 1090, 630)
        rates, rows = self.sample(new)
        self.assertEqual(rates[new.modem], [30, 10])
        self.assertEqual((rows[0][1], *rows[0][-2:]), ("unknown", 90, 30))
        self.counts = (1, 1120, 645)
        rows = self.sample(new)[1]
        self.assertEqual((rows[0][1], *rows[0][-2:]), ("00201", 30, 15))

    def test_multiple_operator_events_before_sample(self):
        self.meter.operator_changed(self.link.modem, "00201")
        self.meter.operator_changed(self.link.modem, self.link.operator)
        self.counts = (1, 1060, 610)
        self.assertEqual(self.sample(self.link)[1][0][1], "unknown")
        self.meter.operator_changed(self.link.modem, self.link.operator)
        self.counts = (1, 1070, 620)
        self.assertEqual(self.sample(self.link)[1][0][1], self.link.operator)

    def test_operator_change_does_not_bridge_interface_reset(self):
        self.counts = (2, 8000, 9000)
        self.assertEqual(self.sample(replace(self.link, operator="00201")), ({}, []))

    def test_disconnect_restart_reset_and_resume(self):
        self.sample()
        self.counts = (1, 9000, 10000)
        self.assertEqual(self.sample(self.link), ({}, []))
        self.counts = (1, 1, 20)
        self.assertEqual(self.sample(self.link), ({}, []))
        self.counts = (2, 200, 300)
        self.assertEqual(self.sample(self.link), ({}, []))
        self.now += 1200
        self.assertEqual(self.sample(self.link), ({}, []))
        self.meter.invalidate("/b/1")
        self.assertEqual(self.sample(self.link), ({}, []))
        self.meter = Meter()
        self.assertEqual(self.sample(self.link), ({}, []))

    def test_ambiguous_interface_is_not_charged(self):
        self.counts = (1, 10000, 10000)
        self.assertEqual(self.sample(self.link, replace(self.link, iccid="B")), ({}, []))
        self.assertEqual(self.sample(self.link), ({}, []))

    def test_local_midnight(self):
        midnight = datetime(2026, 3, 1).timestamp()
        parts = list(daily_parts(midnight-2, midnight+2, 101, 33))
        self.assertEqual(parts, [("2026-02-28", 50, 16), ("2026-03-01", 51, 17)])

    def test_sysfs(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "wwan0"
            (device / "statistics").mkdir(parents=True)
            for name, n in (("ifindex", 12), ("statistics/rx_bytes", 5), ("statistics/tx_bytes", 6)):
                (device / name).write_text(str(n))
            self.assertEqual(read_counter("wwan0", root), (12, 5, 6))
            self.assertIsNone(read_counter("../", root))
            self.assertIsNone(read_counter("gone", root))
