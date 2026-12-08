from datetime import date

from gi.repository import Adw, Gtk

from ..api import request
from ..plans import dates, format_bytes
from .widgets import DateRow, MeterRow, Stat, combo, group, remove_rows, replace_choices, stats


class Usage:
    PAGE_SIZE = 12
    PRESETS = ("本月", "今天", "今年", "自定义")

    def __init__(self, win):
        self.win = win
        self.sims, self.cards, self.operators = [""], [], [""]
        self.serial = self.offset = 0
        self.rows, self.shown = [], []
        self.quiet = False
        self.page = Adw.PreferencesPage()
        self.widget = self.page

        filters = group(self.page, "筛选")
        self.sim = combo(filters, "SIM 卡", ["全部 SIM"])
        self.operator = combo(filters, "接入运营商", ["全部运营商"])
        self.preset = combo(filters, "时间范围", self.PRESETS)
        today = date.today()
        self.start = DateRow("开始日期", today.replace(day=1), lambda _: self.load())
        self.end = DateRow("结束日期", today, lambda _: self.load())
        for item in (self.start, self.end):
            filters.add(item)
        self.group = combo(filters, "图表粒度", ["按日", "按月"])
        self.set_dates()
        self.sim.connect("notify::selected", self.sim_changed)
        for widget in (self.operator, self.group):
            widget.connect("notify::selected", lambda *_: self.load())
        self.preset.connect("notify::selected", lambda *_: (self.set_dates(), self.load()))

        self.summary = group(self.page, "汇总")
        self.total, self.rx, self.tx = Stat("合计"), Stat("↓  下载"), Stat("↑  上传")
        self.summary.add(stats(self.total, self.rx, self.tx))

        self.results = group(self.page, "历史用量")
        pager = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self.prev = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="上一页")
        self.next = Gtk.Button(icon_name="go-next-symbolic", tooltip_text="下一页")
        self.position = Gtk.Label()
        self.position.add_css_class("dim-label")
        self.position.add_css_class("numeric")
        for child in (self.prev, self.position, self.next):
            child.add_css_class("flat")
            pager.append(child)
        self.pager = pager
        self.results.set_header_suffix(pager)
        self.prev.connect("clicked", lambda *_: self.show(self.offset-self.PAGE_SIZE))
        self.next.connect("clicked", lambda *_: self.show(self.offset+self.PAGE_SIZE))
        self.empty = Adw.StatusPage(icon_name="network-transmit-receive-symbolic",
                                    title="此范围内没有流量记录")
        self.empty.add_css_class("compact")
        self.results.add(self.empty)

    def set_cards(self, cards):
        """Refresh choices without querying; the caller decides when to load."""
        self.quiet = True
        try:
            self.cards = cards
            selected = self.sim.get_selected()
            previous = self.sims[selected] if selected < len(self.sims) else ""
            self.sims = [""] + [c["iccid"] for c in cards]
            replace_choices(self.sim, ["全部 SIM"] + [c["name"] or c["iccid"] for c in cards])
            self.sim.set_selected(self.sims.index(previous) if previous in self.sims else 0)
            self.set_operators()
        finally:
            self.quiet = False

    def sim_changed(self, *_):
        quiet, self.quiet = self.quiet, True
        try:
            self.set_operators()
        finally:
            self.quiet = quiet
        self.load()

    def set_operators(self):
        idx = self.sim.get_selected()
        sim = self.sims[idx] if idx < len(self.sims) else ""
        idx = self.operator.get_selected()
        prev = self.operators[idx] if idx < len(self.operators) else ""
        self.operators = [""] + sorted({op for c in self.cards if not sim or c["iccid"] == sim
                                        for op in c["operators"]})
        replace_choices(self.operator, ["全部运营商"] + [
            "未知运营商" if op == "unknown" else op for op in self.operators[1:]])
        self.operator.set_selected(self.operators.index(prev) if prev in self.operators else 0)

    def set_dates(self):
        today = date.today()
        idx = self.preset.get_selected()
        if idx < 3:
            self.start.set((today.replace(day=1), today, today.replace(month=1, day=1))[idx])
            self.end.set(today)
        self.start.set_visible(idx == 3)
        self.end.set_visible(idx == 3)

    def load(self):
        if self.quiet:
            return
        self.set_dates()
        start, end = self.start.value.isoformat(), self.end.value.isoformat()
        try:
            dates(start, end)
        except ValueError as error:
            self.win.message(str(error))
            return
        args = (start, end, self.sims[self.sim.get_selected()],
                self.operators[self.operator.get_selected()], ("day", "month")[self.group.get_selected()])
        self.serial += 1
        serial = self.serial

        def received(data):
            if serial != self.serial:
                return
            self.rows = data["rows"][::-1]
            self.peak = max((r["rx"]+r["tx"] for r in self.rows), default=1) or 1
            self.summary.set_title(f"{start} — {end}")
            self.total.set(format_bytes(data["total"]))
            self.rx.set(format_bytes(data["rx"]))
            self.tx.set(format_bytes(data["tx"]))
            self.show(0)

        self.win.submit(lambda: request("Usage", *args), received)

    def show(self, offset):
        self.offset = offset
        remove_rows(self.results, self.shown)
        self.empty.set_visible(not self.rows)
        for r in self.rows[offset:offset+self.PAGE_SIZE]:
            total = r["rx"] + r["tx"]
            item = MeterRow()
            item.set(r["bucket"], format_bytes(total),
                     f"↓ {format_bytes(r['rx'])}    ↑ {format_bytes(r['tx'])}", total / self.peak)
            self.results.add(item)
            self.shown.append(item)
        pages = (len(self.rows)+self.PAGE_SIZE-1) // self.PAGE_SIZE
        self.pager.set_visible(pages > 1)
        self.position.set_label(f"{offset//self.PAGE_SIZE+1} / {pages}")
        self.prev.set_sensitive(offset > 0)
        self.next.set_sensitive(offset + self.PAGE_SIZE < len(self.rows))
