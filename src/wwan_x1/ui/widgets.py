from gi.repository import Adw, Gtk


def column(spacing=12):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def page(body):
    clamp = Adw.Clamp(maximum_size=820, tightening_threshold=600)
    for side in ("top", "bottom", "start", "end"):
        getattr(body, "set_margin_"+side)(18)
    clamp.set_child(body)
    scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
    scroll.set_child(clamp)
    return scroll


def choices(labels):
    return Gtk.DropDown.new_from_strings(labels)


def replace_choices(widget, labels):
    widget.set_model(Gtk.StringList.new(labels))


def row(group, title):
    item = Adw.ActionRow(title=title, use_markup=False)
    group.add(item)
    return item


def clear(box):
    while child := box.get_first_child():
        box.remove(child)
