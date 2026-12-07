/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — tests/frontend/nav_groups.test.js
 * Polish roadmap P2-A: grouped navigation.
 * ════════════════════════════════════════════════════════════════ */
import { describe, it, expect, afterEach, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { __nav_groups_test__ as N } from '/assets/js/core/nav_groups.js';

const ROOT = resolve(__dirname, '../..');
const html = readFileSync(resolve(ROOT, 'frontend/index.html'), 'utf8');
const css = readFileSync(resolve(ROOT, 'frontend/assets/app.css'), 'utf8');
const nav = html.slice(html.indexOf('<nav class="panel-nav"'), html.indexOf('</nav>'));

const ROUTES = ['overview', 'scenarios', 'power', 'device-control', 'cooling', 'incidents', 'mops',
    'mop-verify', 'topology', 'bms', 'copilot', 'optimizer', 'procedures-architect', 'quantum',
    'ot-security', 'network', 'gemini', 'usd-export', 'site_topology', 'loto', 'maintenance', 'tech-assist',
    'multi-agent', 'rack-heatmap', 'hall-3d'];
// P3-B: 'mission-control' left the nav (merged into the home); the
// router keeps it as an alias of 'overview' (tests/frontend/home_p3b.test.js).

function mountNav() {
    document.body.innerHTML = nav + '</nav>';
}

afterEach(() => {
    document.body.innerHTML = '';
    vi.restoreAllMocks();
});

describe('P2-A — markup', () => {
    it('keeps every route exactly once (views navigate by clicking nav-items)', () => {
        for (const r of ROUTES) {
            const n = nav.split(`data-route="${r}"`).length - 1;
            expect(n, r).toBe(1);
        }
    });

    it('has the seven groups in order, each with a title', () => {
        const keys = [...nav.matchAll(/data-nav-group="([a-z]+)"/g)].map((m) => m[1]);
        expect(keys).toEqual(['operation', 'procedures', 'training', 'analysis', 'assistant', 'ot', 'labs']);
        expect([...nav.matchAll(/class="nav-group-title"/g)].length).toBe(7);
    });

    it('puts every nav-item inside a group', () => {
        mountNav();
        const items = [...document.querySelectorAll('.nav-item[data-route]')];
        expect(items.length).toBe(ROUTES.length);
        for (const el of items) expect(el.closest('[data-nav-group]'), el.dataset.route).not.toBeNull();
    });

    it('folds Labs (quantum, gemini) and leaves it closed by default', () => {
        mountNav();
        const labs = document.querySelector('details[data-nav-group="labs"]');
        expect(labs.open).toBe(false);
        expect([...labs.querySelectorAll('.nav-item')].map((e) => e.dataset.route)).toEqual(['quantum', 'gemini']);
    });

    it('drops the hackathon tag from MOP Verification', () => {
        expect(nav).not.toMatch(/hackathon/);
    });

    it('puts Operation first, so shortcuts 1..9 reach the operating views', () => {
        mountNav();
        const first = [...document.querySelectorAll('.nav-item[data-route]')].slice(0, 8).map((e) => e.dataset.route);
        expect(first).toEqual(['overview', 'incidents', 'power', 'device-control',
            'cooling', 'rack-heatmap', 'hall-3d', 'mops']);
    });

    it('every class the nav emits has a CSS rule', () => {
        for (const cls of ['nav-group', 'nav-group-title', 'nav-group-labs', 'nav-group-note']) {
            expect(css, cls).toContain(`.${cls}`);
        }
    });

    it('nav tags are no longer amber (amber is reserved for warnings)', () => {
        const rule = css.slice(css.indexOf('.nav-item-tag {'), css.indexOf('}', css.indexOf('.nav-item-tag {')));
        expect(rule).not.toMatch(/--warn/);
    });
});

describe('P2-A — behaviour', () => {
    it('hides Labs in public mode and shows it otherwise', () => {
        mountNav();
        const labs = document.querySelector('[data-nav-group="labs"]');
        N.applyMode('public');
        expect(labs.hidden).toBe(true);
        N.applyMode('local');
        expect(labs.hidden).toBe(false);
    });

    it('reads the mode from /api/health', async () => {
        mountNav();
        const f = vi.fn(async () => ({ ok: true, json: async () => ({ mode: 'public' }) }));
        expect(await N.probeMode(f)).toBe('public');
        expect(document.querySelector('[data-nav-group="labs"]').hidden).toBe(true);
    });

    it('hides Optimizer on 503 only', async () => {
        mountNav();
        const item = () => document.querySelector('.nav-item[data-route="optimizer"]');
        await N.probeOptimizer(async () => ({ status: 503 }));
        expect(item().hidden).toBe(true);
        expect(item().isConnected).toBe(true); // hidden, not removed
        await N.probeOptimizer(async () => ({ status: 401 }));
        expect(item().hidden).toBe(false);
        await N.probeOptimizer(async () => ({ status: 200 }));
        expect(item().hidden).toBe(false);
    });

    it('a failed probe changes nothing', async () => {
        mountNav();
        await N.probeOptimizer(async () => { throw new Error('offline'); });
        expect(document.querySelector('.nav-item[data-route="optimizer"]').hidden).toBe(false);
    });

    it('opens Labs when the active route is inside it', () => {
        mountNav();
        document.querySelectorAll('.nav-item').forEach((n) => n.classList.remove('active'));
        document.querySelector('.nav-item[data-route="quantum"]').classList.add('active');
        N.openGroupOfActive();
        expect(document.querySelector('details[data-nav-group="labs"]').open).toBe(true);
    });
});
