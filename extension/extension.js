import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as LoginManager from 'resource:///org/gnome/shell/misc/loginManager.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {Indicator} from './indicator.js';

const BUS_NAME = 'org.wwan.X1.Collector1';
const BUS_PATH = '/org/wwan/X1/Collector1';

function readStatus(cancellable) {
    return new Promise((resolve, reject) => {
        Gio.bus_get(Gio.BusType.SYSTEM, cancellable, (_source, result) => {
            try {
                const bus = Gio.bus_get_finish(result);
                bus.call(BUS_NAME, BUS_PATH, BUS_NAME, 'Status', null, new GLib.VariantType('(s)'),
                    Gio.DBusCallFlags.NONE, 7000, cancellable, (connection, reply) => {
                        try {
                            const [json] = connection.call_finish(reply).deepUnpack();
                            resolve(JSON.parse(json));
                        } catch (error) {
                            reject(error);
                        }
                    });
            } catch (error) {
                reject(error);
            }
        });
    });
}

function openApp() {
    try {
        GLib.spawn_async(null, ['wwan-x1', 'gui'], null, GLib.SpawnFlags.SEARCH_PATH, null);
    } catch (error) {
        Main.notifyError('无法打开 wwan-x1', error.message);
    }
}

export default class WwanExtension extends Extension {
    enable() {
        this._indicator = new Indicator((modem, key) => this._changeMode(modem, key), openApp);
        Main.panel.addToStatusArea(this.uuid, this._indicator);
        this._loginManager = LoginManager.getLoginManager();
        this._sleepId = this._loginManager.connect('prepare-for-sleep', (_manager, sleeping) => {
            if (sleeping) {
                this._stop();
                this._indicator.showStatus(null, '采集已暂停');
            } else {
                this._start();
            }
        });
        if (!this._loginManager.preparingForSleep)
            this._start();
    }

    _start() {
        if (this._timer)
            return;
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 3, () => {
            this._refresh();
            return GLib.SOURCE_CONTINUE;
        });
        this._refresh();
    }

    async _refresh() {
        if (!this._timer || this._request)
            return;
        const request = new Gio.Cancellable();
        this._request = request;
        try {
            const status = await readStatus(request);
            if (request.is_cancelled())
                return;
            if (status.error || !Array.isArray(status.modems)) {
                this._indicator.showStatus(null, '采集服务暂不可用');
                return;
            }
            const modem = status.modems.find(m => m.state === '已连接' || m.interfaces?.length)
                ?? status.modems.find(m => m.iccid) ?? status.modems[0];
            this._indicator.showStatus(modem, '未检测到移动宽带基带');
        } catch {
            if (!request.is_cancelled())
                this._indicator.showStatus(null, '采集服务暂不可用');
        } finally {
            if (this._request === request)
                this._request = null;
        }
    }

    _changeMode(modem, key) {
        if (!this._timer || this._process || !modem?.modes.includes(key) || modem.mode === key)
            return;
        try {
            const process = Gio.Subprocess.new(['wwan-x1', 'mode', key, '--modem', modem.path],
                Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_PIPE);
            const cancel = new Gio.Cancellable();
            this._modeCancel = cancel;
            this._process = process;
            this._indicator.setModeBusy(true);
            process.communicate_utf8_async(null, cancel, (child, result) => {
                try {
                    const [, , stderr] = child.communicate_utf8_finish(result);
                    if (!cancel.is_cancelled() && !child.get_successful())
                        Main.notifyError('无法切换网络模式', stderr.trim() || 'wwan-x1 命令执行失败');
                } catch (error) {
                    if (!cancel.is_cancelled())
                        Main.notifyError('无法切换网络模式', error.message);
                } finally {
                    if (this._process === child) {
                        this._process = null;
                        this._modeCancel = null;
                        this._indicator.setModeBusy(false);
                        this._refresh();
                    }
                }
            });
        } catch (error) {
            Main.notifyError('无法切换网络模式', error.message);
        }
    }

    _stop() {
        if (this._timer) {
            GLib.Source.remove(this._timer);
            this._timer = 0;
        }
        this._request?.cancel();
        this._request = null;
        this._modeCancel?.cancel();
        this._modeCancel = null;
        this._process?.force_exit();
        this._process = null;
        this._indicator.setModeBusy(false);
    }

    disable() {
        this._loginManager.disconnect(this._sleepId);
        this._loginManager = null;
        this._stop();
        this._indicator.destroy();
        this._indicator = null;
    }
}
