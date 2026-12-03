import sqlite3
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from wwan_x1.plans import format_bytes, parse_bytes, period, quota_bytes
from wwan_x1.storage import Store


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "usage.sqlite"
        self.store = Store(self.path)
        self.addCleanup(lambda: self.store.db.close())
        self.store.record([("a", "00101", "Home", "eSIM"), ("b", "00102", "", "SIM")], [
            ("a", "00101", "2024-01-31", 50, 10), ("a", "00102", "2024-02-01", 15, 25),
            ("b", "00102", "2024-02-01", 500, 10)])

    def test_filtered_usage_and_reopen(self):
        self.store.db.close()
        self.store = Store(self.path)
        result = self.store.usage("2024-01-01", "2024-02-28", "a", group="month")
        self.assertEqual((result["rx"], result["tx"], result["total"]), (65, 35, 100))
        self.assertEqual([r["bucket"] for r in result["rows"]], ["2024-01", "2024-02"])
        self.assertEqual(self.store.usage("2024-02-01", "2024-02-01", "a", "00102")["total"], 40)
        self.assertEqual(self.store.usage("2024-02-01", "2024-02-01", "a", "00101")["total"], 0)

    def test_sample_atomicity(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.record([], [("a", "00101", "2024-02-01", 45, 7),
                                   ("missing", "00101", "2024-02-01", 1, 2)])
        self.assertEqual(self.store.usage("2024-02-01", "2024-02-01", "a")["total"], 40)

    def test_archive_migration_alerts_and_rediscovery(self):
        today = date(2024, 2, 1)
        self.store.rename("a", "旅行卡")
        self.store.save_plan("a", 0, 100, "2024-01-01", "2024-02-02", "once")
        self.store.calibrate_plan("a", 1, 99, today=today)
        before = self.store.cards(today)
        usage = self.store.usage("2024-01-01", "2024-02-02")
        alerts = self.store.alerts(today)
        self.assertEqual(len(alerts), 2)
        self.store.db.execute("ALTER TABLE sims DROP COLUMN archived")
        self.store.db.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.cards(today), before)

        self.store.set_archived("a", True)
        self.store.db.close()
        self.store = Store(self.path)
        self.assertEqual([c["iccid"] for c in self.store.cards(today, include_archived=False)], ["b"])
        self.assertEqual(self.store.alerts(today), [])
        self.assertEqual(self.store.usage("2024-01-01", "2024-02-02"), usage)
        self.store.set_archived("a", False)
        self.assertEqual(self.store.cards(today), before)
        self.store.set_archived("a", True)
        self.store.record([("a", "", "", "")], [])  # Unchanged ICCID alone restores the card.
        self.assertEqual(self.store.cards(today), before)
        self.assertEqual(self.store.alerts(today), alerts)

    def test_delete_card_is_atomic_and_scoped(self):
        today = date(2024, 2, 1)
        for plan_id, iccid in enumerate(("a", "b"), 1):
            self.store.save_plan(iccid, 0, 100, "2024-01-01", "2024-02-02", "once")
            self.store.calibrate_plan(iccid, plan_id, 99, today=today)
        self.store.set_archived("a", True)
        before = self.store.cards(today)
        usage = self.store.usage("2024-01-01", "2024-02-02")
        self.store.db.execute("""CREATE TRIGGER abort_delete BEFORE DELETE ON sims
                                 BEGIN SELECT RAISE(ABORT, 'test rollback'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "test rollback"):
            self.store.delete_card("a")
        self.assertEqual(self.store.cards(today), before)
        self.assertEqual(self.store.usage("2024-01-01", "2024-02-02"), usage)

        self.store.db.execute("DROP TRIGGER abort_delete")
        self.store.delete_card("a")
        self.assertEqual(self.store.cards(today), [before[1]])
        self.assertEqual(self.store.usage("2024-01-01", "2024-02-02")["total"], 510)
        self.assertEqual([r[0] for r in self.store.db.execute("SELECT plan_id FROM plan_calibrations")], [2])
        self.assertEqual(self.store.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        with self.assertRaisesRegex(ValueError, "未知的 ICCID"):
            self.store.delete_card("a")
        self.store.record([("a", "", "", "SIM")], [])
        self.assertEqual(self.store.cards(today)[0]["plans"], [])

    def test_plans_and_alerts(self):
        self.store.save_plan("a", 0, 101, "2024-01-31", "2024-03-02", "monthly")
        self.store.rename("a", "旅行卡")
        self.store.record([("a", "", "", "")], [])
        first = next(c for c in self.store.cards(date(2024, 2, 28)) if c["iccid"] == "a")
        self.assertEqual((first["name"], first["home"], first["current"]["remaining"]), ("旅行卡", "00101", 1))
        self.assertEqual(first["current"]["period_end"], "2024-02-28")
        self.assertEqual(len(self.store.alerts(date(2024, 2, 28))), 2)
        second = next(c for c in self.store.cards(date(2024, 2, 29)) if c["iccid"] == "a")
        self.assertEqual(second["current"]["remaining"], 101)
        self.assertEqual(second["current"]["period_end"], "2024-03-02")
        self.assertIn("已到期", self.store.alerts(date(2024, 3, 3))[0]["title"])
        self.assertEqual(self.store.alerts(date(2024, 3, 10)), [])
        with self.assertRaises(ValueError):
            self.store.save_plan("a", 0, 20, "2024-03-01", "2024-03-30", "once")
        self.store.save_plan("a", 1, 102, "2024-01-31", "2024-03-01", "monthly")
        self.store.save_plan("a", 0, 200, "2024-03-02", "2024-04-01", "once")
        cards = self.store.cards(date(2024, 3, 2))
        self.assertEqual(len(next(c for c in cards if c["iccid"] == "a")["plans"]), 2)

    def test_calendar_anchor_and_invalid_amounts(self):
        plan = dict(start="2023-12-31", end="2025-12-31", cycle="monthly")
        self.assertEqual(period(plan, date(2024, 3, 30)), (date(2024, 2, 29), date(2024, 3, 30)))
        self.assertEqual(period(plan, date(2024, 3, 31))[0], date(2024, 3, 31))
        for invalid in ("NaN", "Infinity", "-1", "10000000000000000000"):
            with self.assertRaises(ValueError):
                quota_bytes(invalid)
        self.assertEqual(quota_bytes("0.5"), 1 << 29)

    def test_decimal_units_and_existing_byte_quotas(self):
        for text, size in (("2", 2_000_000_000), ("2.5 GB", 2_500_000_000), ("1.5mb", 1_500_000),
                           ("2.05 KB", 2050), ("1.073741824 GB", 1 << 30)):
            self.assertEqual(parse_bytes(text), size)
        self.assertEqual(parse_bytes("0MB", allow_zero=True), 0)
        for text in ("0", "-1 MB", "1XB", "NaN", "1e100"):
            with self.assertRaises(ValueError):
                parse_bytes(text)
        for size, label in ((999, "999 B"), (1000, "1.00 KB"), (1_000_000, "1.00 MB"),
                            (1_000_000_000, "1.00 GB"), (1 << 30, "1.07 GB")):
            self.assertEqual(format_bytes(size), label)

    def test_calibration_tracks_new_usage_and_resets_next_cycle(self):
        today = date(2024, 2, 1)
        self.store.save_plan("a", 0, 100, "2024-01-31", "2024-04-30", "monthly")
        self.store.save_plan("b", 0, 1000, "2024-01-01", "2024-03-01", "once")
        before = self.store.usage("2024-01-01", "2024-04-30")
        for target in (140, 20, 20, 0):
            self.store.calibrate_plan("a", 1, target, "2024-01-31", today)
            a, b = self.store.cards(today)
            self.assertEqual((a["current"]["measured"], a["current"]["used"]), (100, target))
            self.assertEqual(a["current"]["remaining"], max(100-target, 0))
            self.assertEqual(b["current"]["used"], 510)
            self.assertEqual(bool(self.store.alerts(today)), target >= 90)
            self.assertEqual(self.store.usage("2024-01-01", "2024-04-30"), before)
        self.store.record([], [("a", "unknown", "2024-02-02", 5, 10)])
        self.store.db.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.cards(date(2024, 2, 2))[0]["current"]["used"], 15)
        self.assertEqual(self.store.cards(date(2024, 2, 29))[0]["current"]["used"], 0)
        for iccid, target, when in (("b", 10, today), ("a", -1, today), ("a", 20, date(2024, 2, 29)),
                                    ("a", 20, date(2024, 5, 1))):
            with self.assertRaises(ValueError):
                self.store.calibrate_plan(iccid, 1, target, "2024-01-31", when)
        self.store.delete_plan("a", 1)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM plan_calibrations").fetchone()[0], 0)

    def test_delete_removes_only_selected_plan(self):
        today = date(2024, 2, 1)
        self.store.rename("a", "旅行卡")
        self.store.save_plan("a", 0, 100, "2024-01-01", "2024-01-31", "once")
        self.store.save_plan("a", 0, 20, "2024-02-01", "2024-02-02", "once")
        self.store.save_plan("b", 0, 500, "2024-02-01", "2024-02-29", "monthly")
        before = {c["iccid"]: c for c in self.store.cards(today)}
        target = before["a"]["current"]["id"]
        usage = self.store.db.execute("SELECT * FROM usage ORDER BY iccid,operator,day").fetchall()

        with self.assertRaisesRegex(ValueError, "未找到该套餐"):
            self.store.delete_plan("b", target)
        self.store.delete_plan("a", target)
        with self.assertRaisesRegex(ValueError, "未找到该套餐"):
            self.store.delete_plan("a", target)

        self.store.db.close()
        self.store = Store(self.path)
        expected = dict(before["a"], current=None,
                        plans=[p for p in before["a"]["plans"] if p["id"] != target])
        after = {c["iccid"]: c for c in self.store.cards(today)}
        self.assertEqual(after, {"a": expected, "b": before["b"]})
        self.assertEqual(self.store.db.execute("SELECT * FROM usage ORDER BY iccid,operator,day").fetchall(), usage)
        self.assertFalse(any(a["key"].startswith(f"{target}/") for a in self.store.alerts(today)))

    def test_delete_with_existing_database_and_stale_id(self):
        self.store.db.executescript("""
            DROP TABLE plans;
            CREATE TABLE plans (
                id INTEGER PRIMARY KEY, iccid TEXT NOT NULL REFERENCES sims,
                quota INTEGER NOT NULL CHECK(quota > 0),
                start TEXT NOT NULL, end TEXT NOT NULL, cycle TEXT NOT NULL);
            INSERT INTO plans VALUES(42, 'a', 100, '2024-02-01', '2024-02-29', 'once');
        """)
        before = self.store.cards(date(2024, 2, 1))
        self.store.db.execute("DROP TABLE plan_calibrations")  # Schema shipped before calibration.
        self.store.db.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.cards(date(2024, 2, 1)), before)
        self.store.delete_plan("a", 42)
        self.store.save_plan("a", 0, 100, "2024-02-01", "2024-02-29", "once")
        with self.assertRaisesRegex(ValueError, "未找到该套餐"):
            self.store.delete_plan("a", 42)
        self.assertGreater(self.store.cards(date(2024, 2, 1))[0]["current"]["id"], 42)
