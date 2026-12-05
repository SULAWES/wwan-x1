import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';

import {BarLevel} from 'resource:///org/gnome/shell/ui/barLevel.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const modes = new Map([
    ['auto', '自动'], ['prefer-5g', '5G 优先'], ['4g-only', '仅 4G'],
]);

function bytes(value) {
    for (const unit of ['B', 'KB', 'MB', 'GB', 'TB', 'PB', 'EB']) {
        if (value < 1000 || unit === 'EB')
            return `${Number(value.toFixed(value < 10 ? 2 : 1))} ${unit}`;
        value /= 1000;
    }
}

function rate(value) {
    return Number.isFinite(value) ? `${bytes(value)}/s` : '—';
}

function signalIcon(modem) {
    const levels = ['none', 'weak', 'ok', 'good', 'excellent'];
    let bars = 0;
    if (modem.quality_recent && Number.isFinite(modem.quality))
        bars = [20, 40, 60, 80].filter(limit => modem.quality >= limit).length;
    else if (Number.isFinite(modem.dbm?.value)) {
        const limits = modem.dbm.metric === 'RSRP' ? [-120, -110, -100, -90] : [-110, -100, -90, -80];
        bars = limits.filter(limit => modem.dbm.value >= limit).length;
    }
    return `network-cellular-signal-${levels[bars]}-symbolic`;
}

function shortTechnology(technology) {
    if (!technology || technology === '未知')
        return '';
    const names = technology.split(' / ');
    if (names.includes('5G NR'))
        return '5G';
    return names.at(-1);
}

function expiry(end) {
    // Compare local calendar dates, including across daylight-saving changes.
    const now = new Date();
    const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
    const days = (Date.parse(`${end}T00:00:00Z`) - today) / 86400000;
    if (days === 0)
        return `${end} · 今天到期`;
    return days > 0 ? `${end} · ${days} 天后到期` : end;
}

function section(menu) {
    const item = new PopupMenu.PopupBaseMenuItem({
        reactive: false, can_focus: false, style_class: 'wwan-x1-section',
    });
    const box = new St.BoxLayout({
        orientation: Clutter.Orientation.VERTICAL, x_expand: true, style_class: 'wwan-x1-details',
    });
    item.add_child(box);
    menu.addMenuItem(item);
    return box;
}

function row(box, title) {
    const line = new St.BoxLayout({style_class: 'wwan-x1-row'});
    line.add_child(new St.Label({text: title, x_expand: true}));
    const value = new St.Label({x_align: Clutter.ActorAlign.END});
    value.clutter_text.set_line_wrap(true);
    value.clutter_text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR);
    value.clutter_text.set_ellipsize(Pango.EllipsizeMode.NONE);
    value.clutter_text.set_line_alignment(Pango.Alignment.RIGHT);
    line.add_child(value);
    box.add_child(line);
    return value;
}

