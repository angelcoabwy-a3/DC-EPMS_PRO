/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — tests/frontend/overview.test.js
 * ROADMAP V11 T2.1 Vector 4b — verifies the extracted Overview view.
 *
 * The Overview is the final view out of the IIFE monolith. Behaviour-
 * preserving smoke test: KPI binding, the incident strip (+ hostile
 * title escaping), the SHI panel, severity-class mapping, and that
 * initOverviewView() registers the 'overview' route. No browser, no
 * backend.
 * ════════════════════════════════════════════════════════════════ */
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';

import { __overview_test__, healthPill } from '/assets/js/views/overview.js';
import { isRegistered } from '/assets/js/core/router.js';

const { updateKPIs, renderIncidents, renderSiteHealth, severityClass,
    initOverviewView, setIncidents, reset } = __overview_test__;

// DC-EPMS-TEST-01: initOverviewView() fires the initial poll cycle
// (health / telemetry / incidents / SHI). Unstubbed, those relative
// fetches hit happy-dom's default origin (:3000) and leak unhandled
// ECONNREFUSED rejections when this file runs in isolation. Every
// fetcher bails cleanly on a non-ok response, so a blanket ok:false
// stub keeps the view code on its no-op paths.
beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
        ok: false, status: 503, json: async () => ({}),
    })));
});

afterEach(() => {
    reset();
    document.body.innerHTML = '';
    vi.unstubAllGlobals();
});

describe('T2.1 Vector 4b — views/overview.js KPIs + severity', () => {
    it('severityClass maps backend severities to CSS classes', () => {
        expect(severityClass('critical')).toBe('sev-critical');
        expect(severityClass('warning')).toBe('sev-warning');
        expect(severityClass(null)).toBe('sev-ok');
    });

    it('updateKPIs binds the telemetry KPI cards with threshold classes', () => {
        document.body.innerHTML = `
            <div id="kpi-pue"></div><div id="kpi-temp"></div>
            <div id="kpi-load"></div><div id="kpi-racks"></div>`;
        // DC-EPMS-051: crit band starts above 1.60 (config/pue_targets.yml).
        updateKPIs({ pue: 1.65, hall_temp_c: 36, it_load_kw: 5000, rack_count: 118, rack_tdp_kw: 142 });
        expect(document.getElementById('kpi-pue').textContent).toBe('1.650');
        expect(document.getElementById('kpi-pue').className).toContain('crit');
        expect(document.getElementById('kpi-racks').textContent).toBe('118 × 142kW');
    });
});

describe('T2.1 Vector 4b — views/overview.js incident strip', () => {
    it('renders incident rows and escapes a hostile incident title (XSS)', () => {
        document.body.innerHTML = '<div id="incident-list"></div>';
        setIncidents([
            { severity: 'critical', ts: '2026-05-19T10:00:00', title: 'Chiller-1 trip', status: 'open' },
            { severity: 'info', ts: '2026-05-19T09:00:00', title: '<img src=x onerror=alert(1)>', status: 'closed' },
        ]);
        renderIncidents();
        const list = document.getElementById('incident-list');
        expect(list.querySelectorAll('.incident-row')).toHaveLength(2);
        expect(list.querySelector('img')).toBeNull();
        expect(list.textContent).toContain('<img src=x onerror=alert(1)>');
    });

    it('shows the empty state when there are no incidents', () => {
        document.body.innerHTML = '<div id="incident-list"></div>';
        setIncidents([]);
        renderIncidents();
        expect(document.getElementById('incident-list').textContent).toContain('No incidents');
    });
});

describe('T2.1 Vector 4b — views/overview.js SHI panel + routing', () => {
    it('renderSiteHealth binds the Site Health Index value + bar', () => {
        document.body.innerHTML = `
            <div id="shi-value"></div>
            <div id="shi-bar"></div>
            <div id="shi-dot"></div>
            <div id="shi-weakest"></div>
            <div id="shi-cascades"></div>`;
        renderSiteHealth({
            site_health: 0.91, overall_severity: 'ok', weakest_module: 'heat_rejection',
            cascade_count: 0, module_healths: {}, module_severities: {},
        });
        expect(document.getElementById('shi-value').textContent).toBe('0.91');
        expect(document.getElementById('shi-bar').style.width).toBe('91%');
        expect(document.getElementById('shi-weakest').textContent).toBe('heat_rejection');
    });

    it('initOverviewView registers the overview route on core/router.js', () => {
        document.body.innerHTML = '<div id="view-overview"></div>';
        initOverviewView();
        expect(isRegistered('overview')).toBe(true);
    });
});


