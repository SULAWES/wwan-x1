import unittest
from unittest.mock import patch

from wwan_x1.display import signal_bars, signal_text
from wwan_x1.hardware import GPP, MM, MM_ROOT, MODEM, OBJECTS, SIGNAL, SIM, Hardware, describe, set_mode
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

    def test_scan_only_reads_published_signal(self):
        hardware = Hardware(None)
        modem = {"State": 11, "AccessTechnologies": 1 << 14, "SignalQuality": (50, True)}
        for signal, expected in (({"Rate": 30, "Lte": {"rsrp": -98}}, "50% · -98 dBm RSRP"),
                                 ({"Rate": 0}, "50%")):
            objects = {"/m": {MODEM: modem, SIGNAL: signal}}
            with self.subTest(signal=signal), patch("wwan_x1.hardware.host_devices", return_value={}), \
                 patch("wwan_x1.hardware.call", return_value=objects) as send:
                views, _, _ = hardware.scan()
                send.assert_called_once_with(None, MM, MM_ROOT, OBJECTS, "GetManagedObjects")
                self.assertEqual(signal_text(views[0]), expected)

    def test_signal_quality_without_extended_signal(self):
        for quality, recent, expected in ((65, True, "65%"), (65, False, "65%（上次读数）"),
                                          (0, True, "0%"), (0, False, "暂无读数")):
            with self.subTest(quality=quality, recent=recent):
                modem = {"SignalQuality": (quality, recent)}
                view, _ = describe("/m", {MODEM: modem}, {}, {}, {})
                self.assertIsNone(view["dbm"])
                self.assertEqual(signal_text(view), expected)

    def test_signal_bars_use_stale_quality_only_without_dbm(self):
        rsrp, rssi = ({"value": -95, "metric": metric} for metric in ("RSRP", "RSSI"))
        for quality, recent, dbm, expected in ((38, True, None, 1), (80, True, None, 4), (0, True, rsrp, 0),
                                               (85, False, None, 4), (32, False, None, 1), (85, False, rsrp, 3),
                                               (None, False, rssi, 2), (None, False, None, 0)):
            with self.subTest(quality=quality, recent=recent, dbm=dbm):
                self.assertEqual(signal_bars({"quality": quality, "quality_recent": recent, "dbm": dbm}), expected)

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
