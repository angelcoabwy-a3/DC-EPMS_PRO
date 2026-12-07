/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — tests/frontend/campus_model.test.js
 * Polish P4-B1: the campus scene is built from the site plan
 * (core/campus_model.js, ADR-026), not from hand-placed boxes.
 * P4-B2: quality governor, bloom, day / night.
 * ════════════════════════════════════════════════════════════════ */
import { describe, it, expect } from 'vitest';
import { readFileSync, existsSync } from 'node:fs';
import { resolve } from 'node:path';

import { __campus_test__ as C } from '/assets/js/core/campus_model.js';
import { __mc_test__ } from '/assets/js/views/mission_control.js';

const ROOT = resolve(__dirname, '../..');
const MC = readFileSync(resolve(ROOT, 'frontend/assets/js/views/mission_control.js'), 'utf8');

function payload() {
    return {
        lot: { w: 500, d: 250 },
        buildable: { x: 9, y: 15, w: 482, d: 226 },
        buildings: [
            { id: 'building_a', label: 'Building A', phase: 1, rect: { x: 30, y: 70, w: 60, d: 50 } },
            { id: 'building_b', label: 'Building B', phase: 1, rect: { x: 115, y: 70, w: 60, d: 50 } },
            { id: 'building_c', label: 'Building C', phase: 1, rect: { x: 30, y: 22, w: 45, d: 25 } },
            { id: 'building_d', label: 'Building D', phase: 2, rect: { x: 300, y: 90, w: 100, d: 70 } },
        ],
        areas: [
            { id: 'utility_sub_p1', label: '27.5 kV', phase: 1, rect: { x: 200, y: 160, w: 45, d: 35 } },
            { id: 'substation_35kv', label: '35 kV', phase: 2, rect: { x: 430, y: 90, w: 50, d: 70 } },
            { id: 'parking', label: 'Parking', phase: 1, rect: { x: 90, y: 18, w: 90, d: 30 } },
        ],
        units: [
            { id: 'g1', kind: 'generator', phase: 1, path: 'a', rect: { x: 30, y: 140, w: 4, d: 14 } },
            { id: 'g2', kind: 'generator', phase: 1, path: 'b', rect: { x: 121, y: 140, w: 4, d: 14 } },
            { id: 'b1', kind: 'bess', phase: 2, path: 'a', rect: { x: 410, y: 172, w: 2.5, d: 9 } },
            { id: 'x1', kind: 'unknown', phase: 2, path: 'a', rect: { x: 1, y: 1, w: 1, d: 1 } },
        ],
    };
}

describe('P4-B1 — plan to world mapping', () => {
    it('centres the lot, scales metres, and maps north to -z', () => {
        const lot = { w: 500, d: 250 };
        const k = C.M_TO_WORLD;
        // A 10 x 10 m square at the lot centre sits on the origin.
        const c = C.toWorldBox({ x: 245, y: 120, w: 10, d: 10 }, lot);
        expect(c.cx).toBeCloseTo(0);
        expect(c.cz).toBeCloseTo(0);
        expect(c.sx).toBeCloseTo(10 * k);
        // Something further north has a smaller (more negative) z.
        const n = C.toWorldBox({ x: 245, y: 200, w: 10, d: 10 }, lot);
        expect(n.cz).toBeLessThan(c.cz);
        // Something further east has a larger x.
        const e = C.toWorldBox({ x: 400, y: 120, w: 10, d: 10 }, lot);
        expect(e.cx).toBeGreaterThan(c.cx);
    });

    it('fits the lot at any aspect (wide and phone canvases)', () => {
        const fit = C.isoExtent(100, 50);
        for (const aspect of [16 / 9, 900 / 540, 440 / 240, 1]) {
            const vs = C.fitViewSize(fit, aspect);
            expect(vs * aspect, `width at ${aspect}`).toBeGreaterThanOrEqual(fit.w);
            expect(vs, `height at ${aspect}`).toBeGreaterThanOrEqual(fit.h);
        }
        expect(C.fitViewSize(fit, NaN)).toBeGreaterThan(0);
    });
});

