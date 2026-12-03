"""Read ModemManager sessions and NetworkManager host addresses on the system bus."""
import logging
import time
from collections import defaultdict

from gi.repository import Gio, GLib

from .meter import Link
from .radio import mode_description, modes, signal_value, technology

MM = "org.freedesktop.ModemManager1"
MM_ROOT = "/org/freedesktop/ModemManager1"
MODEM, SIM, BEARER = MM+".Modem", MM+".Sim", MM+".Bearer"
GPP, SIGNAL = MODEM+".Modem3gpp", MODEM+".Signal"
NM = "org.freedesktop.NetworkManager"
NM_ROOT = "/org/freedesktop/NetworkManager"
PROPS = "org.freedesktop.DBus.Properties"
OBJECTS = "org.freedesktop.DBus.ObjectManager"
STATE = {-1: "故障", 0: "未知", 1: "初始化", 2: "已锁定", 3: "已禁用", 4: "禁用中",
         5: "启用中", 6: "已启用", 7: "搜索中", 8: "已注册", 9: "断开中",
         10: "连接中", 11: "已连接"}


def call(bus, name, path, interface, method, params=None, *, interactive=False):
    flags = Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION if interactive else Gio.DBusCallFlags.NONE
    result = bus.call_sync(name, path, interface, method, params, None, flags,
                           60000 if interactive else 3000, None).unpack()
    return result[0] if result else None


def properties(bus, name, path, interface):
    return call(bus, name, path, PROPS, "GetAll", GLib.Variant("(s)", (interface,)))


def host_devices(bus):
    """Only request address data for activated cellular connections."""
    devices = {}
    paths = call(bus, NM, NM_ROOT, PROPS, "Get", GLib.Variant("(ss)", (NM, "ActiveConnections")))
    for path in paths:
        conn = properties(bus, NM, path, NM+".Connection.Active")
        if conn.get("Type") not in ("gsm", "cdma") or conn.get("State") != 2:
            continue
        for dev_path in conn["Devices"]:
            dev = properties(bus, NM, dev_path, NM+".Device")
            if dev.get("DeviceType") != 8 or not dev.get("IpInterface"):
                continue
            ips = {}
            for version in (4, 6):
                cfg = dev.get(f"Ip{version}Config", "/")
                data = properties(bus, NM, cfg, NM+f".IP{version}Config") if cfg != "/" else {}
                ips[version] = [a["address"] for a in data.get("AddressData", []) if "address" in a]
            devices[dev["IpInterface"]] = (dev.get("Udi"), ips)
    return devices


def card_info(sim):
    kind = {1: "SIM", 2: "eSIM"}.get(sim.get("SimType"), "eSIM" if sim.get("Eid") else "")
    return (sim.get("SimIdentifier", ""), sim.get("OperatorIdentifier", ""),
            sim.get("OperatorName", ""), kind)


def describe(path, interfaces, sims, bearers, devices):
    modem = interfaces[MODEM]
    gpp = interfaces.get(GPP, {})
    sim_path = modem.get("Sim", "/")
    iccid, home, provider, kind = card_info(sims.get(sim_path, {}))
    operator = gpp.get("OperatorCode", "")
    options = modes(modem.get("SupportedModes", []))
    pair = tuple(modem.get("CurrentModes", (0, 0)))
    current = next((k for k, v in options.items() if v == pair), None)
    reg = gpp.get("RegistrationState")
    roaming = True if reg in (5, 7, 10) else False if reg in (1, 6, 9) else None
    quality, recent = modem.get("SignalQuality", (0, False))
    access = modem.get("AccessTechnologies", 0)
    status = dict(path=path, model=modem.get("Model") or modem.get("PrimaryPort") or path,
                  iccid=iccid, home=home, provider=provider, kind=kind, operator=operator,
                  network=gpp.get("OperatorName", ""), roaming=roaming,
                  state=STATE.get(modem.get("State"), "未知"), quality=quality if recent or quality else None,
                  quality_recent=recent, mode_description=mode_description(pair),
                  dbm=signal_value(interfaces.get(SIGNAL, {}), access),
                  technology=technology(access),
                  modes=list(options), mode=current, ipv4=[], ipv6=[], interfaces=[])
    grouped = defaultdict(list)
    for bp in modem.get("Bearers", []):
        bearer = bearers.get(bp, {})
        if not bearer.get("Connected") or bearer.get("Suspended") or bearer.get("BearerType") == 2:
            continue
        iface = bearer.get("Interface", "")
        if any(bearer.get(f"Ip{v}Config", {}).get("method") == 1 for v in (4, 6)):
            matches = [name for name, (udi, _) in devices.items() if udi == path]
            iface = matches[0] if len(matches) == 1 else ""
        if not iface:
            continue
        grouped[iface].append(bp)
        for version in (4, 6):
            host = devices.get(iface, (None, {}))[1].get(version, [])
            fallback = bearer.get(f"Ip{version}Config", {}).get("address")
            for ip in host or ([fallback] if fallback else []):
                if ip not in status[f"ipv{version}"]:
                    status[f"ipv{version}"].append(ip)
    status["interfaces"] = sorted(grouped)
    links = [Link(path, sim_path, iccid, operator or "unknown", iface, tuple(sorted(bps)))
             for iface, bps in grouped.items() if iccid]
    return status, links


