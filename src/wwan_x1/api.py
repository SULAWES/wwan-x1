"""Small typed system bus API shared by the service, CLI and desktop."""
import json

from gi.repository import Gio, GLib

NAME = "org.wwan.X1.Collector1"
PATH = "/org/wwan/X1/Collector1"
METHODS = {
    "Status": (), "Cards": (), "Alerts": (),
    "Usage": ("s", "s", "s", "s", "s"),
    "Rename": ("s", "s"),
    "ArchiveCard": ("s",), "RestoreCard": ("s",), "DeleteCard": ("s", "b"),
    "SavePlan": ("s", "x", "x", "s", "s", "s"),
    "DeletePlan": ("s", "x"),
    "CalibratePlan": ("s", "x", "x", "s"),
}
XML = "<node><interface name='%s'>%s</interface></node>" % (NAME, "".join(
    f"<method name='{method}'>" + "".join(f"<arg type='{t}' direction='in'/>" for t in types)
    + "<arg type='s' direction='out'/></method>" for method, types in METHODS.items()))


def request(method, *args):
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    params = GLib.Variant("(" + "".join(METHODS[method]) + ")", args)
    reply = bus.call_sync(NAME, PATH, NAME, method, params, GLib.VariantType.new("(s)"),
                          Gio.DBusCallFlags.NONE, 7000, None)
    return json.loads(reply.unpack()[0])
