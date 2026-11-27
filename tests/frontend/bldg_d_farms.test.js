/* Lots 14-15 (2026-11-27): one generator farm per Building D path, sized
 * by ADR-021 rev 3 (2 sections x (12+1) x 3.2 MW, step-up 2 x 80 MVA
 * 1+1), and rectifier groups drawn as 2 x 7 x 5 MW. */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { BLDG_D_DESIGN, farmOfPath, farmSizingText, rectifierText } from '/assets/js/core/bldg_d_design.js';
import { initPowerGrid, tripNode, restoreAll, getGridState, TOPOLOGY } from '/assets/js/core/power_grid.js';
import { mirrorGrid } from '/assets/js/core/plant_mirror.js';
import { getNode, matchesChannel, channelPrefixesFor } from '/assets/js/core/node_registry.js';
import { __power_test__ as pw } from '/assets/js/views/power.js';

describe('bldg_d_design: ADR-021 rev 3 numbers', () => {
    it('farm per path: 2 sections x 13 sets, 12 required each', () => {
        const f = farmOfPath('b');
        expect(f.sets).toBe(26);
        expect(f.sections.map((s) => s.units.length)).toEqual([13, 13]);
        expect(f.installedMw).toBeCloseTo(83.2, 6);
        expect(f.oneOutPerSectionMw).toBeCloseTo(76.8, 6);
        expect(f.sections[1].units[12].id).toBe('B2-G13');
        expect(farmSizingText('a')).toBe('2 sections × (12+1) × 3.2 MW = 26 sets · 83.2 MW');
        expect(rectifierText()).toBe('2 × 7 × 5 MW');
        expect(BLDG_D_DESIGN.stepup).toEqual({ units: 2, mva: 80, redundancy: '1+1' });
        expect(Object.isFrozen(BLDG_D_DESIGN.farm)).toBe(true);
    });
});

describe('What-If DAG: each path has its own farm', () => {
    beforeEach(() => { vi.useFakeTimers(); initPowerGrid(); });
    afterEach(() => { restoreAll(); vi.useRealTimers(); });

    it('topology: farm -> 13.8 kV sections -> step-up -> its own rectifier group', () => {
        expect(TOPOLOGY.gen_farm_d.utils).toEqual(['util_d']);
        expect(TOPOLOGY.gen_farm_d_b.utils).toEqual(['util_d_b']);
        expect(TOPOLOGY.stepup_d.targets).toEqual(['mv_rect_d']);
        expect(TOPOLOGY.stepup_d_b.targets).toEqual(['mv_rect_d_b']);
        expect(TOPOLOGY.mv_rect_d_b.secondary).toBe('stepup_d_b');
    });

    it('utility D-B loss starts farm D-B only', () => {
        tripNode('util_d_b');
        const g = getGridState();
        expect(g.gen_farm_d_b.running).toBe(true);
        expect(g.gen_farm_d.running).toBe(false);
        expect(g.mv_rect_d_b.alive).toBe(true);
        expect(g.mv_rect_d_b.energized_by).toBe('genset');
        expect(g.mv_rect_d.energized_by).toBe('util');
    });

    it('losing farm D-A does not touch path B', () => {
        tripNode('util_d');
        tripNode('gen_farm_d');
        const g = getGridState();
        expect(g.mv_rect_d.alive).toBe(false);
        expect(g.mv_rect_d_b.alive).toBe(true);
        expect(g.hall_d.alive).toBe(true);
    });
});

describe('plant mirror: farm state per path', () => {
    beforeEach(() => { vi.useFakeTimers(); initPowerGrid(); });
    afterEach(() => { restoreAll(); vi.useRealTimers(); });

    const plant = (fa, fb, extraB = {}) => ({
        devices: [], paths: [],
        building_d: {
            load_lost: false,
            paths: [
                { path: 'a', utility_ok: true, input_closed: true, input_live: true, source: 'UTILITY',
                  sscb: 'CLOSED', bus_energized: true, bess_breaker: 'CLOSED', farm: fa },
                { path: 'b', utility_ok: true, input_closed: true, input_live: true, source: 'UTILITY',
                  sscb: 'CLOSED', bus_energized: true, bess_breaker: 'CLOSED', farm: fb, ...extraB },
            ],
        },
    });

    it('farm B on load, farm A standby', () => {
        const g = mirrorGrid(getGridState(),
            plant('STANDBY', 'ON_LOAD', { utility_ok: false, source: 'FARM' }));
        expect(g.gen_farm_d.running).toBe(false);
        expect(g.gen_farm_d_b.running).toBe(true);
        expect(g.gen_farm_d_b.state).toBe('on_load');
        expect(g.stepup_d_b.alive).toBe(true);
        expect(g.stepup_d.alive).toBe(false);
        expect(g.mv_rect_d_b.energized_by).toBe('genset');
    });

    it('cranking is reported per path', () => {
        const g = mirrorGrid(getGridState(), plant('CRANKING', 'STANDBY'));
        expect(g.gen_farm_d.state).toBe('cranking');
        expect(g.gen_farm_d_b.state).toBe('standby');
    });
});

