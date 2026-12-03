"""System service. One GLib main loop owns the bus, meter and database."""
import json
import logging
import os
import signal
import sqlite3
import time
from pathlib import Path

import gi
gi.require_version("Polkit", "1.0")
from gi.repository import Gio, GLib, Polkit

from . import api
from .hardware import BEARER, GPP, MM, MODEM, OBJECTS, PROPS, SIM, Hardware
from .meter import Meter
from .storage import Store


class Collector:
    def __init__(self, bus, store):
        self.bus, self.store = bus, store
        self.hardware = Hardware(bus)
        self.meter = Meter()
        self.views = []
        self.recognized = set()
        self.error = ""
        self.updated = None
        self.sleeping = False
        self.pending = None

    def poll(self, *, final=False):
        if self.sleeping or (final and not self.meter.previous):
            return True
        try:
            views, cards, links = self.hardware.scan(enable_signal=not final)
            self.recognized = {card[0] for card in cards}
            wall = time.time()
            rates, deltas = self.meter.sample(links, time.clock_gettime(time.CLOCK_BOOTTIME), wall)
            self.store.record(cards, deltas)
            for view in views:
                view["rx_rate"], view["tx_rate"] = rates.get(view["path"], (None, None))
            self.views, self.error, self.updated = views, "", wall
        except (GLib.Error, OSError, sqlite3.Error) as exc:
            self.meter.invalidate()
            if str(exc) != self.error:
                logging.warning("采集暂不可用：%s", exc)
            self.views, self.error = [], str(exc)
        return True

    def schedule(self):
        if self.pending is None and not self.sleeping:
            self.pending = GLib.idle_add(self.poll_once)

    def poll_once(self):
        self.pending = None
        self.poll()
        return False

    def watch(self):
        def subscribe(sender, interface, member, path, arg0, cb):
            self.bus.signal_subscribe(sender, interface, member, path, arg0,
                                      Gio.DBusSignalFlags.NONE, cb)

        def topology(bus, sender, path, interface, member, params):
            if member == "PropertiesChanged":
                iface, changed, invalidated = params.unpack()
                relevant = {MODEM: {"Sim", "Bearers", "State", "PrimarySimSlot"},
                            SIM: {"SimIdentifier", "Active"}, GPP: {"OperatorCode"},
                            BEARER: {"Connected", "Suspended", "Interface"}}
                if not relevant.get(iface, set()).intersection(set(changed) | set(invalidated)):
                    return
                if iface == GPP:
                    self.meter.operator_changed(path, changed.get("OperatorCode"))
                    self.schedule()
                    return
            elif interface == OBJECTS:
                path = params.unpack()[0]
            else:
                path = None  # A new MM owner can reuse object paths.
                _, previous_owner, _ = params.unpack()
                if previous_owner:
                    self.hardware.signal_attempts.clear()
            self.meter.invalidate(path)
            self.schedule()

        def sleep_changed(bus, sender, path, interface, member, params):
            sleeping, = params.unpack()
            if sleeping:
                self.poll(final=True)
            self.sleeping = sleeping
            self.meter.invalidate()
            if self.sleeping:
                self.views = []
            else:
                self.schedule()

        subscribe(MM, PROPS, "PropertiesChanged", None, None, topology)
        subscribe(MM, OBJECTS, None, None, None, topology)
        subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                  "/org/freedesktop/DBus", MM, topology)
        subscribe("org.freedesktop.login1", "org.freedesktop.login1.Manager", "PrepareForSleep",
                  "/org/freedesktop/login1", None, sleep_changed)

    def status(self):
        cards = {c["iccid"]: c for c in self.store.cards(include_archived=False)}
        items = []
        for view in self.views:
            card = cards.get(view["iccid"], {})
            items.append(dict(view, name=card.get("name", ""), plan=card.get("current")))
        return dict(modems=items, error=self.error, updated=self.updated)

    def cards(self):
        cards = self.store.cards()
        for card in cards:
            card["recognized"] = card["iccid"] in self.recognized
        return cards

    def require_detached(self, iccid):
        if self.sleeping:
            raise ValueError("休眠期间无法确认 SIM 卡状态，请在唤醒后重试")
        # A card may have been inserted since the last sample or while a dialog was open.
        try:
            sims = self.hardware.sim_objects(self.hardware.managed_objects(), require_complete=True)
        except GLib.Error as exc:
            raise ValueError("无法确认 SIM 卡状态，请稍后重试") from exc
        if iccid in self.recognized or any(sim["SimIdentifier"] == iccid for sim in sims.values()):
            raise ValueError("采集器仍识别到这张 SIM 卡，无法归档或删除本地记录")

    def archive_card(self, iccid):
        self.require_detached(iccid)
        self.store.set_archived(iccid, True)

    def delete_card(self, iccid, confirmed):
        if not confirmed:
            raise ValueError("请先确认删除这张 SIM 卡的全部本地记录")
        self.require_detached(iccid)
        self.store.delete_card(iccid)


class Endpoint:
    def __init__(self, collector):
        self.authority = Polkit.Authority.get_sync(None)
        store = collector.store
        self.handlers = {"Status": collector.status, "Cards": collector.cards, "Usage": store.usage,
                         "ArchiveCard": collector.archive_card, "DeleteCard": collector.delete_card,
                         "RestoreCard": lambda iccid: store.set_archived(iccid, False),
                         "Rename": store.rename, "SavePlan": store.save_plan,
                         "DeletePlan": store.delete_plan, "CalibratePlan": store.calibrate_plan,
                         "Alerts": store.alerts}

    def dispatch(self, bus, sender, path, interface, method, params, invocation):
        try:
            subject = Polkit.SystemBusName.new(sender)
            action = "read" if method in ("Status", "Cards", "Usage", "Alerts") else "configure"
            result = self.authority.check_authorization_sync(
                subject, "org.wwan.x1."+action, None, Polkit.CheckAuthorizationFlags.NONE, None)
            if not result.get_is_authorized():
                invocation.return_dbus_error(api.NAME+".Denied", "当前用户无权访问 wwan-x1")
                return
            data = self.handlers[method](*params.unpack())
            invocation.return_value(GLib.Variant("(s)", (json.dumps(data, ensure_ascii=False),)))
        except (GLib.Error, ValueError, sqlite3.Error) as exc:
            invocation.return_dbus_error(api.NAME+".Error", str(exc))


def main():
    logging.basicConfig(level=logging.INFO)
    directory = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/wwan-x1"))
    store = Store(directory / "usage.sqlite3")
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    loop = GLib.MainLoop()
    collector = Collector(bus, store)
    endpoint = Endpoint(collector)
    # Activation can queue Status before the name-acquired callback runs.
    collector.watch()
    collector.poll()
    info = Gio.DBusNodeInfo.new_for_xml(api.XML)
    register = getattr(bus, "register_object_with_closures2", bus.register_object)
    register(api.PATH, info.interfaces[0], endpoint.dispatch, None, None)

    def ready(*_):
        GLib.timeout_add_seconds(3, collector.poll)

    name_lost = False

    def lost(*_):
        nonlocal name_lost
        name_lost = True
        logging.error("失去系统总线名称")
        loop.quit()

    owner = Gio.bus_own_name_on_connection(bus, api.NAME, Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
                                           ready, lost)
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, loop.quit)
    try:
        loop.run()
    finally:
        if not name_lost:
            collector.poll(final=True)
        Gio.bus_unown_name(owner)
        store.db.close()
    return int(name_lost)


if __name__ == "__main__":
    raise SystemExit(main())
