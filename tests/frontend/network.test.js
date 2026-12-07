/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO -- tests/frontend/network.test.js
 * Polish P5-B (D12) -- views/network.js, Network & Zones.
 *
 *   - Pure helpers: badge text per status, flow text, asset filter.
 *   - The generated SVG (the committed file) is inlined, sanitised,
 *     cropped to the map and wired: every zone is a keyboard button.
 *   - Selecting a zone or a conduit renders its detail; the filter
 *     narrows the asset table without losing the input.
 *   - Honest labels: DESIGN / MODEL / ASSUMPTION tags, disclaimer.
 *   - XSS (S-SEC-01) and SVG sanitising.
 *   - Error postures; OT Security links its network checks here.
 *   - S-VISUAL-01 fence: every nwz-* class has a CSS rule.
 * ════════════════════════════════════════════════════════════════ */
import { describe, it, expect, afterEach, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { __network_test__ as V, initNetworkView } from '/assets/js/views/network.js';
import { __ot_security_test__ as OTS } from '/assets/js/views/ot_security.js';
import { isRegistered } from '/assets/js/core/router.js';

const ROOT = resolve(__dirname, '..', '..');
const SVG_TEXT = readFileSync(resolve(ROOT, 'frontend/assets/img/design/network_zones.svg'), 'utf8');
const HOSTILE = '<img src=x onerror=alert(1)>';

const ZONES = [
    { id: 'Z-OT-ELEC-A', level: 'L1-2', sl_t: 2, kind: 'ot', path: 'a', name: 'Electrical path A', assets: 3 },
    { id: 'Z-OT-ELEC-B', level: 'L1-2', sl_t: 2, kind: 'ot', path: 'b', name: 'Electrical path B', assets: 1 },
    { id: 'Z-OT-MECH', level: 'L1-2', sl_t: 2, kind: 'ot', name: 'Mechanical', assets: 0 },
    { id: 'Z-OT-LIFE', level: 'L1-2', sl_t: 2, kind: 'ot', name: 'Life safety', assets: 0 },
    { id: 'Z-OT-SCADA', level: 'L2-3', sl_t: 2, kind: 'ot', name: 'Supervisory', assets: 0 },
    { id: 'Z-DMZ', level: 'L3.5', sl_t: 3, kind: 'dmz', name: 'Industrial DMZ', assets: 0 },
    { id: 'Z-ENT', level: 'L4-5', sl_t: null, kind: 'enterprise', name: 'Enterprise', assets: 0 },
    { id: 'Z-IT-FE', level: 'IT', sl_t: null, kind: 'it', name: 'Front-end', assets: 0 },
    { id: 'Z-IT-COMPUTE', level: 'IT', sl_t: null, kind: 'it', name: 'GPU scale-out fabric', assets: 0 },
    { id: 'Z-IT-MGMT', level: 'IT', sl_t: null, kind: 'it', name: 'Out-of-band management', assets: 0 },
];
const CONDUITS = [
    { id: 'C-01', a: 'Z-OT-ELEC-A', b: 'Z-OT-SCADA', direction: 'both', protocols: ['modbus_tcp', 'bacnet_ip'] },
    { id: 'C-02', a: 'Z-OT-ELEC-B', b: 'Z-OT-SCADA', direction: 'both', protocols: ['modbus_tcp'] },
    { id: 'C-03', a: 'Z-OT-MECH', b: 'Z-OT-SCADA', direction: 'both', protocols: ['bacnet_ip'] },
    { id: 'C-04', a: 'Z-OT-LIFE', b: 'Z-OT-SCADA', direction: 'up', protocols: ['bacnet_ip'] },
    { id: 'C-05', a: 'Z-OT-SCADA', b: 'Z-DMZ', direction: 'both', protocols: ['opc_ua', 'https'], note: 'select-before-operate only' },
    { id: 'C-06', a: 'Z-DMZ', b: 'Z-ENT', direction: 'both', protocols: ['https'] },
    { id: 'C-07', a: 'Z-IT-MGMT', b: 'Z-DMZ', direction: 'both', protocols: ['redfish'] },
    { id: 'C-08', a: 'Z-IT-FE', b: 'Z-ENT', direction: 'both', protocols: ['https'] },
];

function payload(overrides = {}) {
    return Object.assign({
        status: 'DESIGN CONCEPT (simulated facility); assumptions marked',
        provenance: 'DESIGN: zones, conduits, SL-T (D10, D11)',
        zones: ZONES,
        conduits: CONDUITS,
        ot_networks: [{ id: 'net-ot-elec-a', zone: 'Z-OT-ELEC-A', path: 'a', topology: 'ring', route: 'north tray', switches: 12 }],
        fabrics: {
            compute: { phase_1: { racks: 118, gpus: 8496, planes: 1, gbps_per_gpu: 400, leaves: 67, spines: 34, per_plane: {} },
                phase_2: { racks: 250, gpus: 18000, planes: 2, gbps_per_gpu: 800, leaves: 282, spines: 142, per_plane: {} } },
            front_end: { phase_1: { racks: 118, endpoints: 2124, leaves: 34, spines: 17 } },
            management: { phase_1: { racks: 118, ports_per_rack: 66, switches_per_rack: 2, switches: 236 } },
        },
        assets: [
            { id: 'ups_a_01', source: 'site_model', kind: 'ups', path: 'a', zone: 'Z-OT-ELEC-A', writable: false },
            { id: 'gen_a_01', source: 'site_model', kind: 'genset', path: 'a', zone: 'Z-OT-ELEC-A', writable: false },
            { id: 'PWR.UPS_A.SOC', source: 'bms_tag', kind: 'Modbus', path: 'a', zone: 'Z-OT-ELEC-A', writable: true },
            { id: 'ups_b_01', source: 'site_model', kind: 'ups', path: 'b', zone: 'Z-OT-ELEC-B', writable: false },
        ],
        checks: [
            { id: 'NW-CONDUITS', status: 'PASS', detail: '8 conduits' },
            { id: 'NW-SHARED-FEED', status: 'WARN', detail: 'shared feed (DC-EPMS-076)' },
            { id: 'NW-FORBIDDEN', status: 'FAIL', detail: 'forbidden conduit' },
        ],
        passed: false,
        notes: ['Not a risk assessment.'],
    }, overrides);
}

function mount() {
    document.body.innerHTML = '<div class="view" id="view-network"></div>';
    return document.getElementById('view-network');
}

function stubFetch({ json = payload(), svg = SVG_TEXT, failApi = null, failSvg = false } = {}) {
    const spy = vi.fn(async (url) => {
        if (url === V.ENDPOINT) {
            if (failApi) return failApi();
            return { ok: true, status: 200, json: async () => json };
        }
        if (url === V.SVG_URL) {
            if (failSvg) return { ok: false, status: 404, text: async () => '' };
            return { ok: true, status: 200, text: async () => svg };
        }
        return { ok: false, status: 404 };
    });
    vi.stubGlobal('fetch', spy);
    return spy;
}

afterEach(() => {
    V.reset();
    document.body.innerHTML = '';
    vi.unstubAllGlobals();
});

describe('P5-B -- pure helpers', () => {
    it('labels every check status with text; PASS stays grey', () => {
        expect(V.checkBadge('PASS')).toEqual({ cls: 'ots-badge', label: 'PASS' });
        expect(V.checkBadge('WARN').label).toBe('WARN');
        expect(V.checkBadge('WARN').cls).toContain('ots-badge-medium');
        expect(V.checkBadge('FAIL').cls).toContain('ots-badge-high');
    });

    it('summarises checks', () => {
        expect(V.summarizeChecks(payload().checks)).toEqual({ PASS: 1, WARN: 1, FAIL: 1, total: 3 });
        expect(V.summarizeChecks(null).total).toBe(0);
    });

    it('describes the data flow of a conduit from either zone', () => {
        const up = CONDUITS.find((c) => c.id === 'C-04');
        expect(V.flowText(up, 'Z-OT-LIFE')).toBe('out to Z-OT-SCADA');
        expect(V.flowText(up, 'Z-OT-SCADA')).toBe('in from Z-OT-LIFE');
        const down = { id: 'X', a: 'Z-OT-SCADA', b: 'Z-DMZ', direction: 'down', protocols: [] };
        expect(V.flowText(down, 'Z-DMZ')).toBe('out to Z-OT-SCADA');
        expect(V.flowText(CONDUITS[0], 'Z-OT-SCADA')).toBe('to and from Z-OT-ELEC-A');
    });

    it('filters assets by id, type, source or path', () => {
        const p = payload();
        expect(V.assetsOf(p, 'Z-OT-ELEC-A', '').length).toBe(3);
        expect(V.assetsOf(p, 'Z-OT-ELEC-A', 'UPS').map((a) => a.id)).toEqual(['ups_a_01', 'PWR.UPS_A.SOC']);
        expect(V.assetsOf(p, 'Z-OT-ELEC-A', 'bms_tag').length).toBe(1);
        expect(V.assetsOf(p, 'Z-DMZ', '').length).toBe(0);
    });

    it('says when a zone has no target security level', () => {
        expect(V.slText(ZONES[0])).toBe('SL-T 2');
        expect(V.slText(ZONES[6])).toContain('n/a');
    });
});

describe('P5-B -- generated SVG', () => {
    it('sanitises scripts, handlers and external links but keeps the map', () => {
        const dirty = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" onload="alert(1)">'
            + '<script>alert(1)</script><a href="https://evil.example"><rect class="zone" data-id="Z" onclick="x()"/></a>'
            + '<use href="#ok"/><foreignObject><div>x</div></foreignObject></svg>';
        const svg = V.sanitizeSvg(dirty);
        expect(svg).not.toBeNull();
        expect(svg.hasAttribute('onload')).toBe(false);
        expect(svg.querySelector('script')).toBeNull();
        expect(svg.querySelector('foreignObject')).toBeNull();
        expect(svg.querySelector('a').hasAttribute('href')).toBe(false);
        expect(svg.querySelector('use').getAttribute('href')).toBe('#ok');
        expect(svg.querySelector('.zone').hasAttribute('onclick')).toBe(false);
    });

    it('rejects text that is not an SVG', () => {
        expect(V.sanitizeSvg(null)).toBeNull();
        expect(V.sanitizeSvg('<html></html>')).toBeNull();
    });

    it('the committed diagram tags every zone and conduit and declares the map height', () => {
        const svg = V.sanitizeSvg(SVG_TEXT);
        const zones = [...svg.querySelectorAll('.zone[data-id]')].map((e) => e.getAttribute('data-id')).sort();
        expect(zones).toEqual(ZONES.map((z) => z.id).sort());
        expect(svg.querySelectorAll('.conduit[data-id]').length).toBe(CONDUITS.length);
        const vbH = Number(svg.getAttribute('viewBox').split(/\s+/)[3]);
        const crop = Number(svg.getAttribute('data-diagram-height'));
        expect(crop).toBeGreaterThan(0);
        expect(crop).toBeLessThan(vbH);
    });
});

describe('P5-B -- view', () => {
    it('registers the network route once', () => {
        initNetworkView();
        initNetworkView();
        expect(isRegistered('network')).toBe(true);
    });

    it('renders checks, the cropped map, conduits, fabrics and honest labels', async () => {
        const root = mount();
        stubFetch();
        await V.load();
        expect(root.querySelector('h2').textContent).toContain('Network & Zones');
        expect(root.querySelector('.ots-disclaimer').textContent).toContain('not an IEC 62443-3-2 risk assessment');
        const sum = root.querySelector('.nwz-checks-sum');
        expect(sum.dataset.warn).toBe('1');
        expect(sum.dataset.fail).toBe('1');
        expect(root.querySelector('[data-check-id="NW-SHARED-FEED"]').textContent).toContain('WARN');
        const svg = root.querySelector('[data-nwz-map] svg');
        expect(svg).not.toBeNull();
        expect(svg.hasAttribute('width')).toBe(false);
        expect(svg.getAttribute('viewBox').split(/\s+/)[3]).toBe(svg.getAttribute('data-diagram-height'));
        expect(root.querySelectorAll('.nwz-conduits tbody tr').length).toBe(CONDUITS.length);
        expect(root.querySelector('[data-fabric="compute"][data-phase="phase_2"]').textContent).toContain('282 leaf / 142 spine');
        expect(root.querySelectorAll('.nwz-fab .nwz-tag').length).toBe(4);
        expect(root.textContent).toContain('Read-only (ADR-006)');
    });

    it('makes every map zone a keyboard button', async () => {
        const root = mount();
        stubFetch();
        await V.load();
        const zones = [...root.querySelectorAll('[data-nwz-map] .zone[data-id]')];
        expect(zones.length).toBe(ZONES.length);
        for (const z of zones) {
            expect(z.getAttribute('tabindex')).toBe('0');
            expect(z.getAttribute('role')).toBe('button');
        }
        zones[0].dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        expect(V.state().selected).toEqual({ type: 'zone', id: zones[0].getAttribute('data-id') });
    });

    it('a click on a map zone shows its detail, conduits and assets, and highlights it', async () => {
        const root = mount();
        stubFetch();
        await V.load();
        root.querySelector('[data-nwz-map] .zone[data-id="Z-OT-ELEC-A"]').dispatchEvent(new MouseEvent('click', { bubbles: true }));
        const d = root.querySelector('[data-nwz-detail="zone"]');
        expect(d.dataset.zoneId).toBe('Z-OT-ELEC-A');
        expect(d.textContent).toContain('ring, 12 switches');
        expect(d.textContent).toContain('ASSUMPTION');
        expect(d.querySelectorAll('[data-nwz-conduit]').length).toBe(1);
        expect(d.querySelectorAll('.nwz-assets tbody tr').length).toBe(3);
        expect(d.textContent).toContain('WRITABLE');
        expect(root.querySelector('[data-nwz-map] .zone[data-id="Z-OT-ELEC-A"]').classList.contains('nwz-selected')).toBe(true);
        expect(root.querySelector('[data-nwz-map] .conduit[data-id="C-01"]').classList.contains('nwz-hot')).toBe(true);
        expect(root.querySelector('[data-nwz-map] .conduit[data-id="C-05"]').classList.contains('nwz-hot')).toBe(false);
    });

    it('the filter narrows the asset table and keeps the input', async () => {
        const root = mount();
        stubFetch();
        await V.load();
        V.select('zone', 'Z-OT-ELEC-A');
        const input = root.querySelector('[data-nwz-filter]');
        input.value = 'gen';
        input.dispatchEvent(new Event('input', { bubbles: true }));
        expect(root.querySelector('[data-nwz-filter]')).toBe(input);
        expect(root.querySelectorAll('.nwz-assets tbody tr').length).toBe(1);
        expect(root.querySelector('[data-nwz-count]').textContent).toBe('1 of 3 assets');
        input.value = 'nothing-matches';
        input.dispatchEvent(new Event('input', { bubbles: true }));
        expect(root.querySelector('.nwz-assets').textContent).toContain('No asset matches.');
    });

    it('a conduit link shows the conduit, and its zone links go back to a zone', async () => {
        const root = mount();
        stubFetch();
        await V.load();
        root.querySelector('.nwz-conduits [data-nwz-conduit="C-05"]').click();
        const d = root.querySelector('[data-nwz-detail="conduit"]');
        expect(d.dataset.conduitId).toBe('C-05');
        expect(d.textContent).toContain('select-before-operate only');
        d.querySelector('[data-nwz-zone="Z-DMZ"]').click();
        expect(V.state().selected).toEqual({ type: 'zone', id: 'Z-DMZ' });
    });

    it('an isolated zone says so', async () => {
        const root = mount();
        stubFetch();
        await V.load();
        V.select('zone', 'Z-IT-COMPUTE');
        expect(root.querySelector('[data-nwz-detail="zone"]').textContent).toContain('isolated by design');
    });

    it('ignores unknown ids', async () => {
        mount();
        stubFetch();
        await V.load();
        V.select('zone', 'Z-NOPE');
        expect(V.state().selected).toBeNull();
    });

    it('loads once per session: a second activation does not fetch again', async () => {
        mount();
        const spy = stubFetch();
        await V.activate();
        const n = spy.mock.calls.length;
        await V.activate();
        expect(spy.mock.calls.length).toBe(n);
    });

    it('escapes hostile text (S-SEC-01)', async () => {
        const root = mount();
        const hostileZone = { ...ZONES[0], name: HOSTILE };
        stubFetch({
            json: payload({
                zones: [hostileZone, ...ZONES.slice(1)],
                checks: [{ id: HOSTILE, status: 'WARN', detail: HOSTILE }],
                notes: [HOSTILE],
            }),
        });
        await V.load();
        V.select('zone', 'Z-OT-ELEC-A');
        expect(root.querySelector('img')).toBeNull();
        expect(root.textContent).toContain(HOSTILE);
    });

    it.each([
        [{ failApi: async () => ({ ok: false, status: 401, json: async () => ({}) }) }, 'HTTP 401'],
        [{ failApi: async () => { throw new Error('offline'); } }, 'unreachable'],
        [{ failApi: async () => ({ ok: true, status: 200, json: async () => { throw new Error('x'); } }) }, 'could not be parsed'],
        [{ json: { zones: 'no' } }, 'has no zones'],
    ])('shows an explicit error posture %#', async (opts, text) => {
        const root = mount();
        stubFetch(opts);
        await V.load();
        expect(root.querySelector('.ots-error').textContent).toContain(text);
    });

    it('keeps the tables when the diagram is missing', async () => {
        const root = mount();
        stubFetch({ failSvg: true });
        await V.load();
        expect(root.querySelector('[data-nwz-map] .ots-error').textContent).toContain('Diagram unavailable');
        V.select('zone', 'Z-OT-ELEC-A');
        expect(root.querySelector('[data-nwz-detail="zone"]')).not.toBeNull();
    });
});

describe('P5-B -- OT Security link and wiring', () => {
    it('OT-NET-02 and OT-NET-03 link to the network view; other checks do not', () => {
        const mk = (id) => ({ id, status: 'pass', title: 't', detail: 'd', reference: 'r' });
        expect(OTS.renderCheck(mk('OT-NET-02'))).toContain('href="#network"');
        expect(OTS.renderCheck(mk('OT-NET-03'))).toContain('href="#network"');
        expect(OTS.renderCheck(mk('OT-NET-01'))).not.toContain('href="#network"');
    });

    it('every nwz-* class the view emits has a CSS rule', () => {
        const css = readFileSync(resolve(ROOT, 'frontend/assets/app.css'), 'utf8');
        const defined = new Set([...css.matchAll(/\.([A-Za-z_][\w-]*)/g)].map((m) => m[1]));
        const src = readFileSync(resolve(ROOT, 'frontend/assets/js/views/network.js'), 'utf8');
        const emitted = new Set();
        for (const m of src.matchAll(/class(?:Name)?\s*=\s*["']([^"'<>{}$]+)["']/g)) {
            for (const t of m[1].split(/\s+/)) if (/^(nwz|ots)-[\w-]+$/.test(t)) emitted.add(t);
        }
        for (const t of ['nwz-selected', 'nwz-hot', 'nwz-svg', 'nwz-check-warn', 'nwz-check-fail', 'ots-check-link']) emitted.add(t);
        expect(emitted.size).toBeGreaterThanOrEqual(25);
        const unstyled = [...emitted].filter((c) => !defined.has(c)).sort();
        expect(unstyled).toEqual([]);
    });

    it('index.html mounts the view and the nav item; main.js initialises it', () => {
        const html = readFileSync(resolve(ROOT, 'frontend/index.html'), 'utf8');
        expect(html).toContain('<div class="view" id="view-network" hidden></div>');
        expect(html).toMatch(/<div class="nav-item" data-route="network">.*?Network &amp; Zones<\/div>/s);
        const ot = html.indexOf('data-route="ot-security"');
        const net = html.indexOf('data-route="network"');
        const bms = html.indexOf('data-route="bms"');
        expect(ot).toBeLessThan(net);
        expect(net).toBeLessThan(bms);
        const main = readFileSync(resolve(ROOT, 'frontend/assets/js/main.js'), 'utf8');
        expect(main).toContain('initNetworkView();');
    });
});
