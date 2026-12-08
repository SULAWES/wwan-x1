from concurrent.futures import ThreadPoolExecutor

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib

from ..api import request
from .cards import Cards
from .overview import Overview
from .usage import Usage
from .widgets import install_css


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="wwan-x1", default_width=740, default_height=780)
        self.worker = ThreadPoolExecutor(max_workers=2, thread_name_prefix="wwan-ui")
        self.alive = True
        self.polling = False
        self.cards_request = None
        self.stack = Adw.ViewStack()
        self.overview, self.usage, self.cards = Overview(self), Usage(self), Cards(self)
        for name, title, icon, view in (("overview", "概览", "network-cellular-symbolic", self.overview),
                                        ("usage", "流量统计", "network-transmit-receive-symbolic", self.usage),
                                        ("cards", "SIM 卡", "auth-sim-symbolic", self.cards)):
            self.stack.add_titled_with_icon(view.widget, name, title, icon)
        self.toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        switch = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switch)
        self.toolbar.add_top_bar(header)
        self.toolbar.set_content(self.stack)
        bottom = Adw.ViewSwitcherBar(stack=self.stack)
        self.toolbar.add_bottom_bar(bottom)
        point = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 520sp"))
        point.add_setter(switch, "visible", False)
        point.add_setter(bottom, "reveal", True)
        self.add_breakpoint(point)
        self.set_size_request(360, 370)
        self.overlay = Adw.ToastOverlay(child=self.toolbar)
        self.set_content(self.overlay)
        self.stack.connect("notify::visible-child-name", lambda *_: self.refresh())
        self.timer = GLib.timeout_add_seconds(3, self.tick)
        self.connect("close-request", self.close_requested)
        self.refresh()

    def message(self, text):
        self.overlay.add_toast(Adw.Toast.new(text))

    def submit(self, fn, done, *, on_error=None, on_success=None):
        future = self.worker.submit(fn)

        def finish(f):
            if not self.alive:
                return False
            try:
                result = f.result()
            except Exception as exc:
                (on_error or self.message)(str(exc))
            else:
                if on_success:
                    self.message(on_success)
                done(result)
            return False

        future.add_done_callback(lambda f: GLib.idle_add(finish, f))

    def reload_cards(self, *, presence_only=False):
        if presence_only and self.cards_request is not None:
            return
        pending = self.cards_request = object()

        def received(cards):
            if pending is self.cards_request:
                self.cards_request = None
                self.cards.update(cards, presence_only=presence_only)
                if not presence_only:
                    self.usage.set_cards(cards)
                    if self.stack.get_visible_child_name() == "usage":
                        self.usage.load()

        def failed(message):
            if pending is self.cards_request:
                self.cards_request = None
                if not presence_only:
                    self.message(message)

        self.submit(lambda: request("Cards"), received, on_error=failed)

    def refresh(self):
        if self.stack.get_visible_child_name() == "overview":
            self.tick()
        else:
            self.reload_cards()

    def tick(self):
        visible = self.stack.get_visible_child_name()
        if visible == "cards":
            self.reload_cards(presence_only=True)
        elif visible == "overview" and not self.polling:
            self.polling = True

            def received(data):
                self.polling = False
                self.overview.update(data)

            self.submit(lambda: request("Status"), received,
                        on_error=lambda msg: received({"modems": [], "error": msg}))
        return True

    def close_requested(self, *_):
        self.alive = False
        GLib.source_remove(self.timer)
        self.worker.shutdown(wait=False, cancel_futures=True)
        return False


def run():
    app = Adw.Application(application_id="org.wwan.X1",
                          flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
    app.connect("startup", lambda _: install_css())
    app.connect("activate", lambda a: (a.get_active_window() or Window(a)).present())
    return app.run([])
