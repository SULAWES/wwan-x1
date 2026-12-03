import unittest
from unittest.mock import patch

from gi.repository import GLib

from wwan_x1.hardware import GPP, MODEM, SIGNAL, SIM, Hardware, describe, set_mode
from wwan_x1.radio import ANY, mode_description, modes, signal_value


class HardwareTests(unittest.TestCase):
    def test_advertised_modes(self):
        choices = modes([(28, 0), (24, 16), (16, 0), (8, 0), (28, 16)])
        self.assertEqual(choices, {"auto": (28, 0), "prefer-5g": (24, 16), "4g-only": (8, 0)})
        self.assertEqual(modes([(16, 0), (24, 0)]), {"auto": (24, 0)})
        self.assertEqual(modes([(16, 0)]), {})

    def test_any_mode_description(self):
        self.assertEqual(mode_description((ANY, 0)), "自动")
        self.assertEqual(mode_description((ANY, 16)), "自动（优先 5G）")
        self.assertEqual(mode_description((24, 16)), "4G / 5G（优先 5G）")

    def test_scan_recognizes_current_and_inactive_slots(self):
        objects = {"/m": {MODEM: {"Sim": "/primary", "SimSlots": ["/", "/other"]}},
                   "/primary": {SIM: {"SimIdentifier": "A"}}}
        hardware = Hardware(None)
        with patch.object(hardware, "managed_objects", return_value=objects), \
             patch("wwan_x1.hardware.host_devices", return_value={}), \
             patch("wwan_x1.hardware.properties", return_value={"SimIdentifier": "B", "Active": False}) as read:
            views, cards, _ = hardware.scan()
        read.assert_called_once_with(None, "org.freedesktop.ModemManager1", "/other", SIM)
        self.assertEqual([v["iccid"] for v in views], ["A"])
        self.assertEqual({card[0] for card in cards}, {"A", "B"})

    def test_signal_backoff_only_after_failure(self):
        hardware = Hardware(None)
        with patch("wwan_x1.hardware.call", side_effect=[GLib.Error("failed"), None, None]) as setup, \
             patch("wwan_x1.hardware.time.monotonic", return_value=100) as clock:
            hardware.enable_measurements("/m", {})
            clock.return_value = 699
            hardware.enable_measurements("/m", {})
            self.assertEqual(setup.call_count, 1)
            clock.return_value = 700
            hardware.enable_measurements("/m", {})
            self.assertNotIn("/m", hardware.signal_attempts)
            hardware.enable_measurements("/m", {"Rate": 15})
            self.assertEqual(setup.call_count, 2)
            hardware.enable_measurements("/m", {})  # Reporting was disabled again.
            self.assertEqual(setup.call_count, 3)

    def test_mode_call_signature_and_unsupported_rejection(self):
        with patch("wwan_x1.hardware.Gio.bus_get_sync"), patch(
            "wwan_x1.hardware.properties", return_value={"SupportedModes": [(24, 16)]}
        ), patch("wwan_x1.hardware.call") as send:
            set_mode("/modem", "prefer-5g")
            params = send.call_args.args[-1]
            self.assertEqual(params.get_type_string(), "((uu))")
            self.assertEqual(params.unpack(), ((24, 16),))
            with self.assertRaises(ValueError):
                set_mode("/modem", "4g-only")
            send.assert_called_once()

    def test_signal(self):
        signal = {"Lte": {"rssi": -70, "rsrp": -98}, "Nr5g": {"rsrp": -102},
                  "Umts": {"rscp": -90}, "Gsm": {"rssi": -75}}
        for access, metric, value in ((1 << 15, "RSRP", -102), (1 << 14, "RSRP", -98),
                                      (1 << 17, "RSRP", -98), (3 << 14, "RSRP", -102),
                                      (1 << 6, "RSCP", -90), (1 << 4, "RSSI", -75)):
            with self.subTest(access=access):
                view, _ = describe("/m", {MODEM: {"AccessTechnologies": access}, SIGNAL: signal}, {}, {}, {})
                self.assertEqual(view["dbm"], {"metric": metric, "value": value})
        self.assertIsNone(signal_value(signal, 0))
        self.assertIsNone(signal_value(signal, 0xffffffff))
        self.assertIsNone(signal_value({"Lte": signal["Lte"]}, 1 << 15))
        del signal["Nr5g"]["rsrp"]
        self.assertEqual(signal_value(signal, 3 << 14)["value"], -98)
        del signal["Lte"]["rsrp"]
        self.assertEqual(signal_value(signal, 1 << 14), {"metric": "RSSI", "value": -70})

    def test_ppp_and_multiple_bearers(self):
        obj = {MODEM: {"Sim": "/s", "Bearers": ["/a", "/b", "/attach"],
                       "SignalQuality": (50, True)}, GPP: {"OperatorCode": "00201", "RegistrationState": 5}}
        sims = {"/s": {"SimIdentifier": "profile", "SimType": 2, "OperatorIdentifier": "00101"}}
        data = {"Connected": True, "Interface": "ttyUSB0", "Ip4Config": {"method": 1}}
        bearers = {"/a": data, "/b": data, "/attach": dict(data, BearerType=2)}
        devices = {"ppp0": ("/m", {4: ["192.0.2.1"], 6: ["2001:db8::1"]})}
        view, links = describe("/m", obj, sims, bearers, devices)
        self.assertEqual(view["home"], "00101")
        self.assertTrue(view["roaming"])
        self.assertEqual(view["kind"], "eSIM")
        self.assertEqual(view["ipv6"], ["2001:db8::1"])
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].iface, "ppp0")
        self.assertEqual(links[0].bearers, ("/a", "/b"))
        self.assertEqual(describe("/m", obj, {}, bearers, devices)[1], [])
        self.assertEqual(describe("/m", obj, sims, bearers, {})[1], [])
