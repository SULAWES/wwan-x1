import argparse
import json
import sys
from datetime import date

from gi.repository import GLib

from .api import request
from .display import network_fields, plan_text, rate
from .hardware import set_mode
from .plans import dates, format_bytes, parse_bytes, quota_bytes
from .radio import MODE_LABELS


def parser():
    p = argparse.ArgumentParser(prog="wwan-x1", description="移动宽带状态与本机流量统计")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    sub = p.add_subparsers(dest="command")
    for cmd, help_text in (("gui", "打开图形界面"), ("status", "当前网络状态"), ("alerts", "当前套餐提醒")):
        sub.add_parser(cmd, help=help_text)
    cards = sub.add_parser("cards", help="SIM 卡及套餐历史")
    cards.add_argument("--archived", action="store_true", help="仅列出已归档的 SIM 卡")
    for cmd, help_text in (("archive-card", "归档 SIM 卡"), ("restore-card", "恢复已归档的 SIM 卡")):
        sub.add_parser(cmd, help=help_text).add_argument("iccid")
    delete_card = sub.add_parser("delete-card", help="永久删除这张卡的全部本地记录")
    delete_card.add_argument("iccid")
    delete_card.add_argument("--yes", action="store_true", help="确认删除此 ICCID 的本地资料、套餐、校准及流量记录")
    usage = sub.add_parser("usage", help="查询流量（默认本月）")
    today = date.today()
    usage.add_argument("--start", default=today.replace(day=1).isoformat())
    usage.add_argument("--end", default=today.isoformat())
    usage.add_argument("--sim", default="", metavar="ICCID")
    usage.add_argument("--operator", default="", metavar="MCCMNC")
    usage.add_argument("--group", choices=("day", "month"), default="day")
    name = sub.add_parser("rename", help="设置 SIM 名称")
    name.add_argument("iccid")
    name.add_argument("name")
    plan = sub.add_parser("plan", help="添加或编辑套餐")
    plan.add_argument("iccid")
    plan.add_argument("--id", type=int, default=0, help="编辑已有套餐编号")
    quota = plan.add_mutually_exclusive_group(required=True)
    quota.add_argument("--quota", "--gb", metavar="SIZE", help="套餐额度，默认 GB，也可输入 500MB 或 250KB")
    quota.add_argument("--gib", help="以 GiB 输入额度（1 GiB = 2³⁰ 字节）")
    plan.add_argument("--start", required=True)
    plan.add_argument("--end", required=True)
    plan.add_argument("--cycle", choices=("once", "monthly"), default="once")
    delete = sub.add_parser("delete-plan", help="删除指定 SIM 的套餐配置")
    delete.add_argument("iccid")
    delete.add_argument("--id", type=int, required=True, help="要删除的套餐编号")
    calibrate = sub.add_parser("calibrate-plan", help="校准套餐本周期的已用流量")
    calibrate.add_argument("iccid")
    calibrate.add_argument("--id", type=int, required=True, help="当前套餐编号")
    calibrate.add_argument("--used", required=True, help="本周期实际已用流量，例如 1.5GB 或 500MB")
    mode = sub.add_parser("mode", help="设置基带网络模式")
    mode.add_argument("mode", choices=MODE_LABELS)
    mode.add_argument("--modem", help="基带 D-Bus 对象路径（多基带时必填）")
    return p