describe('P4-B1 — buildCampus', () => {
    it('keeps the four drill targets of the home campus', () => {
        const c = C.buildCampus(payload());
        const drill = c.boxes.filter((b) => b.drillId).map((b) => b.drillId).sort();
        expect(drill).toEqual(['building_a', 'building_b', 'building_d', 'yard']);
        for (const k of ['building_a', 'building_b', 'building_d', 'yard']) {
            expect(c.anchors[k], k).not.toBeNull();
            expect(c.anchors[k].y).toBeGreaterThan(0);
        }
    });

    it('counts units from the plan payload and ignores unknown kinds', () => {
        const c = C.buildCampus(payload());
        expect(c.counts).toEqual({ generators: 2, bess: 1 });
        expect(c.units.generator.map((u) => u.path).sort()).toEqual(['a', 'b']);
    });

    it('animates Phase 1 flows only; Building D flow is a design line', () => {
        const c = C.buildCampus(payload());
        const byId = Object.fromEntries(c.flows.map((f) => [f.id, f]));
        expect(byId['flow-a'].design).toBe(false);
        expect(byId['flow-b'].design).toBe(false);
        expect(byId['flow-d'].design).toBe(true);
    });

    it('heights are presentation values, taller for Building D', () => {
        const c = C.buildCampus(payload());
        const h = Object.fromEntries(c.boxes.map((b) => [b.id, b.h]));
        expect(h.building_d).toBeGreaterThan(h.building_a);
        expect(h.building_a).toBeGreaterThan(h.building_c);
        expect(h.parking).toBeLessThan(h.building_c);
    });

    it('returns null for an unusable payload (the view keeps its fallback)', () => {
        expect(C.buildCampus(null)).toBeNull();
        expect(C.buildCampus({})).toBeNull();
        expect(C.buildCampus({ lot: { w: 0, d: 10 }, buildings: [] })).toBeNull();
    });

    it('skips objects with a broken rectangle instead of throwing', () => {
        const p = payload();
        p.buildings.push({ id: 'bad', phase: 1, rect: { x: 1, y: 1, w: -5, d: 2 } });
        p.areas.push({ id: 'bad2', phase: 1, rect: { x: 'a', y: 1, w: 2, d: 2 } });
        const c = C.buildCampus(p);
        expect(c.boxes.some((b) => b.id === 'bad' || b.id === 'bad2')).toBe(false);
    });
});

describe('P4-B1 — Mission Control campus wiring (source fences)', () => {
    it('reads the site plan and keeps a legacy fallback', () => {
        expect(MC).toContain("fetch(`${API_BASE}/api/design/site-plan`)");
        expect(MC).toContain('buildCampus(');
        expect(MC).toMatch(/if \(_campus\) return _buildCampusScene/);
    });

    it('renders the static shadow map once, not every frame', () => {
        expect(MC).toContain('_renderer.shadowMap.autoUpdate = false');
    });

    it('escapes tooltip text now that labels come from the API', () => {
        expect(MC).toMatch(/function _esc\(s\) \{ return escapeHTML\(/);
    });
});

// ════════════════════════════════════════════════════════════════
//  P4-B2: quality governor, day / night
// ════════════════════════════════════════════════════════════════

describe('P4-B2 — quality levels and start level', () => {
    it('HIGH has bloom, LOW drops shadows and resolution', () => {
        expect(C.campusQuality(2)).toMatchObject({ bloom: true, shadows: true, label: 'HIGH' });
        expect(C.campusQuality(1)).toMatchObject({ bloom: false, shadows: true, label: 'MEDIUM' });
        expect(C.campusQuality(0)).toMatchObject({ bloom: false, shadows: false, pixelRatio: 1, label: 'LOW' });
    });

    it('phones and touch screens start at MEDIUM (iPhone not measured)', () => {
        expect(C.initialQualityLevel({ width: 1920 })).toBe(2);
        expect(C.initialQualityLevel({ width: 440 })).toBe(1);
        expect(C.initialQualityLevel({ width: 1920, coarsePointer: true })).toBe(1);
    });

    it('day / night toggle and palettes', () => {
        expect(C.nextMode('night')).toBe('day');
        expect(C.nextMode('day')).toBe('night');
        expect(C.nextMode(undefined)).toBe('day');
        for (const m of ['night', 'day']) {
            for (const k of ['skyTop', 'skyBottom', 'ground', 'lot', 'pad', 'substation', 'bloomStrength', 'bloomThreshold']) {
                expect(C.MODES[m][k], `${m}.${k}`).toBeDefined();
            }
        }
        // Night glows (low threshold), day barely does.
        expect(C.MODES.night.bloomThreshold).toBeLessThan(C.MODES.day.bloomThreshold);
    });
});

describe('P4-B2 — governor in the render loop', () => {
    function feed(fps, seconds, t0 = 1000) {
        // One frame every 1000/fps ms, for `seconds` seconds.
        let t = t0;
        __mc_test__.governTick(t);
        const step = 1000 / fps;
        for (let i = 0; i < Math.ceil(fps * seconds); i++) { t += step; __mc_test__.governTick(t); }
        return t;
    }

    it('drops one level after two slow seconds, not after one', () => {
        __mc_test__.reset();
        __mc_test__.setComposerForTest({});
        let t = feed(20, 1.05);
        expect(__mc_test__.getQuality().level).toBe(2);
        feed(20, 1.05, t);
        expect(__mc_test__.getQuality().level).toBe(1);
        __mc_test__.reset();
    });

    it('keeps HIGH at 60 fps', () => {
        __mc_test__.reset();
        __mc_test__.setComposerForTest({});
        feed(60, 3.2);
        expect(__mc_test__.getQuality().level).toBe(2);
        __mc_test__.reset();
    });

    it('post-processing addons are loaded on demand from vendored files', () => {
        for (const url of Object.values(__mc_test__.FX_ADDONS)) {
            expect(existsSync(resolve(ROOT, 'frontend' + url)), url).toBe(true);
        }
        // Not statically imported: the mocked three.js in other tests must not
        // have to provide what the addons touch at import time.
        expect(MC).not.toMatch(/^import .*three-addons/m);
    });
});
