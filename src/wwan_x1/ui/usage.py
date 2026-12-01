from datetime import date

from gi.repository import Adw, Gtk

from ..api import request
from ..plans import dates, format_bytes
from .widgets import choices, clear, column, page, replace_choices, row


class Usage:
    PAGE_SIZE = 12

    def __init__(self, win):
        self.win = win
        self.sims, self.cards, self.operators = [""], [], [""]
        self.serial = self.offset = 0
        self.rows = []
        body = column(18)
        filters = Adw.PreferencesGroup(title="流量筛选")
        body.append(filters)
        self.sim, self.operator = choices(["全部 SIM"]), choices(["全部运营商"])
        self.preset = choices(["本月", "今天", "今年", "自定义"])
        self.group = choices(["按日", "按月"])
        for title, widget in (("SIM 卡", self.sim), ("接入运营商", self.operator),
                              ("时间范围", self.preset), ("图表粒度", self.group)):
            widget.set_valign(Gtk.Align.CENTER)
            row(filters, title).add_suffix(widget)
        self.start = Adw.EntryRow(title="开始日期（YYYY-MM-DD）")
        self.end = Adw.EntryRow(title="结束日期（YYYY-MM-DD）")
        for widget in (self.start, self.end):
            filters.add(widget)
        self.preset.connect("notify::selected", self.set_dates)
        self.set_dates()
        self.sim.connect("notify::selected", self.set_operators)
        apply = Gtk.Button(label="查询", halign=Gtk.Align.END)
        apply.add_css_class("suggested-action")
        apply.connect("clicked", lambda *_: self.load())
        body.append(apply)
        self.results = Adw.PreferencesGroup(title="历史用量")
        self.chart = column(12)
        self.results.add(self.chart)
        body.append(self.results)
        pager = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        self.prev = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="上一页")
        self.next = Gtk.Button(icon_name="go-next-symbolic", tooltip_text="下一页")
        self.position = Gtk.Label()
        for child in (self.prev, self.position, self.next):
            pager.append(child)
        self.pager = pager
        body.append(pager)
        self.prev.connect("clicked", lambda *_: self.show(self.offset-self.PAGE_SIZE))
        self.next.connect("clicked", lambda *_: self.show(self.offset+self.PAGE_SIZE))
        self.widget = page(body)

    def set_cards(self, cards):
        self.cards = cards
        selected = self.sim.get_selected()
        previous = self.sims[selected] if selected < len(self.sims) else ""
        self.sims = [""] + [c["iccid"] for c in cards]
        replace_choices(self.sim, ["全部 SIM"] + [c["name"] or c["iccid"] for c in cards])
        self.sim.set_selected(self.sims.index(previous) if previous in self.sims else 0)
        self.set_operators()

    def set_operators(self, *_):
        idx = self.sim.get_selected()
        sim = self.sims[idx] if idx < len(self.sims) else ""
        idx = self.operator.get_selected()
        prev = self.operators[idx] if idx < len(self.operators) else ""
        self.operators = [""] + sorted({op for c in self.cards if not sim or c["iccid"] == sim
                                        for op in c["operators"]})
        replace_choices(self.operator, ["全部运营商"] + [
            "未知运营商" if op == "unknown" else op for op in self.operators[1:]])
        self.operator.set_selected(self.operators.index(prev) if prev in self.operators else 0)

    def set_dates(self, *_):
        today = date.today()
        idx = self.preset.get_selected()
        if idx < 3:
            first = (today.replace(day=1), today, today.replace(month=1, day=1))[idx]
            self.start.set_text(first.isoformat())
            self.end.set_text(today.isoformat())
        self.start.set_visible(idx == 3)
        self.end.set_visible(idx == 3)

    def load(self):
        self.set_dates()
        start, end = self.start.get_text(), self.end.get_text()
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
            self.results.set_description(f"{start} — {end}\n合计 {format_bytes(data['total'])}   "
                                         f"↓ {format_bytes(data['rx'])}   ↑ {format_bytes(data['tx'])}")
            self.show(0)

        self.win.submit(lambda: request("Usage", *args), received)

    def show(self, offset):
        self.offset = offset
        clear(self.chart)
        if not self.rows:
            self.chart.append(Adw.StatusPage(icon_name="view-statistics-symbolic",
                                             title="此范围内没有流量记录"))
        peak = max((r["rx"]+r["tx"] for r in self.rows), default=1)
        for r in self.rows[offset:offset+self.PAGE_SIZE]:
            total = r["rx"] + r["tx"]
            box = column(3)
            title = Gtk.Label(label=f"{r['bucket']}     {format_bytes(total)}", xalign=0)
            box.append(title)
            box.append(Gtk.ProgressBar(fraction=total/max(peak, 1)))
            numbers = Gtk.Label(label=f"↓ {format_bytes(r['rx'])}    ↑ {format_bytes(r['tx'])}", xalign=0)
            numbers.add_css_class("dim-label")
            box.append(numbers)
            self.chart.append(box)
        self.pager.set_visible(len(self.rows) > self.PAGE_SIZE)
        self.position.set_label(f"{offset//self.PAGE_SIZE+1} / {(len(self.rows)+self.PAGE_SIZE-1)//self.PAGE_SIZE}")
        self.prev.set_sensitive(offset > 0)
        self.next.set_sensitive(offset + self.PAGE_SIZE < len(self.rows))