def render(cmd, data):
    if cmd == "status":
        if data["error"]:
            return "采集暂不可用：" + data["error"]
        lines = []
        for m in data["modems"]:
            lines += [f"{m['model']} · {m['state']}  {m['path']}"]
            lines += [f"  {k}  {v}" for k, v in network_fields(m).items()]
            lines += [f"  下载 {rate(m['rx_rate'])}   上传 {rate(m['tx_rate'])}",
                      "  可选模式  " + (", ".join(m["modes"]) or "无")]
            if m["plan"]:
                lines += ["  " + plan_text(m["plan"]), "  套餐有效至 " + m["plan"]["end"]]
        return "\n".join(lines) or "未检测到移动宽带基带"
    if cmd == "cards":
        lines = []
        for c in data:
            lines.append(f"{c['iccid']}  {c['name'] or c['kind'] or 'SIM'}  {c['provider']} {c['home']}")
            if c["current"]:
                lines.append("  " + plan_text(c["current"]))
            for p in c["plans"]:
                lines.append(f"  #{p['id']}  {p['start']} — {p['end']}  {format_bytes(p['quota'])}  {p['cycle']}")
        return "\n".join(lines) or "暂无已识别的 SIM 卡"
    if cmd == "usage":
        lines = ["日期         下载             上传             合计"]
        for r in data["rows"]:
            lines.append(f"{r['bucket']:<11} {format_bytes(r['rx']):<15} {format_bytes(r['tx']):<15} {format_bytes(r['rx']+r['tx'])}")
        lines.append(f"总计        {format_bytes(data['rx']):<15} {format_bytes(data['tx']):<15} {format_bytes(data['total'])}")
        return "\n".join(lines)
    if cmd == "alerts":
        return "\n".join(a["title"] + " · " + a["body"] for a in data) or "暂无提醒"
    if cmd == "delete-plan":
        return "已删除套餐"
    if cmd == "calibrate-plan":
        return "已校准本周期用量"
    if cmd == "archive-card":
        return "已归档 SIM 卡"
    if cmd == "restore-card":
        return "已恢复 SIM 卡"
    if cmd == "delete-card":
        return "已删除 SIM 卡的本地记录"
    return "已保存"


def main(argv=None):
    a = parser().parse_args(argv)
    cmd = a.command or "status"
    try:
        if cmd == "gui":
            from .ui.app import run
            return run()
        if cmd == "usage":
            dates(a.start, a.end)
            data = request("Usage", a.start, a.end, a.sim, a.operator, a.group)
        elif cmd == "cards":
            data = [card for card in request("Cards") if card.get("archived", False) == a.archived]
            if a.archived and not data and not a.json:
                print("暂无已归档的 SIM 卡")
                return 0
        elif cmd in ("archive-card", "restore-card"):
            data = request("ArchiveCard" if cmd == "archive-card" else "RestoreCard", a.iccid)
        elif cmd == "delete-card":
            if not a.yes:
                if not sys.stdin.isatty():
                    raise ValueError("非交互模式下请用 --yes 确认删除本地记录")
                print(f"永久删除 ICCID {a.iccid} 的本地资料、套餐、校准及全部流量记录？[y/N] ",
                      end="", file=sys.stderr, flush=True)
                if sys.stdin.readline().strip().lower() not in ("y", "yes"):
                    print("已取消删除", file=sys.stderr)
                    return 1
            data = request("DeleteCard", a.iccid, True)
        elif cmd == "rename":
            data = request("Rename", a.iccid, a.name)
        elif cmd == "plan":
            dates(a.start, a.end)
            quota = quota_bytes(a.gib) if a.gib is not None else parse_bytes(a.quota)
            data = request("SavePlan", a.iccid, a.id, quota, a.start, a.end, a.cycle)
        elif cmd == "calibrate-plan":
            data = request("CalibratePlan", a.iccid, a.id, parse_bytes(a.used, allow_zero=True), "")
        elif cmd == "delete-plan":
            data = request("DeletePlan", a.iccid, a.id)
        elif cmd == "mode":
            paths = [m["path"] for m in request("Status")["modems"]]
            path = a.modem or (paths[0] if len(paths) == 1 else None)
            if path not in paths:
                raise ValueError("请使用 status 查看基带，并用 --modem 指定")
            set_mode(path, a.mode)
            data = None
        else:
            data = request(cmd.capitalize())
        print(json.dumps(data, ensure_ascii=False, indent=2) if a.json else render(cmd, data))
        return 1 if cmd == "status" and data["error"] else 0
    except (ValueError, OverflowError, GLib.Error, OSError) as exc:
        print(f"wwan-x1: {exc}", file=sys.stderr)
        return 1