export const Indicator = GObject.registerClass(class WwanIndicator extends PanelMenu.Button {
    _init(changeMode, openApp) {
        super._init(0.5, 'wwan-x1');
        const panel = new St.BoxLayout({style_class: 'panel-status-menu-box'});
        this._icon = new St.Icon({style_class: 'system-status-icon'});
        this._summary = new St.Label({y_align: Clutter.ActorAlign.CENTER});
        panel.add_child(this._icon);
        panel.add_child(this._summary);
        this.add_child(panel);

        const network = section(this.menu);
        this._heading = new St.Label({style_class: 'wwan-x1-heading'});
        network.add_child(this._heading);
        this._network = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'wwan-x1-details'});
        network.add_child(this._network);
        this._operator = row(this._network, '接入运营商');
        this._radio = row(this._network, '网络制式');
        this._signal = row(this._network, '信号强度');
        this._rates = row(this._network, '实时速率');
        this._ipv4 = row(this._network, 'IPv4');
        this._ipv6 = row(this._network, 'IPv6');

        this._divider = new PopupMenu.PopupSeparatorMenuItem();
        this.menu.addMenuItem(this._divider);
        const plan = section(this.menu);
        this._planItem = plan.get_parent();
        this._planTitle = new St.Label({style_class: 'wwan-x1-heading'});
        plan.add_child(this._planTitle);
        this._plan = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'wwan-x1-details'});
        plan.add_child(this._plan);
        this._used = row(this._plan, '本周期已用');
        this._progress = new BarLevel({style_class: 'slider', x_expand: true, accessible_name: '套餐用量进度'});
        this._plan.add_child(this._progress);
        this._remaining = row(this._plan, '剩余流量');
        this._expiry = row(this._plan, '有效至');

        this._modeMenu = new PopupMenu.PopupSubMenuMenuItem('网络模式');
        this.menu.addMenuItem(this._modeMenu);
        this._options = new Map();
        for (const [key, label] of modes) {
            const item = this._modeMenu.menu.addAction(label, () => changeMode(this._modem, key));
            this._options.set(key, item);
        }
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this.menu.addAction('打开 wwan-x1', openApp, 'network-cellular-symbolic');
        this.showStatus(null, '正在读取移动网络状态…');
    }

    showStatus(modem, message = '') {
        this._modem = modem;
        const connected = modem?.state === '已连接' || Boolean(modem?.interfaces?.length);
        this._icon.icon_name = modem ? signalIcon(modem) : 'network-cellular-offline-symbolic';
        const plan = modem?.plan;
        this._summary.text = [shortTechnology(modem?.technology), plan ? bytes(plan.remaining) : '']
            .filter(Boolean).join('  ');
        this._summary.visible = Boolean(this._summary.text);
        this._network.visible = Boolean(modem);
        this._divider.visible = Boolean(modem);
        this._planItem.visible = Boolean(modem);
        this._modeMenu.visible = Boolean(modem?.modes?.some(key => modes.has(key)));
        if (!this._modeMenu.visible)
            this._modeMenu.menu.close(false);
        if (!modem) {
            this._heading.text = message;
            this.accessible_name = `wwan-x1 · ${message}`;
            return;
        }

        const sim = modem.name || (modem.iccid ? `${modem.kind || 'SIM'} ····${modem.iccid.slice(-4)}` : '未识别 SIM 卡');
        const state = connected ? '已连接' : `未连接 · ${modem.state}`;
        this._heading.text = `${sim}　${state}`;
        this.accessible_name = [sim, state, this._summary.text].filter(Boolean).join(' · ');
        this._operator.text = modem.network || modem.operator || '未知';
        this._radio.text = modem.technology || '未知';
        const reading = modem.dbm;
        this._signal.text = reading ? `${reading.value} dBm · ${reading.metric}` : '暂无 dBm 读数';
        if (!reading && Number.isFinite(modem.quality))
            this._signal.text += ` · ${modem.quality}%${modem.quality_recent ? '' : '（上次）'}`;
        this._rates.text = `↓ ${rate(connected ? modem.rx_rate : null)}　↑ ${rate(connected ? modem.tx_rate : null)}`;
        this._ipv4.text = connected && modem.ipv4.length ? modem.ipv4.join('\n') : '—';
        this._ipv6.text = connected && modem.ipv6.length ? modem.ipv6.join('\n') : '—';
        this._planTitle.text = plan ? '当前套餐' : '暂无生效套餐';
        this._plan.visible = Boolean(plan);
        if (plan) {
            this._used.text = `${bytes(plan.used)} / ${bytes(plan.quota)}`;
            this._progress.value = Math.min(1, Math.max(0, plan.used / plan.quota));
            this._remaining.text = bytes(plan.remaining);
            this._expiry.text = expiry(plan.end);
        }

        for (const [key, option] of this._options) {
            option.visible = modem.modes.includes(key);
            option.setOrnament(key === modem.mode ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
            option.sensitive = key !== modem.mode;
        }
    }

    setModeBusy(busy) {
        this._modeMenu.sensitive = !busy;
    }
});
