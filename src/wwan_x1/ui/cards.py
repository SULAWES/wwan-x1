from datetime import date
from decimal import Decimal

from gi.repository import Adw, Gio, Gtk

from ..api import request
from ..plans import dates, format_bytes, parse_bytes
from .widgets import DateRow, MeterRow, group, icon_button, row


class Cards:
    def __init__(self, win):
        self.win = win
        self.records = []
        self.groups = []
        self.page = Adw.PreferencesPage()
        self.widget = self.page
        switcher = group(self.page)
        self.view = Adw.ToggleGroup(halign=Gtk.Align.CENTER)
        self.active = Adw.Toggle(name="active", label="使用中")
        self.archived = Adw.Toggle(name="archived", label="已归档")
        self.view.add(self.active)
        self.view.add(self.archived)
        self.view.connect("notify::active-name", lambda *_: self.show_cards())
        switcher.add(self.view)
        self.empty = Adw.StatusPage(icon_name="auth-sim-symbolic")
        self.empty_group = group(self.page)
        self.empty_group.add(self.empty)

    # Dialogs -----------------------------------------------------------

    def dialog(self, title, heading, build, submit):
        """A form dialog with Cancel/Save; ``submit`` returns request args."""
        dialog = Adw.Dialog(title=title, content_width=440)
        toolbar = Adw.ToolbarView()
        bar = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        cancel = Gtk.Button(label="取消")
        cancel.connect("clicked", lambda *_: dialog.close())
        bar.pack_start(cancel)
        save = Gtk.Button(label="保存")
        save.add_css_class("suggested-action")
        bar.pack_end(save)
        toolbar.add_top_bar(bar)
        banner = Adw.Banner()
        toolbar.add_top_bar(banner)
        page = Adw.PreferencesPage()
        fields = group(page, heading)
        build(fields)
        toolbar.set_content(page)
        dialog.set_child(toolbar)
        dialog.set_default_widget(save)

        def failed(message):
            save.set_sensitive(True)
            banner.set_title(message)
            banner.set_revealed(True)

        def saved(_):
            dialog.close()
            self.win.message("已保存")
            self.win.reload_cards()

        def run(*_):
            if not save.get_sensitive():
                return
            try:
                args = submit()
            except ValueError as exc:
                failed(str(exc))
                return
            banner.set_revealed(False)
            save.set_sensitive(False)
            self.win.submit(lambda: request(*args), saved, on_error=failed)

        save.connect("clicked", run)
        dialog.present(self.win)
        return run

    @staticmethod
    def entry(fields, title, value, activate):
        e = Adw.EntryRow(title=title, text=value)
        e.connect("entry-activated", lambda *_: activate[0]())
        fields.add(e)
        return e

    def edit_plan(self, card, plan=None):
        rows = {}
        submit_ref = [None]

        def build(fields):
            rows["amount"] = self.entry(fields, "每周期额度（GB / MB / KB）",
                                        f"{Decimal(plan['quota']) / 10**9:f} GB" if plan else "", submit_ref)
            rows["start"] = DateRow("有效期开始", date.fromisoformat(plan["start"]) if plan else date.today())
            rows["end"] = DateRow("有效期结束（含当天）", date.fromisoformat(plan["end"]) if plan else None)
            fields.add(rows["start"])
            fields.add(rows["end"])
            rows["cycle"] = Adw.ComboRow(title="额度周期", model=Gtk.StringList.new(["不重置", "每月按起始日重置"]))
            rows["cycle"].set_selected(int(bool(plan and plan["cycle"] == "monthly")))
            fields.add(rows["cycle"])

        def submit():
            start, end = rows["start"].value, rows["end"].value
            if end is None:
                raise ValueError("请选择有效期结束日期")
            dates(start.isoformat(), end.isoformat())
            return ("SavePlan", card["iccid"], plan["id"] if plan else 0,
                    parse_bytes(rows["amount"].get_text()), start.isoformat(), end.isoformat(),
                    ("once", "monthly")[rows["cycle"].get_selected()])

        submit_ref[0] = self.dialog("编辑套餐" if plan else "添加套餐", card["name"] or card["iccid"],
                                    build, submit)

    def calibrate(self, card, plan):
        rows = {}
        submit_ref = [None]

        def build(fields):
            fields.set_description(f"{plan['period_start']} — {plan['period_end']}\n"
                                   f"本机计量 {format_bytes(plan['measured'])} · 套餐已用 {format_bytes(plan['used'])}")
            rows["amount"] = self.entry(fields, "运营商显示的本周期已用流量（GB / MB / KB）", "", submit_ref)

        def submit():
            return ("CalibratePlan", card["iccid"], plan["id"],
                    parse_bytes(rows["amount"].get_text(), allow_zero=True), plan["period_start"])

        submit_ref[0] = self.dialog("校准本周期用量", card["name"] or card["iccid"], build, submit)

    def confirm(self, heading, body, action, call, done_message):
        dialog = Adw.AlertDialog.new(heading, body)
        dialog.add_response("cancel", "取消")
        dialog.add_response("delete", action)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def respond(_, response):
            if response == "delete":
                self.win.submit(lambda: request(*call), lambda _: self.win.reload_cards(),
                                on_success=done_message)

        dialog.connect("response", respond)
        dialog.present(self.win)

    def confirm_delete(self, card, plan):
        label = card["name"] or card["iccid"]
        self.confirm(f"删除套餐 #{plan['id']}？",
                     f"{label} · {plan['start']} — {plan['end']}\n删除后仍可查询这段时间的流量。",
                     "删除套餐", ("DeletePlan", card["iccid"], plan["id"]), "已删除套餐")

    def confirm_delete_card(self, card):
        self.confirm("删除这张 SIM 卡的本地记录？",
                     f"ICCID {card['iccid']}\n将永久删除这张卡在 wwan-x1 中的资料、套餐、用量校准及全部历史流量。"
                     "实体 SIM 卡和 eSIM Profile 均不受影响。",
                     "删除本地记录", ("DeleteCard", card["iccid"], True), "已删除本地记录")

    def rename(self, card, entry):
        name = entry.get_text()
        if name == card["name"]:
            return
        self.win.submit(lambda: request("Rename", card["iccid"], name),
                        lambda _: self.win.reload_cards(), on_success="已保存名称",
                        on_error=lambda msg: (self.win.message(msg), entry.set_text(card["name"])))

    # Card list ---------------------------------------------------------

    def card_menu(self, card):
        iccid = card["iccid"]
        menu = Gio.Menu()
        actions = Gio.SimpleActionGroup()
        button = Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=menu,
                                tooltip_text="管理 SIM 卡", valign=Gtk.Align.CENTER)
        button.add_css_class("flat")
        button.insert_action_group("card", actions)

        def add(section, name, label, enabled, callback):
            action = Gio.SimpleAction.new(name, None)
            action.set_enabled(enabled)
            action.connect("activate", lambda *_: callback())
            actions.add_action(action)
            section.append(label, "card." + name)

        def change(method, message):
            self.win.submit(lambda: request(method, iccid), lambda _: self.win.reload_cards(), on_success=message)

        usage, manage = Gio.Menu(), Gio.Menu()
        menu.append_section(None, usage)
        menu.append_section(None, manage)
        add(usage, "calibrate", "校准本周期用量…", bool(card["current"]),
            lambda: self.calibrate(card, card["current"]))
        if card["archived"]:
            add(manage, "restore", "恢复 SIM 卡", True, lambda: change("RestoreCard", "已恢复 SIM 卡"))
        else:
            add(manage, "archive", "归档 SIM 卡", not card["recognized"],
                lambda: change("ArchiveCard", "已归档 SIM 卡"))
        add(manage, "delete", "删除本地记录…", not card["recognized"], lambda: self.confirm_delete_card(card))
        return button

    def update(self, cards, *, presence_only=False):
        # Leave an open menu in place when only the current plan's byte count changes.
        if presence_only:
            def presence(records):
                return [(c["iccid"], c["archived"], c["recognized"]) for c in records]
            if presence(cards) == presence(self.records):
                return
        self.records = cards
        self.show_cards()

    def show_cards(self):
        for item in self.groups:
            self.page.remove(item)
        self.groups.clear()
        counts = [sum(c["archived"] == flag for c in self.records) for flag in (False, True)]
        self.active.set_label(f"使用中 ({counts[0]})" if counts[0] else "使用中")
        self.archived.set_label(f"已归档 ({counts[1]})" if counts[1] else "已归档")
        archived = self.view.get_active_name() == "archived"
        cards = [card for card in self.records if card["archived"] == archived]
        self.empty.set_title("暂无已归档的 SIM 卡" if archived else "暂无使用中的 SIM 卡")
        self.empty_group.set_visible(not cards)
        for card in cards:
            self.groups.append(self.card_group(card))

    def card_group(self, card):
        details = (card["kind"], card["iccid"], card["home"], "采集器已识别" if card["recognized"] else "")
        item = Adw.PreferencesGroup(title=card["name"] or card["provider"] or "SIM",
                                    description=" · ".join(filter(None, details)))
        item.set_header_suffix(self.card_menu(card))
        self.page.add(item)

        name = Adw.EntryRow(title="自定义名称", text=card["name"], show_apply_button=True)
        name.connect("apply", lambda e, c=card: self.rename(c, e))
        item.add(name)

        current = card["current"]
        if current:
            meter = MeterRow(warn_at=0.9)
            meter.set(f"已用 {format_bytes(current['used'])} / {format_bytes(current['quota'])}",
                      f"剩余 {format_bytes(current['remaining'])}",
                      f"本周期 {current['period_start']} — {current['period_end']}",
                      current["used"] / current["quota"] if current["quota"] else 1)
            item.add(meter)
        else:
            empty = row(item, "暂无生效套餐")
            empty.add_css_class("dim-label")

        for p in card["plans"]:
            cycle = "每月重置" if p["cycle"] == "monthly" else "一次性"
            badge = "生效中 · " if current and current["id"] == p["id"] else ""
            plan = row(item, f"{p['start']} — {p['end']}")
            plan.set_subtitle(f"{badge}{format_bytes(p['quota'])} · {cycle} · #{p['id']}")
            edit = icon_button("document-edit-symbolic", "编辑套餐", lambda c=card, p=p: self.edit_plan(c, p))
            plan.add_suffix(edit)
            plan.add_suffix(icon_button("user-trash-symbolic", "删除套餐",
                                        lambda c=card, p=p: self.confirm_delete(c, p)))
            plan.set_activatable_widget(edit)

        add = Adw.ButtonRow(title="添加套餐", start_icon_name="list-add-symbolic")
        add.connect("activated", lambda *_, c=card: self.edit_plan(c))
        item.add(add)
        return item
