"""SQLite repository, owned by the system collector."""
import sqlite3
from datetime import date

from .plans import dates, format_bytes, period


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS sims (
                iccid TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
                home TEXT NOT NULL, provider TEXT NOT NULL, kind TEXT NOT NULL,
                archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1))
            );
            CREATE TABLE IF NOT EXISTS usage (
                iccid TEXT NOT NULL REFERENCES sims, operator TEXT NOT NULL,
                day TEXT NOT NULL, rx INTEGER NOT NULL, tx INTEGER NOT NULL,
                PRIMARY KEY (iccid, operator, day)
            ) WITHOUT ROWID;
            CREATE INDEX IF NOT EXISTS usage_day ON usage(day);
        """)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if "archived" not in {row["name"] for row in self.db.execute("PRAGMA table_info(sims)")}:
                self.db.execute("""ALTER TABLE sims ADD COLUMN archived INTEGER NOT NULL
                                   DEFAULT 0 CHECK(archived IN (0,1))""")
            # A delayed delete or edit must never target a new plan that reused an ID.
            table = self.db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='plans'").fetchone()
            migrate = table is not None and "AUTOINCREMENT" not in table["sql"].upper()
            if migrate:
                self.db.execute("ALTER TABLE plans RENAME TO plans_legacy")
            self.db.execute("""CREATE TABLE IF NOT EXISTS plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT, iccid TEXT NOT NULL REFERENCES sims,
                quota INTEGER NOT NULL CHECK(quota > 0),
                start TEXT NOT NULL, end TEXT NOT NULL, cycle TEXT NOT NULL
            )""")
            if migrate:
                self.db.execute("""INSERT INTO plans(id, iccid, quota, start, end, cycle)
                                   SELECT id, iccid, quota, start, end, cycle FROM plans_legacy""")
                self.db.execute("DROP TABLE plans_legacy")
            self.db.execute("""CREATE TABLE IF NOT EXISTS plan_calibrations (
                plan_id INTEGER PRIMARY KEY REFERENCES plans(id) ON DELETE CASCADE,
                period_start TEXT NOT NULL, offset_bytes INTEGER NOT NULL
            )""")

    def record(self, cards, deltas):
        with self.db:
            self.db.executemany("""
                INSERT INTO sims(iccid, home, provider, kind) VALUES(?, ?, ?, ?)
                ON CONFLICT(iccid) DO UPDATE SET
                    home=coalesce(nullif(excluded.home,''),sims.home),
                    provider=coalesce(nullif(excluded.provider,''),sims.provider),
                    kind=coalesce(nullif(excluded.kind,''),sims.kind), archived=0
                WHERE sims.archived=1 OR (excluded.home != '' AND sims.home != excluded.home)
                   OR (excluded.provider != '' AND sims.provider != excluded.provider)
                   OR (excluded.kind != '' AND sims.kind != excluded.kind)
            """, cards)
            self.db.executemany("""
                INSERT INTO usage VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(iccid,operator,day) DO UPDATE SET
                    rx=rx+excluded.rx, tx=tx+excluded.tx
            """, deltas)

    def require_card(self, iccid):
        if not self.db.execute("SELECT 1 FROM sims WHERE iccid=?", (iccid,)).fetchone():
            raise ValueError("未知的 ICCID")

    def rename(self, iccid, name):
        self.require_card(iccid)
        if len(name) > 100:
            raise ValueError("名称最多 100 个字符")
        with self.db:
            self.db.execute("UPDATE sims SET name=? WHERE iccid=?", (name.strip(), iccid))

    def set_archived(self, iccid, archived):
        with self.db:
            if not self.db.execute("UPDATE sims SET archived=? WHERE iccid=?", (archived, iccid)).rowcount:
                raise ValueError("未知的 ICCID")

    def delete_card(self, iccid):
        with self.db:
            self.db.execute("DELETE FROM usage WHERE iccid=?", (iccid,))
            # Deleting plans also deletes their calibrations via the foreign key.
            self.db.execute("DELETE FROM plans WHERE iccid=?", (iccid,))
            if not self.db.execute("DELETE FROM sims WHERE iccid=?", (iccid,)).rowcount:
                raise ValueError("未知的 ICCID")

    def save_plan(self, iccid, plan_id, quota, start, end, cycle):
        self.require_card(iccid)
        first, last = dates(start, end)
        start, end = first.isoformat(), last.isoformat()
        if quota < 1 or cycle not in ("once", "monthly"):
            raise ValueError("请选择有效的额度和重置周期")
        with self.db:
            if self.db.execute("""
                SELECT 1 FROM plans WHERE iccid=? AND id!=? AND start<=? AND end>=?
            """, (iccid, plan_id, end, start)).fetchone():
                raise ValueError("有效期与已有套餐重叠，请先调整原套餐的结束日期")
            if plan_id == 0:
                self.db.execute("INSERT INTO plans(iccid,quota,start,end,cycle) VALUES(?,?,?,?,?)",
                                (iccid, quota, start, end, cycle))
            elif not self.db.execute("""
                UPDATE plans SET quota=?,start=?,end=?,cycle=? WHERE iccid=? AND id=?
            """, (quota, start, end, cycle, iccid, plan_id)).rowcount:
                raise ValueError("未找到该套餐")

    def delete_plan(self, iccid, plan_id):
        self.require_card(iccid)
        with self.db:
            deleted = self.db.execute("DELETE FROM plans WHERE iccid=? AND id=?", (iccid, plan_id))
            if not deleted.rowcount:
                raise ValueError("未找到该套餐")

    def measured_usage(self, iccid, start, end):
        return self.db.execute("""
            SELECT coalesce(sum(rx+tx),0) FROM usage WHERE iccid=? AND day BETWEEN ? AND ?
        """, (iccid, start, end)).fetchone()[0]

    def calibrate_plan(self, iccid, plan_id, used, expected_start="", today=None):
        if not 0 <= used <= 2**63 - 1:
            raise ValueError("已用流量必须是有效的非负字节数")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            plan = self.db.execute("SELECT * FROM plans WHERE iccid=? AND id=?", (iccid, plan_id)).fetchone()
            if plan is None:
                raise ValueError("未找到该套餐")
            window = period(plan, today or date.today())
            if window is None:
                raise ValueError("只能校准当前生效的套餐")
            start, end = (d.isoformat() for d in window)
            if expected_start and expected_start != start:
                raise ValueError("套餐周期已变更，请刷新后重新校准")
            offset = used - self.measured_usage(iccid, start, end)
            self.db.execute("""
                INSERT INTO plan_calibrations(plan_id, period_start, offset_bytes) VALUES(?,?,?)
                ON CONFLICT(plan_id) DO UPDATE SET period_start=excluded.period_start,
                                                   offset_bytes=excluded.offset_bytes
            """, (plan_id, start, offset))

    def usage(self, start, end, iccid="", operator="", group="day"):
        first, last = dates(start, end)
        if group not in ("day", "month"):
            raise ValueError("统计单位应为 day 或 month")
        conditions = ["day BETWEEN ? AND ?"]
        args = [first.isoformat(), last.isoformat()]
        for column, value in (("iccid", iccid), ("operator", operator)):
            if value:
                conditions.append(column + "=?")
                args.append(value)
        width = 10 if group == "day" else 7
        rows = [dict(row) for row in self.db.execute(f"""
            SELECT substr(day,1,{width}) AS bucket, sum(rx) AS rx, sum(tx) AS tx
            FROM usage WHERE {' AND '.join(conditions)} GROUP BY bucket ORDER BY bucket
        """, args)]
        rx, tx = sum(r["rx"] for r in rows), sum(r["tx"] for r in rows)
        return dict(rows=rows, rx=rx, tx=tx, total=rx+tx)

    def cards(self, today=None, *, include_archived=True):
        today = today or date.today()
        result = []
        for row in self.db.execute("SELECT * FROM sims WHERE archived=0 OR ? ORDER BY name,iccid", (include_archived,)):
            card = dict(row)
            card["archived"] = bool(card["archived"])
            iccid = card["iccid"]
            card["operators"] = [r[0] for r in self.db.execute(
                "SELECT DISTINCT operator FROM usage WHERE iccid=? ORDER BY operator", (iccid,))]
            card["plans"] = [dict(p) for p in self.db.execute(
                "SELECT * FROM plans WHERE iccid=? ORDER BY start DESC", (iccid,))]
            card["current"] = None
            for plan in card["plans"]:
                window = period(plan, today)
                if window:
                    start, end = (d.isoformat() for d in window)
                    measured = self.measured_usage(iccid, start, end)
                    calibration = self.db.execute("""
                        SELECT offset_bytes FROM plan_calibrations WHERE plan_id=? AND period_start=?
                    """, (plan["id"], start)).fetchone()
                    used = max(0, measured + (calibration[0] if calibration else 0))
                    card["current"] = dict(plan, period_start=start, period_end=end,
                                           measured=measured, used=used, remaining=max(0, plan["quota"]-used))
                    break
            result.append(card)
        return result

    def alerts(self, today=None):
        today = today or date.today()
        alerts = []
        for card in self.cards(today, include_archived=False):
            label = card["name"] or f"SIM ····{card['iccid'][-4:]}"
            p = card["current"]
            if p and p["remaining"] * 10 <= p["quota"]:
                alerts.append(dict(key=f"{p['id']}/{p['period_start']}/low",
                                   title=f"{label} 流量不足",
                                   body=f"本周期剩余 {format_bytes(p['remaining'])}"))
            for plan in card["plans"]:
                days = (date.fromisoformat(plan["end"]) - today).days
                if date.fromisoformat(plan["start"]) > today or not -1 <= days <= 3:
                    continue
                state = "expired" if days < 0 else "expiring"
                alerts.append(dict(key=f"{plan['id']}/{plan['end']}/{state}",
                                   title=f"{label} 套餐已到期" if days < 0 else f"{label} 套餐即将到期",
                                   body=f"有效期至 {plan['end']}（含当天）"))
        return alerts
