# wwan-x1

Fedora Workstation / GNOME 上的移动宽带监控器。系统服务按 SIM 的 ICCID 和实际接入运营商的 MCC/MNC 记录本机流量。GTK 桌面和命令行读取同一份 SQLite 统计，关掉窗口后仍继续计量。

## 在 Fedora 上安装

需要 Python 3.10 或更新版本、GTK 4、Libadwaita 1.7 或更新版本，以及发行版提供的 PyGObject。以下命令在仓库根目录执行。

```sh
sudo dnf install make python3 python3-gobject gtk4 libadwaita polkit ModemManager NetworkManager
sudo make install
sudo systemctl daemon-reload
sudo systemctl reload dbus.service
sudo systemctl enable --now wwan-x1.service
systemctl --user daemon-reload
systemctl --user enable --now wwan-x1-notify.timer
wwan-x1 gui
```

也可以从 GNOME 应用菜单打开「wwan-x1」。采集服务随系统启动。通知定时器在用户的图形会话中运行。系统数据库位于 `/var/lib/wwan-x1/usage.sqlite3`。活动本地会话通过系统 D-Bus 查询统计及保存套餐，制式请求由发起操作的用户直接提交给 ModemManager，由系统现有的权限策略授权。

## 可选的 GNOME Shell 顶栏扩展

在 GNOME Shell 50 或 51 中，先按上节安装并启动采集服务，再以当前桌面用户运行以下命令。

```sh
make extension-install
gnome-extensions enable wwan-x1@sulawes.github.io
```

从 GNOME Shell 50 升级到 51 后，如果已安装的旧版扩展提示不兼容，请在新版项目目录中重新运行 `make extension-install`，无需重装采集服务。

如果首次启用时提示找不到扩展，或更新后仍显示旧版，请注销并重新登录 GNOME，再运行启用命令。

顶栏显示信号图标、网络制式和当前套餐的剩余流量。点击可查看 SIM、接入运营商、信号读数、收发速率、IP 地址、本周期套餐进度及到期日。多基带时优先显示已连接的设备。「网络模式」只列出该基带支持的选项，通过现有 CLI 切换。菜单底部可以打开 wwan-x1 主程序。

扩展每三秒异步读取系统 D-Bus 的 `Status()`。休眠时暂停，唤醒后恢复。单独卸载扩展可运行 `make extension-uninstall`。要分发扩展，运行 `make extension-pack`，生成的 ZIP 位于 `dist/wwan-x1@sulawes.github.io.shell-extension.zip`。接收方可以用 `gnome-extensions install --force <ZIP文件>` 安装，再按上面的步骤启用。

## 卸载

关闭应用窗口，在仓库根目录运行 `sudo make uninstall`。它会停止并禁用采集服务，清理程序、桌面入口和服务配置，并在发起 sudo 的用户会话在线时关闭其提醒定时器。删除总线权限配置后，卸载流程会重新加载 D-Bus 配置。其他曾启用提醒的用户可在卸载前运行 `systemctl --user disable --now wwan-x1-notify.timer`。卸载保留 `/var/lib/wwan-x1/usage.sqlite3` 和用户提醒状态，重新安装后可以继续查看历史流量和套餐。`DESTDIR` 卸载只作用于指定的暂存目录。

## 使用

**概览**展示连接状态、归属与接入运营商、漫游、制式、信号、IP 地址和实时收发速率。有多个基带时可以选择当前查看的设备。

**信号强度**完全被动读取自 ModemManager 已发布的 D-Bus 属性。wwan-x1 不主动刷新信号或更改测量配置。dBm 读数取决于 ModemManager 是否提供当前接入制式的扩展信号数据。LTE 与 5G NR 同时接入时优先显示 NR 的 RSRP，其次为 LTE 的 RSRP。缺少可用的 dBm 读数时显示 `SignalQuality` 百分比，历史读数会标明「上次读数」。两者都不可用时显示「暂无读数」。

旧版本可能已启用每 15 秒一次的扩展信号轮询。可用 `mmcli -m any --signal-get` 检查当前配置。确认其他程序也不需要轮询后，可手动执行 `sudo mmcli -m any --signal-setup=0` 关闭轮询。安装、升级、启动和卸载均不会自动执行此操作。

**流量统计**支持按卡和接入运营商筛选，按日或月显示下载、上传和合计。横条的长度表示该时段总用量，相邻行共用同一比例尺。日期使用本地时区，自定义范围含首尾两天。

**SIM 卡**保留已识别的实体卡及 eSIM Profile，支持改名、配置套餐及查看历史套餐。额度和流量按十进制显示，1 GB = 1,000 MB = 1,000,000 KB。输入额度时可写 `1.5 GB`、`500 MB` 或 `250 KB`，省略单位时使用 GB。数据库继续保存字节数，旧套餐的 1 GiB 会显示为 1.07 GB；旧 CLI 参数 `--gib` 仍按 GiB 换算。套餐可以一次性生效，或在有效期内按月重置。月底缺少起始日时取该月最后一天，之后继续按原始日期计算。例如 1 月 31 日开始的套餐在 2 月末和 3 月 31 日重置。每张卡的套餐有效期互不重叠。