describe('DC-EPMS-071 — health pills tri-state', () => {
    function pill() {
        document.body.innerHTML = '<div class="status-pill" id="p"><span class="dot"></span><span class="lbl">x</span></div>';
        return document.getElementById('p');
    }
    it('disabled renders neutral "off", never the red down state', () => {
        const el = pill();
        healthPill(el, { status: 'disabled', reason: 'not deployed on this host' }, 'RAG (0)', 'RAG');
        expect(el.classList.contains('off')).toBe(true);
        expect(el.classList.contains('down')).toBe(false);
        expect(el.querySelector('.lbl').textContent).toBe('RAG · off');
        expect(el.title).toBe('not deployed on this host');
    });
    it('up and down still map to the existing classes', () => {
        const el = pill();
        healthPill(el, { status: 'disabled' }, 'PostgreSQL');
        healthPill(el, { status: 'up' }, 'PostgreSQL');
        expect(el.classList.contains('up')).toBe(true);
        expect(el.classList.contains('off')).toBe(false);
        expect(el.hasAttribute('title')).toBe(false);
        healthPill(el, { status: 'down' }, 'PostgreSQL');
        expect(el.classList.contains('down')).toBe(true);
    });
    it('reason text is set as text, not markup (S-SEC-01)', () => {
        const el = pill();
        healthPill(el, { status: 'disabled', reason: '<img src=x onerror=alert(1)>' }, 'Gemma 4');
        expect(el.querySelector('img')).toBeNull();
    });
});


describe('DC-EPMS-051 — PUE bands from config/pue_targets.yml', () => {
    const { pueClass, applyPueBands, pueBands, PUE_BANDS_DEFAULT,
        checkAdvisories } = __overview_test__;

    function phase1FromYaml() {
        const yml = fs.readFileSync(path.join(process.cwd(), 'config/pue_targets.yml'), 'utf8');
        const block = yml.split(/^phase_2:/m)[0].split(/^phase_1:/m)[1];
        const num = (key) => Number(block.match(new RegExp(`^\\s+${key}:\\s*([0-9.]+)`, 'm'))[1]);
        return { target: num('target_pue'), warn: num('warn_threshold'), crit: num('crit_threshold') };
    }

    it('defaults mirror the phase_1 block of config/pue_targets.yml (drift fence)', () => {
        expect({ ...PUE_BANDS_DEFAULT }).toEqual(phase1FromYaml());
    });

    it('classifies by band: ok up to warn, warn up to crit, crit above', () => {
        expect(pueClass(1.29)).toBe('ok');
        expect(pueClass(1.323)).toBe('ok');   // above target, inside the normal band
        expect(pueClass(1.45)).toBe('ok');
        expect(pueClass(1.50)).toBe('warn');
        expect(pueClass(1.61)).toBe('crit');
    });

    it('raises no PUE banner between target and warn (the old permanent banner)', () => {
        document.body.innerHTML = '<div id="advisory-zone"></div>';
        checkAdvisories({ pue: 1.323, hall_temp_c: 22 });
        expect(document.getElementById('advisory-zone').textContent).not.toMatch(/PUE/);
    });

    it('raises the warn banner above warn and the crit banner above crit', () => {
        document.body.innerHTML = '<div id="advisory-zone"></div>';
        const zone = document.getElementById('advisory-zone');
        checkAdvisories({ pue: 1.50, hall_temp_c: 22 });
        expect(zone.textContent).toContain('PUE above warning band');
        expect(zone.textContent).toContain('1.45');
        checkAdvisories({ pue: 1.65, hall_temp_c: 22 });
        expect(zone.textContent).toContain('PUE efficiency alert');
        expect(zone.textContent).toContain('1.60');
    });

    it('applies bands served by /api/physics/pue/phase_1 and updates the KPI sub-label', () => {
        document.body.innerHTML = '<div id="kpi-pue-sub"></div>';
        expect(applyPueBands({ target_pue: 1.25, warn_threshold: 1.35, crit_threshold: 1.5 })).toBe(true);
        expect(pueBands()).toEqual({ target: 1.25, warn: 1.35, crit: 1.5 });
        expect(pueClass(1.40)).toBe('warn');
        expect(document.getElementById('kpi-pue-sub').textContent).toBe('Target < 1.25 · warn > 1.35');
    });

    it('rejects malformed or inverted bands and keeps the defaults', () => {
        expect(applyPueBands(null)).toBe(false);
        expect(applyPueBands({ target_pue: '1.3', warn_threshold: 1.45, crit_threshold: 1.6 })).toBe(false);
        expect(applyPueBands({ target_pue: 1.3, warn_threshold: 1.7, crit_threshold: 1.6 })).toBe(false);
        expect(pueBands()).toEqual({ ...PUE_BANDS_DEFAULT });
    });
});
