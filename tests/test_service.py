import unittest
from dataclasses import replace
from datetime import date
from functools import partial
from unittest.mock import Mock

from gi.repository import GLib

from wwan_x1.hardware import GPP, MM, MODEM, PROPS
from wwan_x1.meter import Link
from wwan_x1.service import Collector
from wwan_x1.storage import Store


class CollectorBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.link = Link("/m", "/sim", "A", "00101", "wwan0", ("/bearer",))
        self.counts = (1, 100, 50)
        self.collector = Collector(Mock(), self.store)
        self.collector.hardware.scan = Mock(side_effect=lambda **_: (
            [{"path": "/m"}], [("A", "", "", "SIM")], [self.link]))
        meter = self.collector.meter
        meter.sample = partial(meter.sample, counter=lambda iface: self.counts)
        self.collector.schedule = Mock()
        self.collector.watch()
        self.signals = {call.args[2]: call.args[6]
                        for call in self.collector.bus.signal_subscribe.call_args_list}
        self.collector.poll()

    def usage(self, operator=""):
        day = date.today().isoformat()
        return self.store.usage(day, day, "A", operator)["total"]

    def sleep(self, sleeping):
        self.signals["PrepareForSleep"](None, None, None, None, "PrepareForSleep",
                                        GLib.Variant("(b)", (sleeping,)))

    def changed(self, iface, prop, value):
        self.signals["PropertiesChanged"](None, None, "/m", PROPS, "PropertiesChanged",
            GLib.Variant("(sa{sv}as)", (iface, {prop: value}, [])))

    def test_sleep_flush_then_resume_with_new_baseline(self):
        self.counts = (1, 125, 60)
        self.sleep(True)
        self.assertEqual(self.usage(), 35)
        self.collector.hardware.scan.assert_called_with(enable_signal=False)
        self.assertFalse(self.collector.meter.previous)
        self.counts = (1, 300, 90)
        self.collector.poll()
        self.sleep(False)
        self.collector.poll()
        self.assertEqual(self.usage(), 35)
        self.counts = (1, 340, 100)
        self.collector.poll(final=True)
        self.assertEqual(self.usage(), 85)

    def test_plmn_event_keeps_baseline_but_sim_event_discards_it(self):
        self.changed(GPP, "OperatorCode", GLib.Variant("s", "00202"))
        self.link = replace(self.link, operator="00202")
        self.counts = (1, 115, 55)
        self.collector.poll()
        self.assertEqual(self.usage("unknown"), 20)
        self.changed(MODEM, "Sim", GLib.Variant("o", "/sim2"))
        self.assertFalse(self.collector.meter.previous)
        self.counts = (1, 200, 100)
        self.collector.poll(final=True)
        self.assertEqual(self.usage(), 20)

    def test_modem_manager_replacement_clears_backoff(self):
        self.collector.hardware.signal_attempts["/m"] = 600
        self.signals["NameOwnerChanged"](None, None, "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                         "NameOwnerChanged", GLib.Variant("(sss)", (MM, ":1.1", ":1.2")))
        self.assertEqual(self.collector.hardware.signal_attempts, {})
        self.collector.schedule.assert_called_once()
