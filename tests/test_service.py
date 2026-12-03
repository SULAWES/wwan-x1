import unittest
from dataclasses import replace
from datetime import date
from functools import partial
from unittest.mock import Mock, patch

from gi.repository import GLib

from wwan_x1 import api
from wwan_x1.hardware import GPP, MM, MODEM, PROPS, SIM
from wwan_x1.meter import Link
from wwan_x1.service import Collector, Endpoint, main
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

    def test_card_actions_check_live_slots_even_after_listing(self):
        c = self.collector
        self.store.record([("B", "", "", "eSIM"), ("C", "", "", "SIM")], [])
        self.assertEqual([(card["iccid"], card["recognized"]) for card in c.cards()],
                         [("A", True), ("B", False), ("C", False)])
        objects = {"/m": {MODEM: {"Sim": "/active", "SimSlots": ["/", "/second"]}},
                   "/active": {SIM: {"SimIdentifier": "A"}},
                   "/second": {SIM: {"SimIdentifier": "B", "Active": False}}}
        c.hardware.managed_objects = Mock(return_value=objects)
        with patch("wwan_x1.service.Polkit.Authority.get_sync"):
            handlers = Endpoint(c).handlers
        for iccid in ("A", "B"):
            with self.assertRaisesRegex(ValueError, "仍识别"):
                handlers["ArchiveCard"](iccid)
            with self.assertRaisesRegex(ValueError, "仍识别"):
                handlers["DeleteCard"](iccid, True)
        handlers["ArchiveCard"]("C")
        self.assertTrue(handlers["Cards"]()[2]["archived"])
        handlers["RestoreCard"]("C")
        self.assertFalse(handlers["Cards"]()[2]["archived"])
        with self.assertRaisesRegex(ValueError, "确认删除"):
            handlers["DeleteCard"]("C", False)
        handlers["DeleteCard"]("C", True)
        self.assertEqual([card["iccid"] for card in handlers["Cards"]()], ["A", "B"])

        objects.clear()  # Unplugged between samples, while the meter still tracks A.
        with self.assertRaisesRegex(ValueError, "仍识别"):
            handlers["DeleteCard"]("A", True)
        c.hardware.scan.side_effect = None
        c.hardware.scan.return_value = ([], [], [])
        c.poll()
        handlers["DeleteCard"]("A", True)
        self.assertEqual([card["iccid"] for card in c.cards()], ["B"])

    def test_card_management_requires_configure_permission(self):
        with patch("wwan_x1.service.Polkit.Authority.get_sync") as authority:
            endpoint = Endpoint(self.collector)
        check = authority.return_value.check_authorization_sync
        check.return_value.get_is_authorized.return_value = False
        for method, args in (("ArchiveCard", ("A",)), ("RestoreCard", ("A",)), ("DeleteCard", ("A", True))):
            invocation = Mock()
            endpoint.handlers[method] = Mock()
            params = GLib.Variant("(" + "".join(api.METHODS[method]) + ")", args)
            endpoint.dispatch(None, ":1.20", api.PATH, api.NAME, method, params, invocation)
            self.assertEqual(check.call_args.args[1], "org.wwan.x1.configure")
            self.assertEqual(invocation.return_dbus_error.call_args.args[0], api.NAME + ".Denied")
            endpoint.handlers[method].assert_not_called()

    def test_unknown_sim_inventory_blocks_archive_and_delete(self):
        c = self.collector
        c.hardware.managed_objects = Mock(return_value={"/m": {MODEM: {"SimSlots": ["/slot"]}}})
        with patch("wwan_x1.hardware.properties", side_effect=GLib.Error("cannot read slot")):
            with self.assertRaisesRegex(ValueError, "无法确认"):
                c.delete_card("A", True)
        with patch("wwan_x1.hardware.properties", return_value={}):
            with self.assertRaisesRegex(ValueError, "ICCID"):
                c.archive_card("A")
        c.hardware.managed_objects.side_effect = GLib.Error("MM restarting")
        with self.assertRaisesRegex(ValueError, "无法确认"):
            c.delete_card("A", True)
        c.sleeping = True
        with self.assertRaisesRegex(ValueError, "休眠"):
            c.archive_card("A")
        self.assertFalse(c.cards()[0]["archived"])

    def test_modem_manager_replacement_clears_backoff(self):
        self.collector.hardware.signal_attempts["/m"] = 600
        self.signals["NameOwnerChanged"](None, None, "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                         "NameOwnerChanged", GLib.Variant("(sss)", (MM, ":1.1", ":1.2")))
        self.assertEqual(self.collector.hardware.signal_attempts, {})
        self.collector.schedule.assert_called_once()


class CollectorStartupTests(unittest.TestCase):
    def test_first_status_when_bus_name_becomes_available(self):
        first = {}
        with patch("wwan_x1.service.Gio") as gio, patch("wwan_x1.service.GLib"), \
             patch("wwan_x1.service.Store", return_value=Store(":memory:")), \
             patch("wwan_x1.service.Endpoint") as endpoint, \
             patch("wwan_x1.hardware.Hardware.scan", return_value=([{"path": "/m", "iccid": "A"}], [], [])):
            def acquire(bus, name, flags, ready, lost):
                collector = endpoint.call_args.args[0]
                first.update(collector.status())
                ready(bus, name)
                return 1

            gio.bus_own_name_on_connection.side_effect = acquire
            self.assertEqual(main(), 0)
        self.assertEqual([m["path"] for m in first["modems"]], ["/m"])
        self.assertIsNotNone(first["updated"])
