from gi.repository import Adw, Gtk

from ..display import network_fields, plan_text, rate
from ..hardware import set_mode
from ..radio import MODE_LABELS
from .widgets import choices, column, page, replace_choices, row


class Overview:
    def __init__(self, win):
        self.win = win
        self.modems = []
        body = column(18)
        self.selector = choices([])
        body.append(self.selector)
        self.blank = Adw.StatusPage(icon_name="network-cellular-offline-symbolic",
                                    title="未检测到移动宽带基带")
        body.append(self.blank)
        self.content = column(18)
        body.append(self.content)
        self.header = Gtk.Label(xalign=0, wrap=True)
        self.header.add_css_class("title-1")
        self.content.append(self.header)
        rates = Gtk.Box(spacing=12, homogeneous=True)
        self.rate_labels = []
        for label in ("↓  下载", "↑  上传"):
            tile = column(4)
            tile.add_css_class("card")
            heading = Gtk.Label(label=label, margin_top=14)
            heading.add_css_class("dim-label")
            tile.append(heading)
            value = Gtk.Label(margin_bottom=14)
            value.add_css_class("title-2")
            tile.append(value)
            rates.append(tile)
            self.rate_labels.append(value)
        self.content.append(rates)
        self.plan_group = Adw.PreferencesGroup(title="当前套餐")
        self.plan = row(self.plan_group, "尚未配置套餐")
        self.progress = Gtk.ProgressBar(margin_top=6)
        self.plan_group.add(self.progress)
        self.content.append(self.plan_group)
        self.network = Adw.PreferencesGroup(title="网络信息")
        self.content.append(self.network)
        self.fields = {}
        self.menu = Gtk.MenuButton(icon_name="emblem-system-symbolic", valign=Gtk.Align.CENTER,
                                   tooltip_text="切换网络模式")
        self.which_menu = None
        self.selector.connect("notify::selected", lambda *_: self.draw())
        self.widget = page(body)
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
        self.blank.set_visible(not paths)
        self.blank.set_title("采集服务暂不可用" if data["error"] else "未检测到移动宽带基带")
        self.blank.set_description(data["error"])
        self.selector.set_visible(len(paths) > 1)
        self.content.set_visible(bool(paths))
        self.draw()

    def draw(self):
        idx = self.selector.get_selected()
        if idx >= len(self.modems):
            return
        m = self.modems[idx]
        self.header.set_label(f"{m['model']} · {m['state']}")
        for label, key in zip(self.rate_labels, ("rx_rate", "tx_rate")):
            label.set_label(rate(m[key]))
        for title, value in network_fields(m).items():
            if title not in self.fields:
                self.fields[title] = row(self.network, title)
                if title == "当前模式":
                    self.fields[title].add_suffix(self.menu)
            self.fields[title].set_subtitle(value)
        menu_key = (m["path"], tuple(m["modes"]), m["mode"])
        if self.which_menu != menu_key:
            self.which_menu = menu_key
            pop = Gtk.Popover()
            box = column(4)
            for mode in m["modes"]:
                button = Gtk.Button(label=MODE_LABELS[mode], sensitive=mode != m["mode"])
                button.connect("clicked", self.change_mode, m["path"], mode, pop)
                box.append(button)
            pop.set_child(box)
            self.menu.set_popover(pop)
            self.menu.set_sensitive(bool(m["modes"]))
        p = m["plan"]
        self.progress.set_visible(bool(p))
        if p:
            self.plan.set_title(plan_text(p))
            self.plan.set_subtitle(f"本周期 {p['period_start']} — {p['period_end']} · 有效至 {p['end']}")
            self.progress.set_fraction(min(1, p["used"]/p["quota"]))
        else:
            self.plan.set_title("尚未配置套餐")
            self.plan.set_subtitle("可在「SIM 卡」中添加")

    def change_mode(self, button, path, mode, pop):
        pop.popdown()
        self.win.submit(lambda: set_mode(path, mode), lambda _: self.win.refresh(),
                        on_success="已设置网络模式")
