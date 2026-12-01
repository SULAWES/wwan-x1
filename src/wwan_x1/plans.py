"""Local calendar dates and plan periods. End dates are inclusive."""
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal, DecimalException


def dates(start, end):
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except (TypeError, ValueError):
        raise ValueError("日期格式应为 YYYY-MM-DD") from None
    if first > last:
        raise ValueError("结束日期早于开始日期")
    return first, last


def quota_bytes(gib):
    try:
        size = Decimal(str(gib)) * (1 << 30)
        if size.is_finite() and 1 <= size <= 2**63 - 1:
            return int(size)
    except (ValueError, DecimalException, OverflowError):
        pass
    raise ValueError("请输入有效的正数额度（GiB）")


def period(plan, today):
    start, end = dates(plan["start"], plan["end"])
    if not start <= today <= end:
        return None
    if plan["cycle"] == "once":
        return start, end

    def anniversary(index):
        year, month = divmod(index, 12)
        return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1]))

    index = today.year * 12 + today.month - 1
    if today < anniversary(index):
        index -= 1
    first = anniversary(index)
    if index == 9999 * 12 + 11:
        return first, end
    return first, min(end, anniversary(index + 1) - timedelta(days=1))


def format_bytes(value):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if abs(value) < 1024 or unit == "PiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024
