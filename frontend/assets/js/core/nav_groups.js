/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — core/nav_groups.js
 * Polish roadmap P2-A: behaviour of the grouped navigation.
 *
 *  - Labs (<details data-nav-group="labs">) is hidden when the backend
 *    reports mode "public" (GET /api/health) and opens by itself when
 *    the active route lives inside it.
 *  - The Optimizer entry is hidden while GET /api/optimizer/health
 *    answers 503 (service OFF on this host), so the nav does not offer
 *    a view that can only show an error.
 *
 *  Entries are hidden, never removed: other views navigate by clicking
 *  .nav-item[data-route=...], and a hash URL still reaches every view.
 * ════════════════════════════════════════════════════════════════ */

const HIDDEN_ATTR = 'data-nav-hidden';

function _hide(el, reason) {
    if (!el) return;
    el.hidden = true;
    el.setAttribute(HIDDEN_ATTR, reason);
}

function _show(el) {
    if (!el) return;
    el.hidden = false;
    el.removeAttribute(HIDDEN_ATTR);
}

/** Hide or show Labs for a backend mode string. */
export function applyMode(mode) {
    const labs = document.querySelector('[data-nav-group="labs"]');
    if (mode === 'public') _hide(labs, 'public-mode');
    else _show(labs);
}

/** Hide or show an entry by availability (true / false). */
export function applyAvailability(route, available) {
    const item = document.querySelector(`.nav-item[data-route="${route}"]`);
    if (available) _show(item);
    else _hide(item, 'unavailable');
}

/** Open Labs when the active entry is inside it. */
export function openGroupOfActive() {
    const active = document.querySelector('.panel-nav .nav-item.active');
    const group = active && active.closest('details[data-nav-group]');
    if (group) group.open = true;
}

export async function probeMode(fetchFn = fetch) {
    try {
        const r = await fetchFn('/api/health');
        if (!r.ok) return null;
        const d = await r.json();
        const mode = d && (d.mode || (d.checks && d.checks.mode));
        applyMode(mode || null);
        return mode || null;
    } catch (_e) {
        return null; // best effort: Labs stays as rendered
    }
}

export async function probeOptimizer(fetchFn = fetch) {
    try {
        const r = await fetchFn('/api/optimizer/health');
        // 503 = service OFF by design. Any other answer leaves it visible
        // (401 before login, network hiccups): never hide on a guess.
        applyAvailability('optimizer', r.status !== 503);
        return r.status;
    } catch (_e) {
        return null;
    }
}

let _initialised = false;

export function initNavGroups() {
    if (_initialised || typeof document === 'undefined') return;
    _initialised = true;
    const nav = document.getElementById('app-nav');
    if (!nav) return;
    // The router toggles .active on click and on hashchange; re-check after both.
    nav.addEventListener('click', () => setTimeout(openGroupOfActive, 0));
    window.addEventListener('hashchange', () => setTimeout(openGroupOfActive, 0));
    setTimeout(openGroupOfActive, 0);
    probeMode();
    probeOptimizer();
}

export const __nav_groups_test__ = { applyMode, applyAvailability, openGroupOfActive, probeMode, probeOptimizer };
