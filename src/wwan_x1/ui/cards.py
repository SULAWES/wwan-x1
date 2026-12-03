from datetime import date
from decimal import Decimal

from gi.repository import Adw, Gio, Gtk

from ..api import request
from ..display import plan_text
from ..plans import dates, format_bytes, parse_bytes
from .widgets import choices, clear, column, page, row


class Cards:
    def __init__(self, win):
        self.win = win
        self.records = []
        content = column(12)
        self.archived = Gtk.CheckButton(label="仅查看已归档的 SIM 卡")
        self.archived.connect("toggled", lambda *_: self.show_cards())
        content.append(self.archived)
        self.body = column(18)
        content.append(self.body)
        self.widget = page(content)

    def edit(self, card, kind, plan=None):
        name_only = kind == "name"
        calibrating = kind == "calibrate"
        title = {"name": "编辑 SIM 名称", "calibrate": "校准本周期用量"}.get(kind, "编辑套餐" if plan else "添加套餐")
        dialog = Adw.Window(title=title, transient_for=self.win, modal=True, default_width=430)
        toolbar = Adw.ToolbarView()
        bar = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        cancel = Gtk.Button(label="取消")
        cancel.connect("clicked", lambda *_: dialog.close())
        bar.pack_start(cancel)
        save = Gtk.Button(label="保存")
        save.add_css_class("suggested-action")
        bar.pack_end(save)
        toolbar.add_top_bar(bar)
        body = column()
        fields = Adw.PreferencesGroup(title=card["name"] or card["iccid"])
        body.append(fields)

        def entry(title, value):
            e = Adw.EntryRow(title=title)
            e.set_text(value)
            fields.add(e)
            return e

        if name_only:
            name = entry("名称", card["name"])
        elif calibrating:
            fields.set_description(f"{plan['period_start']} — {plan['period_end']}\n"
                                   f"本机计量 {format_bytes(plan['measured'])} · 套餐已用 {format_bytes(plan['used'])}")
            amount = entry("运营商显示的本周期已用流量（GB / MB / KB）", "")
        else:
            today = date.today().isoformat()
            amount = entry("每周期额度（GB / MB / KB）",
                           f"{Decimal(plan['quota']) / 10**9:f} GB" if plan else "")
            start = entry("有效期开始（YYYY-MM-DD）", plan["start"] if plan else today)
            end = entry("有效期结束（含当天）", plan["end"] if plan else "")
            cycle = choices(["不重置", "每月按起始日重置"])
            cycle.set_selected(int(bool(plan and plan["cycle"] == "monthly")))
            cycle.set_valign(Gtk.Align.CENTER)
            row(fields, "额度周期").add_suffix(cycle)
        error = Gtk.Label(xalign=0, wrap=True)
        error.add_css_class("error")
        body.append(error)
        toolbar.set_content(page(body))
        dialog.set_content(toolbar)
        dialog.set_default_size(430, 310 if name_only or calibrating else 460)

        def failed(message):
            save.set_sensitive(True)
            error.set_label(message)

        def saved(_):
            dialog.close()
            self.win.message("已保存")
            self.win.reload_cards()

        def submit(_):
            try:
                if name_only:
                    args = ("Rename", card["iccid"], name.get_text())
                elif calibrating:
                    args = ("CalibratePlan", card["iccid"], plan["id"],
                            parse_bytes(amount.get_text(), allow_zero=True), plan["period_start"])
                else:
                    dates(start.get_text(), end.get_text())
                    args = ("SavePlan", card["iccid"], plan["id"] if plan else 0,
                            parse_bytes(amount.get_text()), start.get_text(), end.get_text(),
                            ("once", "monthly")[cycle.get_selected()])
            except ValueError as exc:
                failed(str(exc))
                return
            save.set_sensitive(False)
            self.win.submit(lambda: request(*args), saved, on_error=failed)

        save.connect("clicked", submit)
        dialog.present()

    def confirm_delete(self, card, plan):
        label = card["name"] or card["iccid"]
        dialog = Adw.MessageDialog.new(
            self.win, f"删除套餐 #{plan['id']}？",
            f"{label} · {plan['start']} — {plan['end']}\n删除后仍可查询这段时间的流量。")
        dialog.add_response("cancel", "取消")
        dialog.add_response("delete", "删除套餐")
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def respond(_, response):
            if response == "delete":
                self.win.submit(lambda: request("DeletePlan", card["iccid"], plan["id"]),
                                lambda _: self.win.reload_cards(), on_success="已删除套餐")

        dialog.connect("response", respond)
        dialog.present()

    def card_menu(self, card):
        iccid = card["iccid"]
        menu = Gio.Menu()
        actions = Gio.SimpleActionGroup()
        button = Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=menu, tooltip_text="管理 SIM 卡")
        button.add_css_class("flat")
        button.insert_action_group("card", actions)

        def add(name, label, enabled, callback):
            action = Gio.SimpleAction.new(name, None)
            action.set_enabled(enabled)
            action.connect("activate", lambda *_: callback())
            actions.add_action(action)
            menu.append(label, "card." + name)

        def change(method, message):
            self.win.submit(lambda: request(method, iccid), lambda _: self.win.reload_cards(), on_success=message)

        if card["archived"]:
            add("restore", "恢复 SIM 卡", True, lambda: change("RestoreCard", "已恢复 SIM 卡"))
        else:
            add("archive", "归档 SIM 卡", not card["recognized"], lambda: change("ArchiveCard", "已归档 SIM 卡"))
        add("delete", "删除本地记录", not card["recognized"], lambda: self.confirm_delete_card(card))
        return button

    def confirm_delete_card(self, card):
        dialog = Adw.MessageDialog.new(
            self.win, "删除这张 SIM 卡的本地记录？",
            f"ICCID {card['iccid']}\n将永久删除这张卡在 wwan-x1 中的资料、套餐、用量校准及全部历史流量。"
            "实体 SIM 卡和 eSIM Profile 均不受影响。")
        dialog.add_response("cancel", "取消")
        dialog.add_response("delete", "删除本地记录")
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def respond(_, response):
            if response == "delete":
                self.win.submit(lambda: request("DeleteCard", card["iccid"], True),
                                lambda _: self.win.reload_cards(), on_success="已删除本地记录")

        dialog.connect("response", respond)
        dialog.present()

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
        clear(self.body)
        archived = self.archived.get_active()
        cards = [card for card in self.records if card["archived"] == archived]
        if not cards:
            title = "暂无已归档的 SIM 卡" if archived else "暂无未归档的 SIM 卡"
            self.body.append(Adw.StatusPage(icon_name="auth-sim-symbolic", title=title))
        for card in cards:
            details = (card["kind"], card["iccid"], card["home"], "采集器已识别" if card["recognized"] else "")
            group = Adw.PreferencesGroup(title=card["name"] or card["provider"] or "SIM",
                                         description=" · ".join(filter(None, details)))
            group.set_header_suffix(self.card_menu(card))
            self.body.append(group)
            name = row(group, "自定义名称")
            name.set_subtitle(card["name"] or "尚未设置")
            self.button(name, "编辑名称", lambda c=card: self.edit(c, "name"))
            current = row(group, "当前套餐")
            current.set_subtitle(plan_text(card["current"]) if card["current"] else "暂无生效套餐")
            if card["current"]:
                self.button(current, "校准用量", lambda c=card: self.edit(c, "calibrate", c["current"]))
            self.button(current, "添加套餐", lambda c=card: self.edit(c, "plan"))
            for p in card["plans"]:
                cycle = "每月重置" if p["cycle"] == "monthly" else "一次性"
                item = row(group, f"{p['start']} — {p['end']}")
                item.set_subtitle(f"#{p['id']} · {format_bytes(p['quota'])} · {cycle}")
                self.button(item, "编辑套餐", lambda c=card, plan=p: self.edit(c, "plan", plan))
                self.button(item, "删除", lambda c=card, plan=p: self.confirm_delete(c, plan))

    @staticmethod
    def button(item, label, callback):
        btn = Gtk.Button(label=label, valign=Gtk.Align.CENTER)
        btn.connect("clicked", lambda *_: callback())
        item.add_suffix(btn)
