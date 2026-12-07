/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — tests/frontend/campus_model.test.js
 * Polish P4-B1: the campus scene is built from the site plan
 * (core/campus_model.js, ADR-026), not from hand-placed boxes.
 * ════════════════════════════════════════════════════════════════ */
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { __campus_test__ as C } from '/assets/js/core/campus_model.js';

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
