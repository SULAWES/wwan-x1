"""Shared presentation of network and plan measurements."""
from .plans import format_bytes
from .radio import MODE_LABELS


def rate(value):
    return "—" if value is None else format_bytes(value) + "/s"


def signal_bars(modem):
    """Return 0-4 bars; keep in step with signalIcon() in extension/indicator.js.

    A stale percentage is used only without a dBm reading; the text marks its age.
    """
    if modem["quality"] is not None and (modem["quality_recent"] or not modem["dbm"]):
        value, limits = modem["quality"], (20, 40, 60, 80)
    elif modem["dbm"]:
        value = modem["dbm"]["value"]
        limits = (-120, -110, -100, -90) if modem["dbm"]["metric"] == "RSRP" else (-110, -100, -90, -80)
    else:
        return 0
    return sum(value >= limit for limit in limits)


def signal_text(modem):
    parts = []
    if modem["quality"] is not None:
        age = "" if modem["quality_recent"] else "（上次读数）"
        parts.append(f"{modem['quality']}%{age}")
    if modem["dbm"]:
        s = modem["dbm"]
        parts.append(f"{s['value']:g} dBm {s['metric']}")
    return " · ".join(parts) or "暂无读数"


def network_fields(m):
    home = " · ".join(filter(None, (m["provider"], m["home"]))) or "未知"
    network = " · ".join(filter(None, (m["network"], m["operator"]))) or "未知"
    return {
        "当前 SIM": " · ".join(filter(None, (m["name"], m["iccid"]))) or "未识别",
        "归属运营商": home, "接入运营商": network,
        "漫游": {True: "是", False: "否", None: "未知"}[m["roaming"]],
        "信号": signal_text(m), "网络制式": m["technology"],
        "当前模式": MODE_LABELS.get(m["mode"], m["mode_description"]),
        "IPv4": ", ".join(m["ipv4"]) or "—", "IPv6": ", ".join(m["ipv6"]) or "—",
    }


def plan_text(p):
    return (f"已用 {format_bytes(p['used'])} / {format_bytes(p['quota'])}，"
            f"剩余 {format_bytes(p['remaining'])}")
