"""ModemManager mode masks and signal presentation."""
FOUR_G, FIVE_G, ANY = 8, 16, 0xffffffff
MODE_LABELS = {"auto": "自动", "prefer-5g": "5G 优先（可回落 4G）", "4g-only": "仅 4G"}


def modes(supported):
    pairs = set(map(tuple, supported))
    union = 0
    for allowed, preferred in pairs:
        union |= allowed
    choices = {}
    if (union, 0) in pairs and union.bit_count() > 1:
        choices["auto"] = (union, 0)
    preferred_5g = [(a, p) for a, p in pairs
                    if p == FIVE_G and a & FIVE_G and a & FOUR_G]
    if preferred_5g:
        choices["prefer-5g"] = min(preferred_5g, key=lambda pair: (pair[0].bit_count(), pair))
    if (FOUR_G, 0) in pairs:
        choices["4g-only"] = (FOUR_G, 0)
    return choices


# MMModemAccessTechnology flags grouped by the corresponding Signal dictionary.
SIGNAL_TECHNOLOGIES = (
    ("Nr5g", 1 << 15), ("Lte", (1 << 14) | (1 << 16) | (1 << 17)),
    ("Umts", 0b11111 << 5), ("Gsm", 0b1111 << 1),
    ("Evdo", 0b111 << 11), ("Cdma", 1 << 10),
)


def signal_value(signal, access):
    if access == ANY:
        return None
    active = [tech for tech, mask in SIGNAL_TECHNOLOGIES if access & mask]
    for metric in ("rsrp", "rscp", "rssi"):
        for tech in active:
            reading = signal.get(tech, {}).get(metric)
            if isinstance(reading, (int, float)) and -200 < reading < 0:
                return {"value": round(reading, 1), "metric": metric.upper()}
    return None


def technology(mask):
    names = ("POTS", "GSM", "GSM Compact", "GPRS", "EDGE", "UMTS", "HSDPA", "HSUPA",
             "HSPA", "HSPA+", "1xRTT", "EVDO-0", "EVDO-A", "EVDO-B", "LTE", "5G NR",
             "LTE Cat-M", "LTE NB-IoT")
    if mask == ANY:
        return "未知"
    return " / ".join(name for i, name in enumerate(names) if mask & (1 << i)) or "未知"


def mode_description(pair):
    allowed, preferred = pair
    labels = {1: "CS", 2: "2G", 4: "3G", 8: "4G", 16: "5G"}
    if allowed == ANY:
        allowed_text = MODE_LABELS["auto"]
    else:
        allowed_text = " / ".join(v for k, v in labels.items() if allowed & k)
    if not allowed_text:
        return "未知"
    return f"{allowed_text}（优先 {labels[preferred]}）" if preferred in labels else allowed_text
