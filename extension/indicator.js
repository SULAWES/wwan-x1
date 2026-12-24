import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';

import {PACKAGE_VERSION} from 'resource:///org/gnome/shell/misc/config.js';
import {BarLevel} from 'resource:///org/gnome/shell/ui/barLevel.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const shellMajor = Number.parseInt(PACKAGE_VERSION, 10);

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
    const hasDbm = Number.isFinite(modem.dbm?.value);
    // Without dBm, keep showing the last percentage; the text marks its age.
    if (Number.isFinite(modem.quality) && (modem.quality_recent || !hasDbm))
        bars = [20, 40, 60, 80].filter(limit => modem.quality >= limit).length;
    else if (hasDbm) {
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

function modeSummary(mode, description) {
    if (modes.has(mode))
        return modes.get(mode);
    const preferred = description.match(/（优先 ([^）]+)）$/);
    if (preferred)
        return `${preferred[1]} 优先`;
    return description.includes(' / ') ? '多制式' : description;
}

function timeToExpiry(end) {
    // Compare local calendar dates, including across daylight-saving changes.
    const now = new Date();
    const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
    const days = (Date.parse(`${end}T00:00:00Z`) - today) / 86400000;
    if (days === 0)
        return '今天到期';
    return days > 0 ? `${days} 天后到期` : '';
}

function column(styleClass) {
    return new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: styleClass});
}

function caption(text = '') {
    return new St.Label({text, style_class: 'wwan-x1-caption', opacity: 190, y_align: Clutter.ActorAlign.CENTER});
}

function section(menu) {
    const item = new PopupMenu.PopupBaseMenuItem({
        reactive: false, can_focus: false, style_class: 'wwan-x1-section',
    });
    const box = column('wwan-x1-section-body');
    box.x_expand = true;
    item.add_child(box);
    menu.addMenuItem(item);
    return box;
}

function separator(menu) {
    const item = new PopupMenu.PopupSeparatorMenuItem();
    item.add_style_class_name('wwan-x1-separator');
    menu.addMenuItem(item);
    return item;
}

function rateColumn(box, title) {
    const cell = column('wwan-x1-rate-column');
    cell.x_expand = true;
    cell.add_child(caption(title));
    const value = new St.Label({style_class: 'wwan-x1-rate-value'});
    cell.add_child(value);
    box.add_child(cell);
    return value;
}

