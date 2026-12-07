/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — tests/frontend/home_p3b.test.js
 * Polish roadmap P3-B (decision D1 = A): Facility Overview home.
 *
 *   - core/router.js: registerAlias keeps #mission-control working
 *     and lands on the home with the home nav entry highlighted.
 *   - views/overview.js: home activation announces epms:home-activated.
 *   - views/mission_control.js: the campus boots once on the first
 *     home activation and does not render while off screen.
 *   - views/home.js: tiles open views through their nav-item; the
 *     DRILL-01 call to action pre-selects, never starts.
 *   - views/power.js: epms:drill-preselect selects a known drill only.
 *   - index.html: campus and bands inside the home view; every tile
 *     link resolves to a nav entry.
 * ════════════════════════════════════════════════════════════════ */
import { describe, it, expect, afterEach, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import {
    registerRoute, registerAlias, resolveRoute, isRegistered, navigateTo,
} from '/assets/js/core/router.js';
import { __overview_test__ } from '/assets/js/views/overview.js';
import { __mc_test__ } from '/assets/js/views/mission_control.js';
import { __home_test__ } from '/assets/js/views/home.js';
import { __power_test__ } from '/assets/js/views/power.js';

const ROOT = resolve(__dirname, '../..');
const html = readFileSync(resolve(ROOT, 'frontend/index.html'), 'utf8');
const css = readFileSync(resolve(ROOT, 'frontend/assets/app.css'), 'utf8');
const nav = html.slice(html.indexOf('<nav class="panel-nav"'), html.indexOf('</nav>'));
const homeStart = html.indexOf('<div class="view" id="view-overview">');
const homeEnd = html.indexOf('<!-- /view-overview -->');
const home = html.slice(homeStart, homeEnd);

afterEach(() => {
    document.body.innerHTML = '';
    vi.restoreAllMocks();
});

describe('P3-B — router alias', () => {
    function mount() {
        document.body.innerHTML = `
            <div class="nav-item" data-route="overview"></div>
            <div class="view" id="view-overview" hidden></div>
            <div class="view" id="view-other"></div>`;
    }

    it('resolves the retired mission-control route to the home', () => {
        const activate = vi.fn();
        registerRoute('overview', { viewId: 'view-overview', activate });
        registerAlias('mission-control', 'overview');
        mount();
        expect(resolveRoute('mission-control')).toBe('overview');
        expect(isRegistered('mission-control'), 'isRegistered').toBe(true);
        expect(navigateTo('mission-control'), 'navigateTo').toBe(true);
        expect(document.getElementById('view-overview').hasAttribute('hidden')).toBe(false);
        expect(document.getElementById('view-other').hasAttribute('hidden'), 'other hidden').toBe(true);
        expect(document.querySelector('.nav-item[data-route="overview"]').classList.contains('active'), 'nav active').toBe(true);
        expect(document.body.dataset.route).toBe('overview');
        expect(activate).toHaveBeenCalled();
    });

    it('ignores a self alias and an empty alias', () => {
        const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
        registerAlias('p3b-self', 'p3b-self');
        registerAlias('', 'overview');
        expect(resolveRoute('p3b-self')).toBe('p3b-self');
        expect(warn).toHaveBeenCalledTimes(2);
    });

    it('leaves unknown routes untouched', () => {
        expect(resolveRoute('p3b-unknown')).toBe('p3b-unknown');
        expect(isRegistered('p3b-unknown')).toBe(false);
    });
});

describe('P3-B — home activation reaches the campus', () => {
    it('overview activation dispatches epms:home-activated', () => {
        vi.spyOn(globalThis, 'fetch').mockResolvedValue({ ok: false, json: async () => ({}) });
        const seen = [];
        const h = (e) => seen.push(e.detail);
        document.addEventListener('epms:home-activated', h);
        __overview_test__.activateHome({ firstActivation: true });
        __overview_test__.activateHome({});
        document.removeEventListener('epms:home-activated', h);
        expect(seen).toEqual([{ firstActivation: true }, { firstActivation: false }]);
    });

    it('the campus boots once, then refreshes', () => {
        __mc_test__.reset();
        const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue({ ok: false, json: async () => ({}) });
        expect(__mc_test__.booted()).toBe(false);
        __mc_test__.onHomeActivated();          // first: _boot() (no canvas here, returns early)
        expect(__mc_test__.booted()).toBe(true);
        expect(fetchSpy).not.toHaveBeenCalled();
        __mc_test__.onHomeActivated();          // next: live-data refresh
        expect(fetchSpy).toHaveBeenCalled();
        __mc_test__.reset();
    });

    it('does not render while the campus is off screen', () => {
        expect(__mc_test__.campusVisible()).toBe(false);           // no wrap at all
        document.body.innerHTML = '<div class="view" hidden><div id="mc-canvas-wrap"></div></div>';
        expect(__mc_test__.campusVisible()).toBe(false);           // home view hidden
    });

    it('breadcrumb home is the Facility Overview, the alias is mission-control', () => {
        expect(__mc_test__.HOME_ROUTE).toBe('overview');
        expect(__mc_test__.HOME_LABEL).toBe('Facility Overview');
        expect(__mc_test__.LEGACY_ROUTE).toBe('mission-control');
    });
});

describe('P3-B — building cards drill on a tap, not on a drag', () => {
    function mount() {
        document.body.innerHTML = '<div class="nav-item" data-route="rack-heatmap"></div>'
            + '<div id="mc-card-a"></div>';
        const clicks = vi.fn();
        document.querySelector('.nav-item[data-route="rack-heatmap"]').addEventListener('click', clicks);
        __mc_test__.injectScene({ buildings: [{ id: 'building_a', displayName: 'Building A · x' }] });
        return { clicks, card: document.getElementById('mc-card-a') };
    }
    afterEach(() => { document.getElementById('mc-breadcrumb')?.remove(); __mc_test__.reset(); });

    it('a press that does not travel drills into the building', () => {
        const { clicks, card } = mount();
        __mc_test__.hudPointerDown({ button: 0, clientX: 100, clientY: 100 }, 'building_a', card);
        __mc_test__.hudPointerUp({ type: 'pointerup', clientX: 103, clientY: 102 });
        expect(clicks).toHaveBeenCalledTimes(1);
    });

    it('a drag beyond the slop does not drill', () => {
        const { clicks, card } = mount();
        __mc_test__.hudPointerDown({ button: 0, clientX: 100, clientY: 100 }, 'building_a', card);
        __mc_test__.hudPointerUp({ type: 'pointerup', clientX: 100 + __mc_test__.TAP_SLOP_PX + 20, clientY: 100 });
        expect(clicks).not.toHaveBeenCalled();
    });

    it('a cancelled pointer and a secondary button do not drill', () => {
        const { clicks, card } = mount();
        __mc_test__.hudPointerDown({ button: 0, clientX: 5, clientY: 5 }, 'building_a', card);
        __mc_test__.hudPointerUp({ type: 'pointercancel', clientX: 5, clientY: 5 });
        __mc_test__.hudPointerDown({ button: 2, clientX: 5, clientY: 5 }, 'building_a', card);
        __mc_test__.hudPointerUp({ type: 'pointerup', clientX: 5, clientY: 5 });
        expect(clicks).not.toHaveBeenCalled();
    });
});

describe('P3-B — home bands (views/home.js)', () => {
    it('a tile link clicks the nav-item of its route', () => {
        document.body.innerHTML = '<div class="nav-item" data-route="cooling"></div>';
        const click = vi.fn();
        document.querySelector('[data-route="cooling"]').addEventListener('click', click);
        expect(__home_test__.go('cooling')).toBe(true);
        expect(click).toHaveBeenCalledTimes(1);
    });

    it('refuses a route that is not a plain route id', () => {
        vi.spyOn(console, 'warn').mockImplementation(() => {});
        document.body.innerHTML = '<div class="nav-item" data-route="cooling"></div>';
        expect(__home_test__.go('cooling"] , .x[a="')).toBe(false);
        expect(__home_test__.go('missing')).toBe(false);
        expect(__home_test__.go('')).toBe(false);
    });

    it('the drill call to action pre-selects, then opens Power & UPS', () => {
        document.body.innerHTML = '<div class="nav-item" data-route="power"></div>';
        const order = [];
        const onPre = (e) => order.push(`pre:${e.detail.drillId}`);
        document.addEventListener('epms:drill-preselect', onPre);
        document.querySelector('[data-route="power"]').addEventListener('click', () => order.push('nav:power'));
        expect(__home_test__.openDrill('DRILL-01')).toBe(true);
        document.removeEventListener('epms:drill-preselect', onPre);
        expect(order).toEqual(['pre:DRILL-01', 'nav:power']);
        expect(__home_test__.DRILL_ROUTE).toBe('power');
    });

    it('refuses a malformed drill id', () => {
        vi.spyOn(console, 'warn').mockImplementation(() => {});
        document.body.innerHTML = '<div class="nav-item" data-route="power"></div>';
        const click = vi.fn();
        document.querySelector('[data-route="power"]').addEventListener('click', click);
        expect(__home_test__.openDrill('DRILL-1; drop')).toBe(false);
        expect(click).not.toHaveBeenCalled();
    });
});

describe('P3-B — Power & UPS honours the pre-selection', () => {
    afterEach(() => {
        __power_test__.setDrills([]);
        __power_test__.stopTraining();
    });

    it('selects a known drill and never starts it', () => {
        __power_test__.setDrills([{ id: 'DRILL-01' }, { id: 'DRILL-02' }]);
        __power_test__.onDrillPreselect({ detail: { drillId: 'DRILL-02' } });
        __power_test__.applyDrillPreselect();
        expect(__power_test__.trSelected()).toBe('DRILL-02');
    });

    it('ignores an unknown drill and a malformed id', () => {
        __power_test__.setDrills([{ id: 'DRILL-01' }]);
        __power_test__.onDrillPreselect({ detail: { drillId: 'DRILL-01' } });
        __power_test__.applyDrillPreselect();
        __power_test__.onDrillPreselect({ detail: { drillId: 'DRILL-99' } });
        __power_test__.applyDrillPreselect();
        expect(__power_test__.trSelected()).toBe('DRILL-01');
        __power_test__.onDrillPreselect({ detail: { drillId: '<x>' } });
        __power_test__.applyDrillPreselect();
        expect(__power_test__.trSelected()).toBe('DRILL-01');
    });

    it('keeps the selection of a running drill', () => {
        __power_test__.setDrills([{ id: 'DRILL-01' }, { id: 'DRILL-02' }]);
        __power_test__.onDrillPreselect({ detail: { drillId: 'DRILL-01' } });
        __power_test__.applyDrillPreselect();
        __power_test__.setTrainingView({ active: true, session: null });
        __power_test__.onDrillPreselect({ detail: { drillId: 'DRILL-02' } });
        __power_test__.applyDrillPreselect();
        expect(__power_test__.trSelected()).toBe('DRILL-01');
    });
});

describe('P3-B — markup', () => {
    it('the Mission Control view and nav entry are gone; the home carries the campus', () => {
        expect(html).not.toContain('id="view-mission-control"');
        expect(nav).not.toContain('data-route="mission-control"');
        expect(home).toContain('id="mc-canvas-wrap"');
        expect(home).toContain('id="kpi-pue"');
        expect(home.indexOf('id="kpi-pue"')).toBeLessThan(home.indexOf('id="mc-canvas-wrap"'));
        expect(home).toMatch(/<h2>Facility Overview <span class="mc-tag mc-tag-sim"/);
    });

    it('bands sit in the home, in order: campus, tiles, drill', () => {
        const campus = home.indexOf('id="mc-canvas-wrap"');
        const tiles = home.indexOf('id="home-capabilities"');
        const drill = home.indexOf('id="home-drill"');
        expect(campus).toBeGreaterThan(0);
        expect(tiles).toBeGreaterThan(campus);
        expect(drill).toBeGreaterThan(tiles);
    });

    it('every tile link opens a route that has a nav entry', () => {
        const routes = [...home.matchAll(/data-home-go="([^"]+)"/g)].map((m) => m[1]);
        expect(routes.length).toBeGreaterThanOrEqual(6);
        for (const r of routes) expect(nav, r).toContain(`data-route="${r}"`);
    });

    it('six tiles, one per program domain, no network tile yet', () => {
        const tiles = [...home.matchAll(/data-home-tile="([a-z]+)"/g)].map((m) => m[1]);
        expect(tiles).toEqual(['electrical', 'cooling', 'bms', 'ot', 'emergency', 'design']);
    });

    it('every class the bands emit has a CSS rule', () => {
        const classes = new Set();
        const re = /class="([^"]+)"/g;
        const bands = home.slice(home.indexOf('id="home-capabilities"'), home.indexOf('<div class="agent-panel">'));
        for (const m of bands.matchAll(re)) m[1].split(/\s+/).forEach((c) => c.startsWith('home-') && classes.add(c));
        expect(classes.size).toBeGreaterThan(8);
        for (const c of classes) expect(css, c).toContain(`.${c}`);
    });

    it('DC-EPMS-086: a dismissed breadcrumb is really hidden', () => {
        expect(css).toMatch(/\.mc-breadcrumb\[hidden\]\s*\{\s*display:\s*none;?\s*\}/);
    });

    it('English UI: no Spanish voltage wording left on the cards', () => {
        expect(html).not.toMatch(/trif&aacute;sico|trifásico/);
    });
});
