#!/usr/bin/env python3
"""Skip fullscreen windows and restore their pile membership in private GNOME."""

from pathlib import Path
from runtime_check import run


CHECK = """
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import {AutoTiler} from '../pop-shell@system76.com/auto_tiler.js';
import * as Tags from '../pop-shell@system76.com/tags.js';

function check(condition, message) {
    if (!condition) throw new Error(message);
}
function delay(ms) {
    return new Promise(resolve => GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
        resolve(); return false;
    }));
}
async function wait_for(description, condition) {
    const deadline = GLib.get_monotonic_time() + 3_000_000;
    while (!condition()) {
        check(GLib.get_monotonic_time() < deadline, 'Timed out waiting for ' + description);
        await delay(25);
    }
}

export default class PileFullscreenCheck extends Extension {
    enable() {
        this.original_reset = AutoTiler.prototype.reset_to_pile;
        const test = this;
        AutoTiler.prototype.reset_to_pile = function(ext, ...args) {
            test.ext = ext;
            return test.original_reset.call(this, ext, ...args);
        };
        this.start().catch(error => {
            console.error(error);
            console.log('[pile-fullscreen-check] FAIL ' + error.message);
        });
    }

    async start() {
        await delay(1500);
        Main.overview.hide();
        Gio.Subprocess.new(['gjs', '-m', GLib.getenv('PILE_CHECK_CLIENT')], Gio.SubprocessFlags.NONE);
        let metas;
        await wait_for('mapped clients', () => {
            metas = global.get_window_actors().map(actor => actor.get_meta_window())
                .filter(meta => meta.get_title()?.startsWith('Pile '));
            return metas.length === 3 && metas.every(meta => meta.get_compositor_private()?.mapped);
        });
        Main.panel.statusArea['pop-shell'].menu._getMenuItems()
            .find(item => item.label?.text === 'Reset Windows').activate(null);
        await delay(800);
        const ext = this.ext;
        this.pile = ext.auto_tiler.forest.stacks.get(ext.get_window(metas[0]).stack);
        const window = ext.windows.get(this.pile.active);
        this.fullscreen_window = window;
        const top = () => global.display.sort_windows_by_stacking(metas).at(-1);
        window.activate(false);
        await wait_for('focused pile front', () => window.meta.has_focus() && top() === window.meta);
        window.meta.make_fullscreen();
        await delay(1100);
        check(top() === window.meta, 'Pile covered the fullscreen window on entry');
        this.assert_pile('fullscreen entry', true);

        // The headless compositor has no interactive seat, so deliver focus explicitly.
        const ordinary = ext.windows.get(this.pile.entities[0]);
        const monitor = global.display.get_monitor_geometry(window.meta.get_monitor());
        for (const [name, action] of [
            ['focus', () => { ordinary.activate(false); ext.on_focused(ordinary); }],
            ['rotation', () => { this.pile.reset_cycle(); this.pile.cycle(false); }],
            ['restack', () => this.pile.restack()],
        ]) {
            action();
            await delay(600);
            check(window.rect().eq(monitor), name + ': native fullscreen geometry changed');
            check(top() === ext.windows.get(this.pile.active).meta, name + ': pile front is not on top');
            this.assert_pile(name + ' while sibling stays fullscreen', true);
        }

        window.meta.unmake_fullscreen();
        await delay(1100);
        this.assert_pile('fullscreen restored', false);

        ext.auto_tiler.detach_window(ext, window.entity);
        ext.add_tag(window.entity, Tags.Floating);
        window.meta.make_fullscreen();
        await delay(1100);
        window.meta.unmake_fullscreen();
        await delay(1100);
        check(window.stack === null && !ext.auto_tiler.attached.contains(window.entity) &&
            ext.contains_tag(window.entity, Tags.Floating), 'Fullscreen changed an explicit floating setting');
        console.log('[pile-fullscreen-check] PASS floating window stays floating');
    }

    assert_pile(name, fullscreen) {
        const {ext, pile, fullscreen_window: window} = this;
        check(window.meta.is_fullscreen() === fullscreen, name + ': unexpected fullscreen state');
        if (fullscreen) {
            check(window.stack === null && !ext.auto_tiler.attached.contains(window.entity),
                name + ': fullscreen window is still tiled');
        } else {
            check(ext.auto_tiler.forest.stacks.get(window.stack) === pile,
                name + ': window did not return to its original pile');
        }
        const windows = pile.entities.map(entity => ext.windows.get(entity));
        check(windows.length === (fullscreen ? 2 : 3), name + ': unexpected pile size');
        check(windows.every(window => window.meta.get_compositor_private().visible),
            name + ': pile members are hidden');
        const rects = windows.map(window => window.rect());
        check(rects.every((rect, i) => i === 0 ||
            (rect.x > rects[i - 1].x && rect.y > rects[i - 1].y)), name + ': pile windows overlap');
        check(rects[0].x === pile.rect.x && rects[0].y === pile.rect.y &&
            rects.at(-1).x + rects.at(-1).width === pile.rect.x + pile.rect.width &&
            rects.at(-1).y + rects.at(-1).height === pile.rect.y + pile.rect.height,
            name + ': members did not fill the pile');
        console.log('[pile-fullscreen-check] PASS ' + name);
    }

    disable() {
        AutoTiler.prototype.reset_to_pile = this.original_reset;
    }
}
"""


if __name__ == '__main__':
    run(Path(__file__).with_name('pile-runtime-client.mjs').read_text(), CHECK,
        'pile-fullscreen-check', 6, seconds=20)
