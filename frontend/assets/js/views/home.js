/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — frontend/assets/js/views/home.js
 *
 * Polish roadmap P3-B (decision D1 = A): the Facility Overview home.
 * views/overview.js keeps the KPIs, SHI and agent; views/mission_control.js
 * keeps the campus. This module only wires the two bands added below
 * them:
 *   band 2  capability tiles: [data-home-go] opens the named view by
 *           clicking its nav-item (the same path the sidebar uses, so
 *           the session gate, demo guard and nav highlight all apply).
 *   band 3  DRILL-01 call to action: [data-home-drill] asks Power & UPS
 *           to pre-select the drill (epms:drill-preselect), then opens
 *           it. It never starts the drill: a start resets the shared
 *           plant and needs a FACILITY_MANAGER session (ADR-006 spirit,
 *           a human starts it from the training panel).
 * ════════════════════════════════════════════════════════════════ */

const DRILL_ROUTE = 'power';
const DRILL_ID_RE = /^DRILL-\d{2}$/;
const ROUTE_RE = /^[a-z0-9_-]+$/;

let _initialized = false;

function _go(route) {
    if (!route || !ROUTE_RE.test(route)) return false;
    const item = document.querySelector(`.nav-item[data-route="${route}"]`);
    if (!item) {
        console.warn('[home] no nav-item for route=%s', route);
        return false;
    }
    item.click();
    return true;
}

function _openDrill(drillId) {
    if (!DRILL_ID_RE.test(drillId || '')) {
        console.warn('[home] refused drill id %s', drillId);
        return false;
    }
    document.dispatchEvent(new CustomEvent('epms:drill-preselect', {
        detail: { drillId },
    }));
    return _go(DRILL_ROUTE);
}

function _onClick(ev) {
    const drillBtn = ev.target.closest('[data-home-drill]');
    if (drillBtn) {
        ev.preventDefault();
        _openDrill(drillBtn.dataset.homeDrill);
        return;
    }
    const goBtn = ev.target.closest('[data-home-go]');
    if (goBtn) {
        ev.preventDefault();
        _go(goBtn.dataset.homeGo);
    }
}

/** Public entry — called once from main.js. */
export function initHomeView() {
    if (_initialized) return;
    const bands = document.querySelectorAll('#home-capabilities, #home-drill');
    if (!bands.length) {
        console.warn('[home] capability bands not in DOM');
        return;
    }
    bands.forEach((el) => el.addEventListener('click', _onClick));
    _initialized = true;
}

export const __home_test__ = {
    go: _go,
    openDrill: _openDrill,
    DRILL_ROUTE,
    reset: () => { _initialized = false; },
};
