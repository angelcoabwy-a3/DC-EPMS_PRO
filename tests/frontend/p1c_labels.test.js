/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — tests/frontend/p1c_labels.test.js
 * Polish roadmap P1-C: DC-EPMS-054 (one Mission Control label) and
 * DC-EPMS-055 (design rack count vs racks modelled in the site model).
 * ════════════════════════════════════════════════════════════════ */
import { describe, it, expect, vi, afterEach } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

vi.mock('/assets/vendor/three.module.min.js', () => import('./three.mock.js'));

import { __mc_test__ } from '/assets/js/views/mission_control.js';
import { __overview_test__ } from '/assets/js/views/overview.js';

const html = fs.readFileSync(path.join(process.cwd(), 'frontend/index.html'), 'utf8');

afterEach(() => {
    document.body.innerHTML = '';
    vi.unstubAllGlobals();
});

describe('DC-EPMS-054 — Mission Control carries one provenance label', () => {
    it('nav entry has no "spike" tag (P3-B: the campus is on the home entry)', () => {
        expect(html).not.toMatch(/data-route="mission-control"/);
        const item = html.match(/<div class="nav-item[^"]*" data-route="overview">[\s\S]*?<\/div>/)[0];
        expect(item).not.toMatch(/spike/i);
        expect(item).toContain('Facility Overview');
    });

    it('view header says Simulated, not production', () => {
        expect(html).not.toMatch(/B1 production/i);
        expect(html).toMatch(/<span class="mc-tag mc-tag-sim"[^>]*>Simulated<\/span>/);
    });
});

describe('DC-EPMS-055 — design count vs modelled count', () => {
    const { rackNoteText } = __mc_test__;

    it('states modelled of design when both are known', () => {
        expect(rackNoteText(50, 118))
            .toBe('Rack counts: 50 of 118 Phase 1 design racks modelled in the site model.');
    });

    it('degrades without the design count or without data', () => {
        expect(rackNoteText(50, undefined)).toBe('Rack counts: 50 racks modelled in the site model.');
        expect(rackNoteText(undefined, 118)).toBe('Rack counts: racks modelled in the site model.');
    });

    it('header and boot splash mark the 118 / 250 / 368 figures as design', () => {
        expect(html).toContain('Design P1: 118 GB200 NVL72 / P2: 250 GB300 NVL72');
        expect(html).toContain('67 MW · 368 racks (design)');
        expect(html).toContain('<strong>Hardware (design):</strong>');
        expect(html).toContain('Blackwell fleet · design');
    });

    it('Overview fleet card shows the site model count from the CMMS rack assets', async () => {
        document.body.innerHTML = '<div id="kpi-racks-sub"></div>';
        const assets = [
            ...Array.from({ length: 30 }, () => ({ path: 'A' })),
            ...Array.from({ length: 20 }, () => ({ path: 'B' })),
            { path: 'D' },
        ];
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ assets }) })));
        await __overview_test__.fetchModelledRacks();
        expect(document.getElementById('kpi-racks-sub').textContent)
            .toBe('GB200 NVL72 DLC (Phase 1), kW provisioned. Site model: 50 racks');
    });

    it('Overview fleet card keeps the static text when the CMMS is unavailable', async () => {
        document.body.innerHTML = '<div id="kpi-racks-sub">GB200 NVL72 DLC (Phase 1), kW provisioned</div>';
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({}) })));
        await __overview_test__.fetchModelledRacks();
        expect(document.getElementById('kpi-racks-sub').textContent).toBe('GB200 NVL72 DLC (Phase 1), kW provisioned');
    });
});
