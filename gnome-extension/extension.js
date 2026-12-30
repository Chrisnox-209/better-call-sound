import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {PopupBaseMenuItem} from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {Slider} from 'resource:///org/gnome/shell/ui/slider.js';

const VOLUME = 'x-bcs-volume';

export default class VolumeExtension extends Extension {
    enable() {
        // AppIndicators peut recréer l’icône quand l’application redémarre.
        this._boxes = [Main.panel._leftBox, Main.panel._centerBox, Main.panel._rightBox];
        this._watchers = this._boxes.map(box =>
            box.connect('child-added', () => this._queueRefresh()));
        this._queueRefresh();
    }

    _queueRefresh() {
        if (this._idle)
            return;
        this._idle = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._idle = 0;
            this._refresh();
            return GLib.SOURCE_REMOVE;
        });
    }

    _refresh() {
        const icon = Object.values(Main.panel.statusArea).find(
            entry => entry?._indicator?.id === 'better-call-sound');
        const menu = icon?.menu;
        if (!menu?.box)
            return;

        if (this._menu !== menu) {
            this._detach();
            this._menu = menu;
            this._added = menu.box.connect('child-added', () => this._queueRefresh());
            this._destroyed = menu.box.connect('destroy', () => {
                this._menu = null;
                this._row = null;
            });
        }

        // Les autres applications et les anciennes versions gardent leur menu.
        const items = menu._getMenuItems();
        const fallback = items.find(item =>
            item._dbusItem?.propertyGetVariant(VOLUME)?.get_type_string() === '(si)');
        if (!fallback || this._row)
            return;

        const model = fallback._dbusItem;
        const row = new PopupBaseMenuItem({reactive: false, can_focus: false});
        const speaker = new St.Icon({
            icon_name: 'audio-volume-high-symbolic', style_class: 'popup-menu-icon',
        });
        const slider = new Slider(0);
        slider.maximumValue = 1.5;
        slider.overdriveStart = 1;
        slider.accessible_name = 'Volume de sortie';
        slider.set_style('min-width: 130px;');
        const label = new St.Label({
            y_align: Clutter.ActorAlign.CENTER, x_align: Clutter.ActorAlign.END,
            style: 'min-width: 3.8em;',
        });
        row.add_child(speaker);
        row.add_child(slider);
        row.add_child(label);

        let syncing = false;
        let dragging = false;
        let target = '';
        const sync = () => {
            const [device, level] = model.propertyGetVariant(VOLUME).deep_unpack();
            row.visible = Boolean(device);
            if (!device || dragging)
                return;
            target = device;
            syncing = true;
            slider.value = level / 100;
            label.text = `${level} %`;
            syncing = false;
        };
        slider.connect('drag-begin', () => { dragging = true; });
        slider.connect('drag-end', () => {
            dragging = false;
            if (model.propertyGetVariant(VOLUME).deep_unpack()[0] !== target)
                sync();
        });
        slider.connect('notify::value', () => {
            if (syncing || !target)
                return;
            const level = Math.round(slider.value * 100);
            label.text = `${level} %`;
            model.handleEvent('x-bcs-set-volume',
                new GLib.Variant('(si)', [target, level]), global.get_current_time())
                .catch(e => console.warn(`Better Call Sound: ${e.message}`));
        });
        sync();
        this._row = row;
        menu.addMenuItem(row, items.indexOf(fallback));
        const changed = model.connect('property-changed', (_item, prop) => {
            if (prop === VOLUME)
                sync();
        });
        // Le client DBusMenu peut remplacer l’élément lors d’une mise à jour.
        const hidden = fallback.connect('notify::visible', () => fallback.hide());
        let removing = false;
        const destroyed = fallback.connect('destroy', () => {
            removing = true;
            row.destroy();
        });
        row.connect('destroy', () => {
            this._row = null;
            model.disconnect(changed);
            fallback.disconnect(hidden);
            fallback.disconnect(destroyed);
            if (!removing)
                fallback.show();
        });
        fallback.hide();
    }

    _detach() {
        if (this._menu) {
            this._menu.box.disconnect(this._added);
            this._menu.box.disconnect(this._destroyed);
            this._menu = null;
        }
        this._row?.destroy();
        this._row = null;
    }

    disable() {
        this._boxes.forEach((box, i) => box.disconnect(this._watchers[i]));
        this._boxes = null;
        this._watchers = null;
        this._detach();
        if (this._idle)
            GLib.Source.remove(this._idle);
        this._idle = 0;
    }
}
