"""Deliver current alerts from a graphical user's systemd timer."""
import json
import os
from pathlib import Path

from gi.repository import Gio, GLib

from .api import request


def deliver():
    alerts = request("Alerts")
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state") / "wwan-x1"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = state / "notified.json"
    try:
        seen = set(json.loads(file.read_text()))
    except (FileNotFoundError, ValueError):
        seen = set()
    current = {a["key"] for a in alerts}
    delivered = seen & current
    for alert in alerts:
        if alert["key"] in seen:
            continue
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        iface = "org.freedesktop.Notifications"
        args = ("wwan-x1", 0, "network-cellular-symbolic", alert["title"], alert["body"],
                [], {"desktop-entry": GLib.Variant("s", "org.wwan.X1")}, -1)
        bus.call_sync(iface, "/org/freedesktop/Notifications", iface, "Notify",
                      GLib.Variant("(susssasa{sv}i)", args), None, Gio.DBusCallFlags.NONE, 3000, None)
        delivered.add(alert["key"])
        save(file, delivered)
    if delivered != seen:
        save(file, delivered)


def save(path, keys):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(sorted(keys)))
    temp.replace(path)


if __name__ == "__main__":
    deliver()