class Hardware:
    def __init__(self, bus):
        self.bus = bus
        self.signal_attempts = {}

    def managed_objects(self):
        return call(self.bus, MM, MM_ROOT, OBJECTS, "GetManagedObjects")

    def sim_objects(self, objects, *, require_complete=False):
        paths = set()
        for interfaces in objects.values():
            if MODEM in interfaces:
                modem = interfaces[MODEM]
                paths.update(modem.get("SimSlots", []))
                paths.add(modem.get("Sim", "/"))
        sims = {}
        for path in paths - {"/"}:
            sim = objects.get(path, {}).get(SIM)
            if not sim or not sim.get("SimIdentifier"):
                try:
                    sim = properties(self.bus, MM, path, SIM)
                except GLib.Error:
                    if require_complete:
                        raise
                    continue  # A slot may disappear while enumerating.
            if require_complete and not sim.get("SimIdentifier"):
                raise ValueError("尚无法读取卡槽的 ICCID，请稍后重试")
            sims[path] = sim
        return sims

    def scan(self, *, enable_signal=False):
        objects = self.managed_objects()
        modems = {p: obj for p, obj in objects.items() if MODEM in obj}
        try:
            devices = host_devices(self.bus) if modems else {}
        except GLib.Error:
            devices = {}
        sims = self.sim_objects(objects)
        bearers, views, links = {}, [], []
        for path, interfaces in modems.items():
            modem = interfaces[MODEM]
            for child in set(modem.get("Bearers", [])) - {"/"} - bearers.keys():
                try:
                    bearers[child] = properties(self.bus, MM, child, BEARER)
                except GLib.Error:
                    continue
            view, sessions = describe(path, interfaces, sims, bearers, devices)
            views.append(view)
            links.extend(sessions)
            signal = interfaces.get(SIGNAL)
            if enable_signal and signal is not None and modem.get("State", 0) >= 6:
                self.enable_measurements(path, signal)
        return views, [card_info(s) for s in sims.values() if s.get("SimIdentifier")], links

    def enable_measurements(self, path, signal):
        if signal.get("Rate") or signal.get("RssiThreshold") or signal.get("ErrorRateThreshold"):
            self.signal_attempts.pop(path, None)
            return
        if time.monotonic() < self.signal_attempts.get(path, 0):
            return
        try:
            call(self.bus, MM, path, SIGNAL, "Setup", GLib.Variant("(u)", (15,)))
        except GLib.Error as exc:
            self.signal_attempts[path] = time.monotonic() + 600
            logging.info("无法启用扩展信号读数：%s", exc.message)
        else:
            self.signal_attempts.pop(path, None)


def set_mode(path, name):
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    modem = properties(bus, MM, path, MODEM)
    choices = modes(modem.get("SupportedModes", []))
    if name not in choices:
        raise ValueError("当前基带不支持所选制式")
    call(bus, MM, path, MODEM, "SetCurrentModes", GLib.Variant("((uu))", (choices[name],)),
         interactive=True)
