from datetime import date

from gi.repository import Adw, Gdk, GLib, Gtk, Pango


def column(spacing=12):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def group(page, title="", description=""):
    item = Adw.PreferencesGroup(title=title, description=description)
    page.add(item)
    return item


def row(group, title, *, prop=False):
    """A plain row; ``prop`` makes the subtitle the prominent value."""
    item = Adw.ActionRow(title=title, use_markup=False)
    if prop:
        item.add_css_class("property")
    group.add(item)
    return item


def combo(group, title, labels=()):
    item = Adw.ComboRow(title=title, model=Gtk.StringList.new(list(labels)), use_subtitle=False)
    group.add(item)
    return item


def replace_choices(widget, labels):
    widget.set_model(Gtk.StringList.new(labels))


def icon_button(icon, tooltip, callback):
    btn = Gtk.Button(icon_name=icon, tooltip_text=tooltip, valign=Gtk.Align.CENTER)
    btn.add_css_class("flat")
    btn.connect("clicked", lambda *_: callback())
    return btn


def remove_rows(group, rows):
    for item in rows:
        group.remove(item)
    rows.clear()


class Stat:
    """A left-aligned caption/value tile used for rates and totals."""

    def __init__(self, caption, icon=None):
        self.widget = column(2)
        self.widget.add_css_class("card")
        self.widget.add_css_class("stat")
        self.widget.set_hexpand(True)
        top = Gtk.Box(spacing=6)
        if icon:
            top.append(Gtk.Image(icon_name=icon))
        label = Gtk.Label(label=caption, xalign=0)
        top.append(label)
        top.add_css_class("dim-label")
        top.add_css_class("caption-heading")
        self.widget.append(top)
        self.value = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.value.add_css_class("title-2")
        self.value.add_css_class("numeric")
        self.widget.append(self.value)

    def set(self, text):
        self.value.set_label(text)


def stats(*tiles):
    box = Gtk.Box(spacing=12, homogeneous=True)
    for tile in tiles:
        box.append(tile.widget)
    return box


class MeterRow(Gtk.ListBoxRow):
    """A boxed-list row with title, trailing value, subtitle and a level bar."""

    def __init__(self, *, warn_at=None):
        super().__init__(activatable=False, selectable=False)
        self.add_css_class("meter-row")
        body = column(4)
        top = Gtk.Box(spacing=12)
        self.title = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        self.value = Gtk.Label(xalign=1)
        self.value.add_css_class("numeric")
        top.append(self.title)
        top.append(self.value)
        body.append(top)
        self.subtitle = Gtk.Label(xalign=0, wrap=True)
        self.subtitle.add_css_class("dim-label")
        self.subtitle.add_css_class("caption")
        body.append(self.subtitle)
        self.bar = Gtk.LevelBar(min_value=0, max_value=1, margin_top=4)
        for name in ("low", "high", "full"):
            self.bar.remove_offset_value(name)
        if warn_at is not None:
            # Accent while below warn_at, warning colour once usage passes it.
            self.bar.add_offset_value("high", warn_at)
            self.bar.add_offset_value("low", 1.0)
        body.append(self.bar)
        self.set_child(body)

    def set(self, title, value, subtitle, fraction):
        self.title.set_label(title)
        self.value.set_label(value)
        self.value.set_visible(bool(value))
        self.subtitle.set_label(subtitle)
        self.subtitle.set_visible(bool(subtitle))
        self.bar.set_value(max(0.0, min(1.0, fraction)))


class DateRow(Adw.ActionRow):
    """A row whose value is picked from a calendar popover.

    Only an explicit choice commits: clicking a day, or Enter/Space on the
    focused day. Closing the popover any other way keeps the old value, which
    may be None. Month navigation alone never changes the value.
    """

    COMMIT_KEYS = {Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter, Gdk.KEY_space, Gdk.KEY_KP_Space}

    def __init__(self, title, value=None, on_change=None):
        super().__init__(title=title)
        self.on_change = on_change
        self.value = None
        self.button = Gtk.MenuButton(valign=Gtk.Align.CENTER, always_show_arrow=True)
        self.button.add_css_class("flat")
        self.button.add_css_class("date-button")
        self.calendar = Gtk.Calendar()
        self.popover = Gtk.Popover(child=self.calendar)
        self.popover.connect("show", lambda *_: self.sync())
        self.popover.connect("closed", lambda *_: self.sync())
        # Capture phase sees the event before the calendar handles it, without
        # claiming it; the commit runs once the calendar has updated its date.
        click = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self.clicked)
        self.popover.add_controller(click)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key_pressed)
        self.popover.add_controller(keys)
        self.button.set_popover(self.popover)
        self.add_suffix(self.button)
        self.set_activatable_widget(self.button)
        self.set(value)

    def set(self, value):
        self.value = value
        self.button.set_label(value.isoformat() if value else "选择日期")
        self.sync()

    def sync(self):
        """Show the committed value (or today when unset) in the calendar."""
        shown = self.value or date.today()
        stamp = GLib.DateTime.new_local(shown.year, shown.month, shown.day, 0, 0, 0)
        (getattr(self.calendar, "set_date", None) or self.calendar.select_day)(stamp)

    def selected(self):
        stamp = self.calendar.get_date()
        return date(stamp.get_year(), stamp.get_month(), stamp.get_day_of_month())

    def clicked(self, _gesture, _n, x, y):
        target = self.popover.pick(x, y, Gtk.PickFlags.DEFAULT)
        while target is not None and target is not self.calendar:
            if target.has_css_class("day-number"):
                GLib.idle_add(self.commit)
                return
            target = target.get_parent()

    def key_pressed(self, _controller, keyval, _code, _state):
        if keyval in self.COMMIT_KEYS:
            GLib.idle_add(self.commit)
        return False

    def commit(self):
        value = self.selected()
        changed = value != self.value
        self.value = value  # before popdown, so "closed" keeps the new date
        self.popover.popdown()
        self.set(value)
        if changed and self.on_change:
            self.on_change(value)
        return False

CSS = """
.stat { padding: 12px 16px; }
.meter-row { padding: 10px 12px; }
.meter-row levelbar trough { min-height: 6px; }
.hero-icon { color: var(--accent-color); }
.date-button { font-weight: normal; }
"""


def install_css():
    provider = Gtk.CssProvider()
    provider.load_from_string(CSS)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                              Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
