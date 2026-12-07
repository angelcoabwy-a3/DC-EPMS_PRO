/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — tests/frontend/power.test.js
 * ROADMAP V11 T2.1 — verifies the Power SLD view extracted from app.js.
 *
 *   - services/api.js : getTopologyState endpoint.
 *   - views/power.js  : the Kalman-channel -> node-severity mapping,
 *     the topology data-binder, and the Hermes telemetry frame route,
 *     against happy-dom fixtures.
 *
 * No browser, no backend: fetch is stubbed; helpers via __power_test__.
 * ════════════════════════════════════════════════════════════════ */
import { describe, it, expect, vi, afterEach } from 'vitest';

import { getTopologyState } from '/assets/js/services/api.js';
import { __power_test__ } from '/assets/js/views/power.js';

const { severityFromChannels, applyTelemetry, applyTopology, onTelemetryFrame } =
    __power_test__;

function fakeResponse(body, { ok = true, status = 200 } = {}) {
    return {
        ok,
        status,
        json: async () => body,
        text: async () => JSON.stringify(body),
    };
}

// ════════════════════════════════════════════════════════════════
//  services/api.js — getTopologyState
// ════════════════════════════════════════════════════════════════
describe('T2.1 — services/api.js getTopologyState()', () => {
    afterEach(() => {
        vi.unstubAllGlobals();
        vi.restoreAllMocks();
    });

    it('resolves to the topology rollup payload', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            fakeResponse({ hld_nodes: {}, redundancy_mode: '2N' })));
        const d = await getTopologyState();
        expect(d.redundancy_mode).toBe('2N');
    });

    it('throws with the HTTP status on a non-2xx response', async () => {
        vi.stubGlobal('fetch', vi.fn(async () =>
            fakeResponse('engine down', { ok: false, status: 503 })));
        await expect(getTopologyState()).rejects.toThrow(/HTTP 503/);
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — _severityFromChannels (pure)
// ════════════════════════════════════════════════════════════════
describe('T2.1 — views/power.js severityFromChannels()', () => {
    it('returns critical when any channel is anomalous', () => {
        expect(severityFromChannels([{ max_z: 0.1 }, { is_anomalous: true }]))
            .toBe('critical');
    });

    it('returns warning when |max_z| >= 2 and nothing is anomalous', () => {
        expect(severityFromChannels([{ max_z: 2.4 }])).toBe('warning');
        expect(severityFromChannels([{ max_z: -3.1 }])).toBe('warning');
    });

    it('returns ok for quiet channels', () => {
        expect(severityFromChannels([{ max_z: 0.8 }, { max_z: 1.2 }])).toBe('ok');
    });

    it('returns ok for an empty channel set', () => {
        expect(severityFromChannels([])).toBe('ok');
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — _applyTelemetry (live Kalman -> DAG nodes)
// ════════════════════════════════════════════════════════════════
describe('T2.1 — views/power.js applyTelemetry()', () => {
    // SLD Reengineering 2026-06-11: the iso stage is retired — live
    // Kalman severity paints the flat-SLD .pf-node groups directly.
    function mountFlat() {
        document.body.innerHTML = `
            <div id="view-power"><svg class="pid-svg">
                <g class="sld-node pf-node" data-sld-node="ups_a"><rect class="pf-sym pid-symbol"/></g>
                <g class="sld-node pf-node" data-sld-node="ups_b"><rect class="pf-sym pid-symbol"/></g>
                <g class="sld-node pf-node" data-sld-node="util_a"><rect class="pf-sym pid-symbol"/></g>
            </svg></div>`;
    }
    afterEach(() => { document.body.innerHTML = ''; });

    it('maps an anomalous Kalman channel onto its flat node as data-sev=critical', () => {
        mountFlat();
        applyTelemetry({
            'ups_a_soc': { is_anomalous: true, max_z: 4.1 },
            'ups_b_soc': { is_anomalous: false, max_z: 0.4 },
        });
        expect(document.querySelector('[data-sld-node="ups_a"]').dataset.sev).toBe('critical');
        expect(document.querySelector('[data-sld-node="ups_b"]').dataset.sev).toBe('ok');
    });

    it('propagates the severity onto the node symbol stroke (.pid-symbol)', () => {
        mountFlat();
        applyTelemetry({ 'ups_a_soc': { is_anomalous: true, max_z: 4.1 } });
        expect(document.querySelector('[data-sld-node="ups_a"] .pid-symbol')
            .getAttribute('data-sev')).toBe('critical');
    });

    it('maps an elevated z-score onto its node as data-sev=warning', () => {
        mountFlat();
        applyTelemetry({ 'ups_b_soc': { is_anomalous: false, max_z: 2.7 } });
        expect(document.querySelector('[data-sld-node="ups_b"]').dataset.sev).toBe('warning');
    });

    it('leaves nodes with no matching channel untouched', () => {
        mountFlat();
        applyTelemetry({ 'ups_a_soc': { is_anomalous: true } });
        expect(document.querySelector('[data-sld-node="util_a"]').dataset.sev).toBeUndefined();
    });

    it('is a safe no-op on an empty / missing payload', () => {
        mountFlat();
        expect(() => applyTelemetry(null)).not.toThrow();
        expect(() => applyTelemetry({})).not.toThrow();
    });

    it('onTelemetryFrame routes a Hermes frame channels block through', () => {
        mountFlat();
        onTelemetryFrame({ schema: 'channel_innovations', channels: {
            'ups_a_soc': { is_anomalous: true },
        } });
        expect(document.querySelector('[data-sld-node="ups_a"]').dataset.sev).toBe('critical');
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — _applyTopology (physics-validated rollup)
// ════════════════════════════════════════════════════════════════
describe('T2.1 — views/power.js applyTopology()', () => {
    afterEach(() => { document.body.innerHTML = ''; });

    it('binds node metrics and the redundancy banner from the rollup', () => {
        document.body.innerHTML = `
            <div id="view-power">
                <span data-sld-metric="util_a-kw"></span>
                <span data-sld-metric="ups_a-mode"></span>
                <div id="sld-banner-mode"></div>
                <div id="sld-meta"></div>
            </div>`;
        applyTopology({
            hld_nodes: {
                utility_north: { severity: 'ok', metrics: { kw: 1000, kv: 27.5 } },
                ups_a: { severity: 'ok', metrics: { load_kw: 800, eff: 0.96, soc: 1, battery_on_load: false } },
            },
            redundancy_mode: '2N',
            site_health: 0.91,
            power_balance: { ok: true },
        });
        // power_flow.js owns the drawn power numbers: no hall loads in the
        // fixture -> design default 16.76 MW IT, 50 % per path, eta 0.97
        // -> 8.38 / 0.97 = 8.64 MW at the utility A incomer.
        expect(document.querySelector('[data-sld-metric="util_a-kw"]').textContent)
            .toBe('8.64 MW');
        expect(document.querySelector('[data-sld-metric="ups_a-mode"]').textContent)
            .toBe('ONLINE · η 97 %');
        expect(document.getElementById('sld-banner-mode').textContent).toBe('2N');
        expect(document.getElementById('sld-meta').innerHTML).toContain('2N');
    });

    it('is a safe no-op on a null rollup', () => {
        expect(() => applyTopology(null)).not.toThrow();
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — flat SLD generator (orthogonal SCADA)
// ════════════════════════════════════════════════════════════════
describe('T2.1 — views/power.js buildFlatMarkup() orthogonal SLD', () => {
    const { buildFlatMarkup, renderFlatSld } = __power_test__;

    afterEach(() => { document.body.innerHTML = ''; });

    it('emits every 5-layer tier node for both 2N paths', () => {
        const svg = buildFlatMarkup();
        for (const id of [
            'util_a', 'genset_a', 'par_bus_a', 'mvtc_a', 'ups_a', 'rpp_a1',
            'util_b', 'genset_b', 'mvtc_b', 'ups_b', 'rpp_b1',
        ]) {
            expect(svg).toContain(`data-sld-node="${id}"`);
        }
        expect(svg).toContain('GEN BUS 13.8 kV');
        expect(svg).toContain('MV TRANSFER');
        expect(svg).not.toContain('ATS / STS');
    });

    it('routes every connector strictly orthogonally (no diagonals)', () => {
        const svg = buildFlatMarkup();
        const ds = [...svg.matchAll(/<path class="pf-wire[^"]*" d="([^"]+)"/g)]
            .map((m) => m[1]);
        expect(ds.length).toBeGreaterThan(0);
        for (const d of ds) {
            const pts = d.trim().split(/[ML]\s*/).filter(Boolean)
                .map((p) => p.trim().split(/\s+/).map(Number));
            for (let i = 1; i < pts.length; i += 1) {
                const [x1, y1] = pts[i - 1];
                const [x2, y2] = pts[i];
                // a segment is orthogonal iff it shares an x or a y
                expect(x1 === x2 || y1 === y2).toBe(true);
            }
        }
    });

    it('renderFlatSld injects the SLD into the .pid-svg container', () => {
        document.body.innerHTML = '<div id="view-power"><svg class="pid-svg"></svg></div>';
        renderFlatSld();
        const svg = document.querySelector('#view-power .pid-svg');
        expect(svg.innerHTML).toContain('data-sld-node="ups_a"');
        // 50 MW track: canvas hosts Phase 2 + one farm per path (lot 14).
        expect(svg.getAttribute('viewBox')).toBe('0 0 1200 1670');
    });

    it('tags RPP nodes as operable breakers; the MV transfer controller is not (Power Controls owns it)', () => {
        const svg = buildFlatMarkup();
        expect(svg).toMatch(/data-sld-node="rpp_a1"[^>]*data-breaker="1"/);
        expect(svg).not.toMatch(/data-sld-node="mvtc_a"[^>]*data-breaker="1"/);
        expect(svg).toMatch(/data-sld-node="rpp_a1"[^>]*data-breaker="1"/);
        // utility is NOT a breaker
        expect(svg).not.toMatch(/data-sld-node="util_a"[^>]*data-breaker/);
    });

    it('mounts the shared kit legend (one visual language)', () => {
        const svg = buildFlatMarkup();
        expect(svg).toContain('dk-legend');
        expect(svg).toContain('800 VDC unipolar TN-S');
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — Batch 1: Phase 2 Building D branch (Path C2)
//
//  35 kV 3-phase AC -> MV RECTIFIER -> [fence] -> SSCB -> 800 VDC
//  UNIPOLAR TN-S bus -> BESS + RPP D1/D2. Vocabulary fence
//  (S-VOCAB-01) asserted at markup level: the panel-grade error
//  "800 VDC trifásico" is structurally unrepresentable.
// ════════════════════════════════════════════════════════════════
describe('B1 — views/power.js Phase 2 Building D branch', () => {
    const { buildFlatMarkup, buildPhase2Markup } = __power_test__;

    it('emits the full Building D chain mirrored from the site graph', () => {
        const svg = buildFlatMarkup();
        for (const id of [
            'util_d', 'mv_rect_d', 'sscb_d', 'dc_bus_d', 'bess_d',
            'rpp_d1', 'rpp_d2',
        ]) {
            expect(svg).toContain(`data-sld-node="${id}"`);
        }
    });

    it('marks the branch as Phase 2 design (data-phase, dashed group)', () => {
        const svg = buildFlatMarkup();
        expect(svg).toMatch(/class="pf-pathgroup pf-phase2" data-phase="2"/);
        expect(svg).toContain('2N A + B (DESIGN · ADR-021)');
    });

    it('draws the AC/DC vocabulary fence with both side labels', () => {
        const p2 = buildPhase2Markup();
        expect(p2).toContain('class="pf-fence"');
        expect(p2).toContain('3-PHASE AC · 35 kV');
        expect(p2).toContain('800 VDC · UNIPOLAR TN-S');
    });

    it('S-VOCAB-01 — "VDC" is never adjacent to a phase word', () => {
        const svg = buildFlatMarkup();
        // Within any single text run, VDC must not be followed by a
        // phase qualifier — "800 VDC trifásico" is the credibility-
        // destroying error the schema fence exists to prevent.
        expect(svg).not.toMatch(/VDC[^<]{0,60}(trif|three-phase|3-phase)/i);
        expect(svg).toContain('UNIPOLAR TN-S');
    });

    it('keeps AC-side and DC-side wires semantically distinct', () => {
        const p2 = buildPhase2Markup();
        expect(p2).toContain('pf-wire pf-ac');
        expect(p2).toContain('pf-wire pf-dc');
        // Every AC wire lives upstream of the rectifier: the 35 kV
        // feed + the farm tie chain (LOD 0 collapses the per-unit
        // runs into the lineup block). The DC side never grows AC.
        const acCount = [...p2.matchAll(/pf-wire pf-ac/g)].length;
        expect(acCount).toBeGreaterThanOrEqual(4);   // feed + 3-run tie chain
        expect(p2).not.toMatch(/pf-wire pf-dc[^>]*d="[^"]*M14 /);
    });

    it('Phase 2 design nodes are NOT operable (no breaker control plane)', () => {
        const p2 = buildPhase2Markup();
        expect(p2).not.toContain('data-breaker');
    });

    it('states the SSCB clearing class and the BESS capacity honestly', () => {
        const p2 = buildPhase2Markup();
        expect(p2).toContain('IEC 60947-2');
        expect(p2).toContain('1-100 µs clearing');
        expect(p2).toContain('BESS D-A · 15 MWh');
        expect(p2).toContain('BESS D-B · 15 MWh');
        expect(p2).toContain('GB300 NVL72 · 250 racks @ 200 kW provisioned');
        expect(p2).toContain('every rack fed A + B (design)');
    });

    it('lot 14: expanded LOD draws EVERY unit of that path farm (ADR-021 rev 3)', async () => {
        const { farmOfPath } = await import('/assets/js/core/bldg_d_design.js');
        const { setFarmLod, reset } = __power_test__;
        try {
            for (const path of ['a', 'b']) {
                const farm = farmOfPath(path);
                setFarmLod(path);
                const p2 = buildPhase2Markup();
                expect(p2).toContain('data-farm="1"');
                // One CUBICLE per INSTALLED set: 2 sections x 13 = 26.
                expect(farm.sets).toBe(26);
                expect([...p2.matchAll(/data-farm-unit="/g)]).toHaveLength(farm.sets);
                const P = path.toUpperCase();
                expect(p2).toContain(`data-farm-unit="${P}1-G01"`);
                expect(p2).toContain(`data-farm-unit="${P}2-G13"`);
                expect(p2).toContain('SECTION 1 · 13.8 kV · 2000 A · 12+1');
                expect(p2).toContain('SECTION 2 · 13.8 kV · 2000 A · 12+1');
                expect(p2).toContain(`data-sld-node="gen_farm_d${path === 'b' ? '_b' : ''}"`);
                expect(p2).toContain('2 sections × (12+1) × 3.2 MW = 26 sets · 83.2 MW');
                expect(p2).toContain('NFPA 110 TYPE 10 sequence per unit');
                expect([...p2.matchAll(/data-state="STANDBY"/g)]).toHaveLength(farm.sets);
            }
        } finally {
            reset();
        }
    });

    it('50MW: prints the power budget block (PUE + every component)', () => {
        const p2 = buildPhase2Markup();
        expect(p2).toContain('POWER BUDGET · 50 MW IT (DESIGN)');
        expect(p2).toContain('IT 50.0 MW');
        expect(p2).toContain('chillers');
        expect(p2).toMatch(/PUE 1\.\d{2}/);
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — Batch B (SLD Reengineering): farm level-of-detail
//
//  At fit-width the farm is ONE honest lineup block (operator
//  verdict: 22 mini circles were decorative noise). Click focuses
//  the viewBox and expands per-unit switchgear cubicles.
// ════════════════════════════════════════════════════════════════
describe('SLD-R2 — genset farm level-of-detail', () => {
    const { buildPhase2Markup, renderFlatSld, setFarmLod, getFarmLod,
        farmFocusViewBox, onFlatClick, reset } = __power_test__;

    afterEach(() => {
        document.body.innerHTML = '';
        reset();
    });

    it('defaults to LOD 0: one lineup block, zero per-unit cubicles', () => {
        const p2 = buildPhase2Markup();
        expect(p2).toContain('data-farm-lod="0"');
        // Lot 14: one lineup per path, each sized by ADR-021 rev 3.
        expect(p2).toContain('data-farm-toggle="a"');
        expect(p2).toContain('data-farm-toggle="b"');
        expect(p2).not.toContain('data-farm-unit=');
        expect(p2).toContain('GENERATOR FARM D-A · 13.8 kV (DESIGN)');
        expect(p2).toContain('GENERATOR FARM D-B · 13.8 kV (DESIGN)');
        expect([...p2.matchAll(/2 sections × \(12\+1\) × 3\.2 MW = 26 sets · 83\.2 MW/g)]).toHaveLength(2);
        expect(p2).toContain('UNIT STATES: 26 × STANDBY (design baseline)');
        expect(p2).toContain('[ click to expand the lineup ]');
        // The old single farm and its budget heuristic are gone.
        expect(p2).not.toContain('N+2');
    });

    it('LOD 0 keeps one tie chain per path: 52 -> step-up 1+1 -> 35 kV AC side', () => {
        const p2 = buildPhase2Markup();
        expect(p2).toContain('data-sld-node="stepup_d"');
        expect(p2).toContain('data-sld-node="stepup_d_b"');
        expect([...p2.matchAll(/STEP-UP 13\.8→35 kV/g)]).toHaveLength(2);
        expect([...p2.matchAll(/2 × 80 MVA · 1\+1/g)]).toHaveLength(2);
        expect([...p2.matchAll(/>52</g)].length).toBeGreaterThanOrEqual(2);
        expect(p2).not.toContain('pf-tap');         // no shared step-up any more
    });

    it('a click on the lineup block expands to LOD 1 and focuses the viewBox', () => {
        document.body.innerHTML = '<div id="view-power"><svg class="pid-svg"></svg></div>';
        renderFlatSld();
        const block = document.querySelector('[data-farm-toggle]');
        expect(block).not.toBeNull();
        onFlatClick({ target: block });
        expect(getFarmLod()).toBe('a');
        const svg = document.querySelector('#view-power .pid-svg');
        expect(svg.getAttribute('viewBox')).toBe(farmFocusViewBox);
        expect(svg.innerHTML).toContain('data-farm-unit="A1-G01"');
        expect(svg.querySelectorAll('[data-farm-unit]').length).toBe(26);
        // The path B block opens path B's farm.
        onFlatClick({ target: document.querySelector('[data-farm-back]') });
        onFlatClick({ target: document.querySelector('[data-farm-toggle="b"]') });
        expect(getFarmLod()).toBe('b');
        expect(svg.innerHTML).toContain('data-farm-unit="B2-G13"');
    });

    it('the back affordance returns to LOD 0 and restores the full canvas', () => {
        document.body.innerHTML = '<div id="view-power"><svg class="pid-svg"></svg></div>';
        renderFlatSld();
        onFlatClick({ target: document.querySelector('[data-farm-toggle]') });
        const back = document.querySelector('[data-farm-back]');
        expect(back).not.toBeNull();
        onFlatClick({ target: back });
        expect(getFarmLod()).toBe(0);
        const svg = document.querySelector('#view-power .pid-svg');
        expect(svg.getAttribute('viewBox')).toBe('0 0 1200 1670');
        expect(svg.innerHTML).toContain('data-farm-toggle="a"');
    });

    it('LOD 1 wires stay strictly orthogonal (kit discipline holds)', () => {
        setFarmLod(1);
        const p2 = buildPhase2Markup();
        const ds = [...p2.matchAll(/<path class="pf-wire[^"]*" d="([^"]+)"/g)]
            .map((m) => m[1]);
        expect(ds.length).toBeGreaterThan(20);   // 22 drops + tie + branch
        for (const d of ds) {
            const pts = d.trim().split(/[ML]\s*/).filter(Boolean)
                .map((p) => p.trim().split(/\s+/).map(Number));
            for (let i = 1; i < pts.length; i += 1) {
                expect(pts[i - 1][0] === pts[i][0] || pts[i - 1][1] === pts[i][1]).toBe(true);
            }
        }
    });

    it('S-VOCAB-01 holds at both LODs (farm is AC plant, no VDC adjacency)', () => {
        for (const lod of [0, 'a', 'b']) {
            setFarmLod(lod);
            const p2 = buildPhase2Markup();
            expect(p2).not.toMatch(/VDC[^<]{0,60}(trif|three-phase|3-phase)/i);
        }
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — SLD-R1: the DEFAULT surface carries everything
//
//  Regression fence for the "green tests != operator sees it" class:
//  the iso stage silently hid the Phase 2 / 50 MW work behind a
//  toggle. With the iso layer retired, these tests assert against
//  the surface the operator ACTUALLY lands on after initPowerView().
// ════════════════════════════════════════════════════════════════
describe('SLD-R1 — default visible surface after initPowerView()', () => {
    afterEach(async () => {
        vi.unstubAllGlobals();
        vi.restoreAllMocks();
        document.body.innerHTML = '';
        __power_test__.reset();
    });

    async function bootView() {
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: true, status: 200, json: async () => ({ hld_nodes: {} }),
        })));
        document.body.innerHTML =
            '<div id="view-power"><div class="pid-action-bar"></div>'
            + '<svg class="pid-svg"></svg></div>';
        const { initPowerView } = await import('/assets/js/views/power.js');
        initPowerView();
    }

    it('the genset farm + Phase 2 branch render on the default surface', async () => {
        await bootView();
        const svg = document.querySelector('#view-power .pid-svg');
        expect(svg.innerHTML).toContain('data-farm="1"');
        expect(svg.innerHTML).toContain('PHASE 2 — BUILDING D');
        expect(svg.innerHTML).toContain('POWER BUDGET · 50 MW IT (DESIGN)');
    });

    it('no surviving code path hides the flat SLD (.sld-legacy-hidden is dead)', async () => {
        await bootView();
        const svg = document.querySelector('#view-power .pid-svg');
        expect(svg.classList.contains('sld-legacy-hidden')).toBe(false);
        // The class must not be reachable from any live module: the
        // only writer was the retired power_cam/power_ups_iso pair.
        expect(document.querySelectorAll('.sld-legacy-hidden')).toHaveLength(0);
    });

    it('registers the power route declaratively (S-ROUTE-01)', async () => {
        await bootView();
        const { isRegistered } = await import('/assets/js/core/router.js');
        expect(isRegistered('power')).toBe(true);
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — L3 Phase 1: breaker actuation control plane
// ════════════════════════════════════════════════════════════════
describe('L3-1 — views/power.js breaker actuation', () => {
    const { renderFlatSld, openBreakerModal, submitBreakerCommand, onFlatClick, reset } =
        __power_test__;

    afterEach(() => {
        vi.unstubAllGlobals();
        vi.restoreAllMocks();
        document.body.innerHTML = '';
        reset();
    });

    it('openBreakerModal mounts a visible confirmation dialog', () => {
        openBreakerModal('ats_a', 'ATS-A');
        const modal = document.getElementById('pwr-breaker-modal');
        expect(modal).not.toBeNull();
        expect(modal.hidden).toBe(false);
        expect(modal.querySelector('[data-field="target"]').textContent).toBe('ATS-A');
        expect(modal.dataset.nodeId).toBe('ats_a');
    });

    it('a click on a flat breaker node opens the modal (live mode)', () => {
        document.body.innerHTML = '<div id="view-power"><svg class="pid-svg"></svg></div>';
        renderFlatSld();
        const breaker = document.querySelector('.pf-node[data-breaker]');
        expect(breaker).not.toBeNull();
        onFlatClick({ target: breaker.querySelector('.pf-name') || breaker });
        expect(document.getElementById('pwr-breaker-modal').hidden).toBe(false);
    });

    it('a click on a non-breaker node does NOT open the modal', () => {
        document.body.innerHTML = '<div id="view-power"><svg class="pid-svg"></svg></div>';
        renderFlatSld();
        const util = document.querySelector('.pf-node[data-sld-node="util_a"]');
        onFlatClick({ target: util });
        expect(document.getElementById('pwr-breaker-modal')).toBeNull();
    });

    it('B5: a live-mode click on a non-breaker selects it for the asset panel', async () => {
        const { getState, setState } = await import('/assets/js/core/state.js');
        document.body.innerHTML = '<div id="view-power"><svg class="pid-svg"></svg></div>';
        renderFlatSld();
        onFlatClick({ target: document.querySelector('.pf-node[data-sld-node="ups_a"]') });
        expect(getState('selectedAsset')).toBe('ups_a');
        // Phase 2 design nodes open the panel too (DESIGN spec sheet).
        onFlatClick({ target: document.querySelector('.pf-node[data-sld-node="mv_rect_d"]') });
        expect(getState('selectedAsset')).toBe('mv_rect_d');
        setState('selectedAsset', null);
    });

    it('submitBreakerCommand POSTs to /api/bms/write with the actor_role claim', async () => {
        const spy = vi.fn(async () => ({
            ok: true, status: 200,
            json: async () => ({ success: true, message: 'breaker.ats_a.cmd <- OPEN' }),
        }));
        vi.stubGlobal('fetch', spy);
        openBreakerModal('ats_a', 'ATS-A');
        await submitBreakerCommand('ats_a', 'OPEN', 'SME_L6');
        expect(spy).toHaveBeenCalledTimes(1);
        const [path, opts] = spy.mock.calls[0];
        expect(path).toBe('/api/bms/write');
        const body = JSON.parse(opts.body);
        expect(body).toMatchObject({ value: 'OPEN', actor_role: 'SME_L6' });
        // Phase 1: maps to the real seeded ISA-95 registry tag.
        expect(body.tag_id).toBe('PWR.ATS_A.BREAKER');
        expect(document.querySelector('.pwr-modal-result').className).toContain('is-ok');
    });

    it('surfaces a 403 RBAC denial in the modal for a sub-SME_L6 role', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: false, status: 403,
            json: async () => ({ detail: 'BMS write requires SME_L6' }),
        })));
        openBreakerModal('rpp_a1', 'RPP-A');
        await submitBreakerCommand('rpp_a1', 'OPEN', 'TECH_L4');
        const result = document.querySelector('.pwr-modal-result');
        expect(result.className).toContain('is-denied');
        expect(result.textContent).toContain('RBAC DENIED');
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — L3 Phase 2: What-If simulation sandbox
// ════════════════════════════════════════════════════════════════
describe('L3-2 — views/power.js What-If sandbox', () => {
    const { renderFlatSld, setMode, getMode, buildModeToggle, applyGrid,
        onTelemetryFrame, reset } = __power_test__;

    function mountView() {
        document.body.innerHTML =
            '<div id="view-power"><div class="pid-action-bar"></div>'
            + '<svg class="pid-svg"></svg></div>';
    }
    afterEach(() => {
        vi.unstubAllGlobals();
        vi.restoreAllMocks();
        document.body.innerHTML = '';
        reset();
    });

    it('setMode(whatif) flips the mode and marks the view as a sandbox', () => {
        mountView();
        buildModeToggle();
        setMode('whatif');
        expect(getMode()).toBe('whatif');
        expect(document.getElementById('view-power').classList.contains('pwr-whatif'))
            .toBe(true);
        expect(document.getElementById('pwr-mode-toggle').dataset.mode).toBe('whatif');
    });

    it('setMode(live) exits the sandbox and clears the hazard indicator', () => {
        mountView();
        vi.stubGlobal('fetch', vi.fn(async () => ({
            ok: true, status: 200, json: async () => ({ hld_nodes: {} }),
        })));
        buildModeToggle();
        setMode('whatif');
        setMode('live');
        expect(getMode()).toBe('live');
        expect(document.getElementById('view-power').classList.contains('pwr-whatif'))
            .toBe(false);
    });

    it('buildModeToggle mounts the LIVE/WHAT-IF toggle into the action bar', () => {
        mountView();
        buildModeToggle();
        const btn = document.getElementById('pwr-mode-toggle');
        expect(btn).not.toBeNull();
        expect(btn.dataset.mode).toBe('live');
    });

    it('applyGrid renders the local DAG cascade onto the flat SLD nodes', () => {
        mountView();
        renderFlatSld();
        applyGrid({
            mvtc_a: { tripped: true, alive: false },
            ups_a: { tripped: false, alive: true, on_battery: true },
        });
        const atsSym = document.querySelector('[data-sld-node="mvtc_a"] .pid-symbol');
        const upsSym = document.querySelector('[data-sld-node="ups_a"] .pid-symbol');
        expect(atsSym.getAttribute('data-sev')).toBe('critical');
        expect(upsSym.getAttribute('data-sev')).toBe('warning');
        expect(document.querySelector('[data-sld-node="mvtc_a"]')
            .classList.contains('pf-tripped')).toBe(true);
    });

    it('onTelemetryFrame is a no-op while in the What-If sandbox (feed disconnected)', () => {
        mountView();
        document.querySelector('#view-power .pid-svg').innerHTML =
            '<g class="sld-node pf-node" data-sld-node="ups_a"><rect class="pid-symbol"/></g>';
        buildModeToggle();
        setMode('whatif');
        onTelemetryFrame({ channels: { 'ups_a_soc': { is_anomalous: true } } });
        expect(document.querySelector('[data-sld-node="ups_a"]').dataset.sev)
            .toBeUndefined();
    });
});

// ════════════════════════════════════════════════════════════════
//  views/power.js — L3 Phase 3: telemetry micro-trend sparklines
// ════════════════════════════════════════════════════════════════
describe('L3-3 — views/power.js telemetry sparklines', () => {
    const { renderFlatSld, buildFlatMarkup, sparkPoints, updateSparklines, reset } =
        __power_test__;

    afterEach(() => { document.body.innerHTML = ''; reset(); });

    it('sparkPoints maps a value buffer to one SVG point per sample', () => {
        const pts = sparkPoints([1, 4, 2, 5], 0, 10, 30, 10);
        expect(pts.split(' ')).toHaveLength(4);
        expect(pts).toMatch(/^[\d.]+,[\d.]+ /);
    });

    it('sparkPoints returns empty for a buffer of fewer than 2 samples', () => {
        expect(sparkPoints([], 0, 0, 30, 10)).toBe('');
        expect(sparkPoints([3], 0, 0, 30, 10)).toBe('');
    });

    it('flat SLD attaches a sparkline polyline only to critical nodes', () => {
        const svg = buildFlatMarkup();
        expect(svg).toContain('data-spark="ups_a"');
        expect(svg).toContain('data-spark="genset_a"');
        expect(svg).not.toContain('data-spark="xfmr_a"');
    });

    it('updateSparklines accumulates Kalman ticks and draws the trend', () => {
        document.body.innerHTML = '<div id="view-power"><svg class="pid-svg"></svg></div>';
        renderFlatSld();
        updateSparklines({ 'ups_a_soc': { mean_z: 1.2 }, 'gpu_Tj': { mean_z: 0.4 } });
        updateSparklines({ 'ups_a_soc': { mean_z: 2.6 }, 'gpu_Tj': { mean_z: 0.5 } });
        const poly = document.querySelector('[data-spark="ups_a"]');
        expect(poly).not.toBeNull();
        const pts = poly.getAttribute('points').trim();
        expect(pts.length).toBeGreaterThan(0);
        expect(pts.split(' ')).toHaveLength(2);   // two ticks -> two points
    });
});