function row(box, title) {
    const line = new St.BoxLayout({style_class: 'wwan-x1-row'});
    line.add_child(caption(title));
    const value = new St.Label({x_expand: true, x_align: Clutter.ActorAlign.END});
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
        const header = new St.BoxLayout({style_class: 'wwan-x1-row'});
        this._headerIcon = new St.Icon({style_class: 'wwan-x1-signal-icon', y_align: Clutter.ActorAlign.CENTER});
        header.add_child(this._headerIcon);
        const identity = column('wwan-x1-identity');
        identity.x_expand = true;
        this._heading = new St.Label({style_class: 'wwan-x1-heading'});
        identity.add_child(this._heading);
        this._subtitle = new St.BoxLayout();
        this._operator = caption();
        this._operator.clutter_text.set_ellipsize(Pango.EllipsizeMode.END);
        this._state = caption();
        this._state.clutter_text.set_ellipsize(Pango.EllipsizeMode.NONE);
        this._subtitle.add_child(this._operator);
        this._subtitle.add_child(this._state);
        identity.add_child(this._subtitle);
        header.add_child(identity);
        this._technology = column('wwan-x1-identity');
        this._technology.y_align = Clutter.ActorAlign.CENTER;
        this._radio = new St.Label({style_class: 'wwan-x1-heading', x_align: Clutter.ActorAlign.END});
        this._technology.add_child(this._radio);
        this._access = caption();
        this._access.add_style_class_name('wwan-x1-access');
        this._access.x_align = Clutter.ActorAlign.END;
        this._access.clutter_text.set_line_wrap(true);
        this._access.clutter_text.set_ellipsize(Pango.EllipsizeMode.NONE);
        this._access.clutter_text.set_line_alignment(Pango.Alignment.RIGHT);
        this._technology.add_child(this._access);
        header.add_child(this._technology);
        network.add_child(header);

        this._network = column('wwan-x1-group');
        network.add_child(this._network);
        const rates = new St.BoxLayout({style_class: 'button wwan-x1-rates'});
        rates.layout_manager.homogeneous = true;
        this._download = rateColumn(rates, '下载速率');
        this._upload = rateColumn(rates, '上传速率');
        this._network.add_child(rates);
        const details = column('wwan-x1-rows');
        this._signal = row(details, '信号强度');
        this._ipv4 = row(details, 'IPv4');
        this._ipv6 = row(details, 'IPv6');
        // A full IPv6 address rarely fits; keep both ends. The app shows it in full.
        this._ipv6.clutter_text.set_line_wrap(false);
        this._ipv6.clutter_text.set_ellipsize(Pango.EllipsizeMode.MIDDLE);
        this._network.add_child(details);

        this._divider = separator(this.menu);
        const plan = section(this.menu);
        this._planItem = plan.get_parent();
        this._planTitle = caption();
        plan.add_child(this._planTitle);
        this._plan = column('wwan-x1-rows');
        plan.add_child(this._plan);
        const balance = new St.BoxLayout({style_class: 'wwan-x1-row'});
        this._remaining = new St.Label({x_expand: true, style_class: 'wwan-x1-balance'});
        balance.add_child(this._remaining);
        balance.add_child(caption('剩余流量'));
        this._plan.add_child(balance);
        this._progress = new BarLevel({style_class: 'slider wwan-x1-progress', x_expand: true, accessible_name: '套餐用量进度'});
        this._plan.add_child(this._progress);
        const usage = new St.BoxLayout({style_class: 'wwan-x1-row'});
        this._used = caption();
        this._used.x_expand = true;
        this._timeLeft = caption();
        usage.add_child(this._used);
        usage.add_child(this._timeLeft);
        this._plan.add_child(usage);
        this._expiry = caption();
        this._plan.add_child(this._expiry);

        this._modeDivider = separator(this.menu);
        this._modeMenu = new PopupMenu.PopupSubMenuMenuItem('网络模式');
        this._modeValue = caption();
        this._modeValue.add_style_class_name('wwan-x1-mode-value');
        this._modeMenu.insert_child_below(this._modeValue, this._modeMenu.get_last_child());
        this.menu.addMenuItem(this._modeMenu);
        this._modeDetail = new PopupMenu.PopupMenuItem('', {
            reactive: false, can_focus: false, style_class: 'wwan-x1-mode-info',
        });
        this._modeDetail.label.add_style_class_name('wwan-x1-mode-detail');
        this._modeDetail.label.opacity = 190;
        this._modeDetail.label.clutter_text.set_line_wrap(true);
        this._modeDetail.label.clutter_text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR);
        this._modeDetail.label.clutter_text.set_ellipsize(Pango.EllipsizeMode.NONE);
        this._modeMenu.menu.addMenuItem(this._modeDetail);
        this._options = new Map();
        for (const [key, label] of modes) {
            const item = this._modeMenu.menu.addAction(label, () => changeMode(this._modem, key));
            this._options.set(key, item);
        }
        separator(this.menu);
        this.menu.addAction('打开 wwan-x1', openApp, 'network-cellular-symbolic');
        this.showStatus(null, '正在读取移动网络状态…');
    }

    showStatus(modem, message = '') {
        this._modem = modem;
        const connected = modem?.state === '已连接' || Boolean(modem?.interfaces?.length);
        this._icon.icon_name = modem ? signalIcon(modem) : 'network-cellular-offline-symbolic';
        this._headerIcon.icon_name = this._icon.icon_name;
        const plan = modem?.plan;
        this._summary.text = [shortTechnology(modem?.technology), plan ? bytes(plan.remaining) : '']
            .filter(Boolean).join('  ');
        this._summary.visible = Boolean(this._summary.text);
        this._network.visible = Boolean(modem);
        this._subtitle.visible = Boolean(modem);
        this._technology.visible = Boolean(modem);
        this._divider.visible = Boolean(modem);
        this._planItem.visible = Boolean(modem);
        this._modeMenu.visible = Boolean(modem?.modes?.some(key => modes.has(key)));
        this._modeDivider.visible = this._modeMenu.visible;
        if (!this._modeMenu.visible)
            this._modeMenu.menu.close(shellMajor >= 51 ? {animate: false} : false);
        if (!modem) {
            this._heading.text = message;
            this.accessible_name = `wwan-x1 · ${message}`;
            return;
        }

        const sim = modem.name || (modem.iccid ? `${modem.kind || 'SIM'} ····${modem.iccid.slice(-4)}` : '未识别 SIM 卡');
        const state = connected ? '已连接' : `未连接 · ${modem.state}`;
        this._heading.text = sim;
        this.accessible_name = [sim, state, this._summary.text].filter(Boolean).join(' · ');
        this._operator.text = modem.network || modem.operator || '未知运营商';
        this._state.text = ` · ${state}`;
        this._radio.text = shortTechnology(modem.technology) || '未知';
        this._access.visible = Boolean(modem.technology?.includes(' / '));
        if (this._access.visible)
            this._access.text = modem.technology;
        const reading = modem.dbm;
        if (reading)
            this._signal.text = `${reading.value} dBm · ${reading.metric}`;
        else if (Number.isFinite(modem.quality))
            this._signal.text = `${modem.quality}%${modem.quality_recent ? '' : '（上次读数）'}`;
        else
            this._signal.text = '暂无读数';
        this._download.text = `↓ ${rate(connected ? modem.rx_rate : null)}`;
        this._upload.text = `↑ ${rate(connected ? modem.tx_rate : null)}`;
        this._ipv4.text = connected && modem.ipv4.length ? modem.ipv4.join('\n') : '—';
        this._ipv6.text = connected && modem.ipv6.length ? modem.ipv6.join('\n') : '—';
        this._planTitle.text = plan ? '当前套餐' : '暂无生效套餐';
        this._plan.visible = Boolean(plan);
        if (plan) {
            this._used.text = `已用 ${bytes(plan.used)} / ${bytes(plan.quota)}`;
            this._progress.value = Math.min(1, Math.max(0, plan.used / plan.quota));
            const [amount, unit] = bytes(plan.remaining).split(' ');
            this._remaining.clutter_text.set_markup(`${amount} <small>${unit}</small>`);
            this._expiry.text = `有效至 ${plan.end}`;
            this._timeLeft.text = timeToExpiry(plan.end);
        }

        const description = modem.mode_description || '未知';
        this._modeValue.text = modeSummary(modem.mode, description);
        this._modeDetail.label.text = `当前 · ${description}`;
        this._modeMenu.accessible_name = `网络模式 · ${this._modeValue.text}`;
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