describe('registry and SLD for the path B farm', () => {
    it('path B farm chain is registered; path A never claims a _b channel', () => {
        for (const id of ['gen_farm_d_b', 'mv_bus_d_b', 'stepup_d_b']) expect(getNode(id), id).toBeTruthy();
        expect(matchesChannel('stepup_xfmr_d_b:load_mva', channelPrefixesFor('stepup_d'))).toBe(false);
        expect(matchesChannel('stepup_xfmr_d:load_mva', channelPrefixesFor('stepup_d'))).toBe(true);
    });

    it('standby chain of farm B reads ok; running farm B makes its chain normal', () => {
        document.body.innerHTML = `<div id="view-power"><svg class="pid-svg">
            <g class="sld-node pf-node" data-sld-node="stepup_d_b"><rect class="pf-sym pid-symbol"/></g>
            <g class="sld-node pf-node" data-sld-node="mv_bus_d_b"><rect class="pf-sym pid-symbol"/></g>
        </svg></div>`;
        const sev = (id) => document.querySelector(`[data-sld-node="${id}"] .pid-symbol`).getAttribute('data-sev');
        pw.applyGrid({
            gen_farm_d_b: { type: 'farm', alive: false, running: false, state: 'standby', tripped: false },
            stepup_d_b: { type: 'xfmr', alive: false, tripped: false },
            mv_bus_d_b: { type: 'mvbus', alive: false, tripped: false },
        });
        expect(sev('stepup_d_b')).toBe('ok');
        expect(sev('mv_bus_d_b')).toBe('ok');
        // farm B running but its step-up dead: a real fault, critical
        pw.applyGrid({
            gen_farm_d_b: { type: 'farm', alive: true, running: true, state: 'running', tripped: false },
            stepup_d_b: { type: 'xfmr', alive: false, tripped: false },
            mv_bus_d_b: { type: 'mvbus', alive: true, tripped: false },
        });
        expect(sev('stepup_d_b')).toBe('critical');
        document.body.innerHTML = '';
    });

    it('rectifier groups are labelled with their sections', () => {
        const p2 = pw.buildPhase2Markup();
        expect(p2).toContain('MV RECTIFIER GROUP A · 2 × 7 × 5 MW');
        expect(p2).toContain('MV RECTIFIER GROUP B · 2 × 7 × 5 MW');
    });
});

describe('live texts survive a redraw (lot 14)', () => {
    it('renderFlatSld re-applies the last live Building D numbers', () => {
        pw.reset();
        document.body.innerHTML = '<div id="view-power"><svg class="pid-svg"></svg></div>';
        pw.setP2Live({ 'dc_bus_d_b-v': '799 VDC', 'bess_d-soc': 'SOC 98.0 % · idle' });
        pw.renderFlatSld();
        const t = (k) => document.querySelector(`[data-sld-metric="${k}"]`).textContent;
        expect(t('dc_bus_d_b-v')).toBe('799 VDC');
        expect(t('bess_d-soc')).toBe('SOC 98.0 % · idle');
        pw.reset();
        document.body.innerHTML = '';
    });
});

describe('expanded farm draws only its own riser (lot 14)', () => {
    it('farm B expanded: no path A riser, collector over both sections', () => {
        const { setFarmLod, reset, buildPhase2Markup } = pw;
        try {
            setFarmLod('b');
            const p2 = buildPhase2Markup();
            expect(p2).toContain('section ties not defined in ADR-021');
            expect(p2).toContain('data-sld-node="stepup_d_b"');
            expect(p2).not.toContain('data-sld-node="stepup_d"');
            setFarmLod('a');
            const pa = buildPhase2Markup();
            expect(pa).toContain('data-sld-node="stepup_d"');
            expect(pa).not.toContain('data-sld-node="stepup_d_b"');
        } finally {
            reset();
        }
    });
});
