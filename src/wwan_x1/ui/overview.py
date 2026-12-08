from gi.repository import Adw, Gtk

from ..display import network_fields, plan_text, rate
from ..hardware import set_mode
from ..plans import format_bytes
from ..radio import MODE_LABELS
from .widgets import MeterRow, Stat, column, combo, group, replace_choices, row, stats

SECTIONS = (("SIM 与运营商", ("当前 SIM", "归属运营商", "接入运营商", "漫游")),
            ("连接", ("网络制式", "信号", "IPv4", "IPv6")))
SELECTABLE = {"当前 SIM", "IPv4", "IPv6"}


def signal_icon(quality):
    if quality is None:
        return "network-cellular-signal-none-symbolic"
    for limit, name in ((80, "excellent"), (55, "good"), (30, "ok"), (5, "weak")):
        if quality >= limit:
            return f"network-cellular-signal-{name}-symbolic"
    return "network-cellular-signal-none-symbolic"


class Overview:
    def __init__(self, win):
        self.win = win
        self.modems = []
        self.page = Adw.PreferencesPage()

        self.select_group = group(self.page)
        self.selector = combo(self.select_group, "基带")
        self.selector.connect("notify::selected", lambda *_: self.draw())

        hero = group(self.page)
        head = Gtk.Box(spacing=16, margin_bottom=12)
        self.icon = Gtk.Image(pixel_size=48, valign=Gtk.Align.CENTER)
        self.icon.add_css_class("hero-icon")
        head.append(self.icon)
        text = column(2)
        text.set_valign(Gtk.Align.CENTER)
        self.model = Gtk.Label(xalign=0, wrap=True)
        self.model.add_css_class("title-2")
        self.state = Gtk.Label(xalign=0, wrap=True)
        self.state.add_css_class("dim-label")
        text.append(self.model)
        text.append(self.state)
        head.append(text)
        hero.add(head)
        self.rx, self.tx = Stat("↓  下载"), Stat("↑  上传")
        hero.add(stats(self.rx, self.tx))

        plan_group = group(self.page, "当前套餐")
        self.plan = MeterRow(warn_at=0.9)
        plan_group.add(self.plan)

        self.fields = {}
        for title, keys in SECTIONS:
            section = group(self.page, title)
            for key in keys:
                self.fields[key] = row(section, key, prop=True)
                self.fields[key].set_subtitle_selectable(key in SELECTABLE)
            if title == "连接":
                self.mode = combo(section, "网络模式")
                self.mode.set_tooltip_text("切换网络模式")
                self.mode_handler = self.mode.connect("notify::selected", self.change_mode)
                self.mode_keys = []
                self.mode_state = None
                self.switching = False

        self.blank = Adw.StatusPage(icon_name="network-cellular-offline-symbolic",
                                    title="未检测到移动宽带基带")
        self.widget = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.widget.add_named(self.page, "modem")
        self.widget.add_named(self.blank, "blank")
        self.update({"modems": [], "error": ""})

    def update(self, data):
        old_paths = [m["path"] for m in self.modems]
        idx = self.selector.get_selected()
        selected = old_paths[idx] if idx < len(old_paths) else None
        self.modems = data["modems"]
        paths = [m["path"] for m in self.modems]
        if paths != old_paths:
            replace_choices(self.selector, [m["model"] for m in self.modems])
            if paths:
                self.selector.set_selected(paths.index(selected) if selected in paths else 0)
        self.blank.set_title("采集服务暂不可用" if data["error"] else "未检测到移动宽带基带")
        self.blank.set_description(data["error"])
        self.select_group.set_visible(len(paths) > 1)
        self.widget.set_visible_child_name("modem" if paths else "blank")
        self.draw()

    def draw(self):
        idx = self.selector.get_selected()
        if idx >= len(self.modems):
            return
        m = self.modems[idx]
        self.model.set_label(m["model"])
        self.state.set_label(" · ".join(filter(None, (m["state"], m["technology"]))))
        self.icon.set_from_icon_name(signal_icon(m["quality"]))
        self.rx.set(rate(m["rx_rate"]))
        self.tx.set(rate(m["tx_rate"]))
        for title, value in network_fields(m).items():
            if title in self.fields:
                self.fields[title].set_subtitle(value)
        self.draw_mode(m)
        p = m["plan"]
        if p:
            self.plan.set(f"已用 {format_bytes(p['used'])} / {format_bytes(p['quota'])}",
                          f"剩余 {format_bytes(p['remaining'])}",
                          f"本周期 {p['period_start']} — {p['period_end']} · 有效至 {p['end']}",
                          p["used"] / p["quota"] if p["quota"] else 1)
            self.plan.set_tooltip_text(plan_text(p))
        else:
            self.plan.set("尚未配置套餐", "", "可在「SIM 卡」页面添加", 0)
            self.plan.set_tooltip_text(None)

    def draw_mode(self, m):
        if self.switching:
            return
        state = (m["path"], tuple(m["modes"]), m["mode"])
        if state == self.mode_state:
            return
        self.mode_state = state
        keys = list(m["modes"])
        labels = [MODE_LABELS[k] for k in keys]
        if m["mode"] not in keys:
            # The modem is in a combination we do not offer; show it as-is.
            keys.insert(0, None)
            labels.insert(0, MODE_LABELS.get(m["mode"], m["mode_description"]))
        self.mode_keys = keys
        self.mode.handler_block(self.mode_handler)
        replace_choices(self.mode, labels)
        self.mode.set_selected(keys.index(m["mode"]) if m["mode"] in keys else 0)
        self.mode.handler_unblock(self.mode_handler)
        self.mode.set_sensitive(bool(m["modes"]))

    def change_mode(self, *_):
        idx = self.selector.get_selected()
        pick = self.mode.get_selected()
        if idx >= len(self.modems) or pick >= len(self.mode_keys):
            return
        m, mode = self.modems[idx], self.mode_keys[pick]
        if mode is None or mode == m["mode"]:
            return
        self.switching = True
        self.mode.set_sensitive(False)

        def finished(*_):
            self.switching = False
            self.mode_state = None  # resync with the modem, reverting on failure
            self.win.refresh()

        def failed(message):
            self.win.message(message)
            finished()

        self.win.submit(lambda: set_mode(m["path"], mode), finished,
                        on_error=failed, on_success="已设置网络模式")