在当前套餐旁点击「校准用量」，输入运营商显示的本周期累计已用量。保存后，套餐已用量从该数值继续累加，剩余额度和低流量提醒随之更新。可以向上或向下校准，也可校准为零。校准只对该套餐的当前周期生效，流量统计页和 `usage` 命令始终显示本机原始计量。

桌面提醒每五分钟检查一次。周期剩余额度达到 10% 或更少、套餐进入到期前三天或刚刚过期时会提醒。同一用户的同一条提醒会去重。

在「SIM 卡」页面点击套餐旁的「删除」，核对套餐编号和有效期后确认。命令行可用 `wwan-x1 cards` 查看编号，再运行 `wwan-x1 delete-plan "$ICCID" --id 套餐编号`。删除只移除选中的套餐配置，流量记录、SIM 卡资料及其他套餐均保留。

卡片标题旁的菜单可归档已移出的 SIM 卡。归档后，卡片从默认列表隐藏，套餐提醒暂停，历史流量仍可按卡查询。勾选「仅查看已归档的 SIM 卡」即可查看套餐并手动恢复。采集器在任一卡槽重新识别到同一 ICCID 时也会自动恢复。

同一菜单中的「删除本地记录」会在确认后永久删除该 ICCID 在 wwan-x1 中的资料、套餐、用量校准及全部流量记录。归档和删除前，服务会重新检查当前 SIM 及其他卡槽，仍被识别的卡受到保护。这些操作只修改本机数据库，实体 SIM 卡和 eSIM Profile 均不受影响。

```sh
wwan-x1 status
wwan-x1 cards
wwan-x1 cards --archived
wwan-x1 archive-card "$ICCID"
wwan-x1 restore-card "$ICCID"
wwan-x1 --json usage --start 2026-01-01 --end 2026-03-31 --group month
wwan-x1 usage --sim "$ICCID" --operator 46001
wwan-x1 rename "$ICCID" "旅行卡"
wwan-x1 plan "$ICCID" --quota 20GB --start 2026-01-31 --end 2026-12-31 --cycle monthly
wwan-x1 calibrate-plan "$ICCID" --id 1 --used 750MB
wwan-x1 alerts
wwan-x1 mode prefer-5g
```

将 `ICCID` 设为 `wwan-x1 cards` 显示的卡号。编辑已有套餐时给 `plan` 加上 `--id` 和套餐编号。多基带设备切换制式时，使用 `--modem` 指定 `status` 列出的对象路径。界面和 CLI 使用基带公布的允许制式与首选制式组合。「5G 优先」要求同时允许 4G 和 5G 且明确首选 5G。「自动」要求基带公布覆盖其制式且无首选项的组合。

运行 `wwan-x1 delete-card "$ICCID"` 会在终端中要求确认。脚本可用 `--yes` 明确确认删除。D-Bus 的 `Cards()` 保留完整列表，并返回每张卡的 `archived` 和 `recognized` 状态。写操作 `ArchiveCard(iccid)`、`RestoreCard(iccid)` 和 `DeleteCard(iccid, confirmed)` 沿用现有的配置权限。

## 计量口径

采集器每三秒读取已连接数据承载对应的 Linux 接口字节计数器，并监听换卡、承载变化、ModemManager 重启和系统休眠事件。同一 SIM、承载及接口实例上的计数连续时，跨接入运营商的采样区间全部计入该卡的 `unknown`，下一个归属明确的区间按新运营商记录。运营商代码暂缺时也记录为 `unknown`。同一接口的多个承载会合并计数。无法唯一归属的接口会跳过。

收到休眠通知或服务正常停止时，采集器会尝试读取最后一次有效增量。服务启动、接口重建、计数器回退或唤醒后的首个样本用于建立基线。在这些边界可能少计一个采样间隔，服务停止期间无法补算。跨本地午夜的正常采样按时间比例分到两天。历史单位为自然日，运营商账单可能采用不同口径。能识别的 eSIM Profile 取决于 ModemManager 暴露的 ICCID，曾经识别的 Profile 会保留在卡列表中。

## 工程结构与验证

| 路径 | 职责 |
| --- | --- |
| `src/wwan_x1/hardware.py`、`radio.py` | ModemManager 与 NetworkManager 适配、网络模式及信号 |
| `src/wwan_x1/meter.py`、`storage.py`、`plans.py` | 接口差分、SQLite 汇总、套餐和账期 |
| `src/wwan_x1/service.py`、`api.py` | 系统采集进程和 D-Bus 接口 |
| `src/wwan_x1/ui/`、`cli.py`、`notify.py` | GTK 页面、命令行及桌面提醒 |
| `data/`、`bin/` | systemd 单元、桌面入口、总线策略及启动脚本 |
| `tests/` | 模式选择、链路归属、跨日计量、套餐和持久化回归测试 |

```sh
make test
PYTHONPATH=src python3 -m wwan_x1 --help
make install DESTDIR=/tmp/wwan-x1-package
```

查看采集服务日志可运行 `journalctl -u wwan-x1.service -b`。桌面提醒日志可通过 `journalctl --user -u wwan-x1-notify.service -b` 查看。
