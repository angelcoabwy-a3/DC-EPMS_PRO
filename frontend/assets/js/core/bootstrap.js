/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — frontend/assets/js/core/bootstrap.js
 * ROADMAP V11 T2.1 Vector 4c — the IIFE monolith's residual.
 *
 * This is the last ~120 LOC of the old app.js, promoted to an ES
 * module. With it, app.js is DELETED — Epic T2.1 (dismantle the
 * app.js IIFE) is closed: the frontend is now fully modular
 * (core/ + views/, all routed by core/router.js).
 *
 * Responsibilities:
 *   - MODULES: the route → {title, sub, kind} config table.
 *   - navigateTo(): the single nav entry point. Delegates every
 *     core/router.js-registered route to the declarative registry;
 *     only `maintenance` (MutationObserver-driven) and the
 *     `placeholder` views (Morpheus / Gemini / Omniverse) still use
 *     the inline branch.
 *   - setupRouter(): wires the nav-rail clicks.
 *   - renderPlaceholder(): the coming-soon stub views. A suggested-
 *     query chip deep-links into the Overview agent via the
 *     `epms:overview-ask` DOM event (views/overview.js listens).
 * ════════════════════════════════════════════════════════════════ */

import { APP_VERSION } from './version.js';
import { guardRoute } from './demo.js';
import { navigationBlocked, requestLogin } from './auth_gate.js';

const $ = (id) => document.getElementById(id);


/**
 * Release-engineering helper — overwrite every footer / header stamp
 * with the canonical APP_VERSION, then probe the backend to flag a
 * frontend/backend drift in the console. Defensive: the HTML literals
 * already carry the correct version, but rewriting via JS guarantees
 * a single source of truth even if the served HTML is stale (browser
 * cache, mid-deploy window). The /api/health probe is best-effort;
 * an unreachable backend silently leaves the literal in place.
 *
 * Returns the drift-probe Promise so callers (e.g. tests) can await
 * the async tail deterministically. Production callers (initBootstrap)
 * fire-and-forget — the catch keeps an unreachable backend silent.
 */
function _stampAppVersion() {
    document.querySelectorAll('[data-app-version-stamp]').forEach((el) => {
        el.textContent = `v${APP_VERSION}`;
    });
    return fetch('/api/health')
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => {
            if (!d || !d.version) return;
            if (d.version !== APP_VERSION) {
                console.warn(
                    `[bootstrap] version drift: frontend=v${APP_VERSION} `
                    + `backend=v${d.version}. Hard-reload (Ctrl+Shift+R) `
                    + 'to refresh the cached HMI bundle.',
                );
            }
        })
        .catch(() => { /* swallow — health probe is best-effort */ });
}

// ── Router + module config ─────────────────────────────────────────
const MODULES = {
    overview: null, // views/overview.js owns the route
    maintenance: {
        kind: 'maintenance',
        title: 'Maintenance — CMMS',
        sub: 'Asset registry · Work-order backlog · CET approvals',
    },
    scenarios: {
        kind: 'scenarios',
        title: 'Failure scenario simulator',
        sub: '10 critical scenarios with ODE-based 15-minute projections',
    },
    incidents: {
        kind: 'incidents',
        title: 'Incidents audit log',
        sub: 'All events from PostgreSQL - most recent first',
    },
    power: {
        kind: 'power',
        title: 'Power & UPS — Single-Line Diagram',
        sub: '2N · MV transfer 52-U / 52-GM · UPS bank 8 × Trinergy · RPP · busway',
    },
    cooling: {
        kind: 'cooling',
        title: 'Cooling (DLC) — P&ID Live View',
        sub: 'DLC loop · Heat rejection · Power path with 2N failover',
    },
    mops: {
        kind: 'mops',
        title: 'MOPs / SOPs / EOPs Library',
        sub: 'Indexed procedures from the corpus + LLM generator for new MOPs',
    },
    morpheus: {
        kind: 'placeholder',
        title: 'Morpheus OT Security',
        sub: 'SUPERSEDED - see the OT Security view. No traffic inspection is deployed',
        icon: '⌂', // house (security)
        // Release R1: the previous text described this as a running
        // system. Nothing here is deployed -- say so (honest scope).
        desc: 'This stub is no longer in the navigation: release R2-A replaced it with the OT Security view (platform posture self-checks). No NVIDIA Morpheus pipeline is deployed and no OT network traffic is inspected by this platform; the OT Security view reports that as an open finding against IEC 62443 principles. The chips below only open the AI Assistant with a reference question.',
        chips: [
            'Explain IEC 62443 SL-2 zone isolation requirements.',
            'What Morpheus baseline Modbus log rate is normal?',
            'Walk me through SOAR isolation on chiller OT anomaly.',
        ],
    },
    gemini: {
        kind: 'placeholder',
        title: 'Gemini Robotics-ER 1.6',
        sub: 'PLANNED - not connected. Vision-language reading of gauges and panels',
        icon: '⚫', // circle (robot)
        // Release R1: corrected. Gemini Robotics-ER 1.6 is a Google
        // vision-language MODEL, not an NVIDIA robot, and this
        // platform has no robot and no integration with it.
        desc: 'Not implemented. Gemini Robotics-ER 1.6 is a Google vision-language model for embodied reasoning (it reads instruments and reasons about a scene from images); it is not a robot, and this platform has no robot and no integration with the model today. Planned scope: photo-based instrument and panel reading as a draft observation for CET review. The chips below only open the AI Assistant with a reference question.',
        chips: [
            'Summarize the IR thermography procedure for PDU inspection.',
            'What should a CET verify on a breaker panel photo before a MOP step?',
            'Which gauge readings matter on a CDU during a rounds inspection?',
        ],
    },
    omniverse: {
        kind: 'placeholder',
        title: 'NVIDIA Omniverse',
        sub: 'SUPERSEDED - see the USD Export view. No Omniverse live-link exists',
        icon: '◎', // bullseye
        // Release R1: there is no Omniverse link. The 3D twin that
        // DOES exist is Mission Control (three.js) -- point there.
        desc: 'This stub is no longer in the navigation: release R2-C replaced it with the USD Export view, which downloads the site model as a static, schematic OpenUSD stage. There is no NVIDIA Omniverse live-link in this platform; the working 3D view of A3-Alpha Toronto Area is Mission Control (three.js). The chips below only open the AI Assistant with a reference question.',
        chips: [
            'Explain Omniverse Live-Link integration for EPMS.',
            'How does USD represent data center thermal zones?',
            'Walk me through a chillerFail scenario in the digital twin.',
        ],
    },
    topology: {
        kind: 'topology',
        title: 'Facility Topology (HLD/LLD)',
        sub: 'Live system-of-systems map with physics-driven node colouring',
    },
    bms: {
        kind: 'bms',
        title: 'BMS Connector',
        sub: 'BACnet/Modbus tag namespace — Niagara/EBI/EcoStruxure compatible',
    },
    site_topology: {
        kind: 'site_topology',
        title: 'Site Topology',
        sub: 'Physical hierarchy and 2N power chain analysis',
    },
    copilot: {
        kind: 'copilot',
        title: 'Facility Co-Pilot',
        sub: 'Tool-using LLM agent · Gemma 4 e2b · HITL drafts · NIST SP 800-82 audit',
    },
};

// ── Placeholder ("coming soon") stub renderer ──────────────────────
function renderPlaceholder(routeKey) {
    const cfg = MODULES[routeKey];
    if (!cfg || cfg.kind !== 'placeholder') return;
    $('ph-title').textContent = cfg.title;
    $('ph-sub').textContent = cfg.sub;
    $('ph-icon').textContent = cfg.icon;
    $('ph-desc').textContent = cfg.desc;
    const chipBox = $('ph-chips');
    chipBox.innerHTML = '';
    (cfg.chips || []).forEach((q) => {
        const c = document.createElement('div');
        c.className = 'chip';
        c.textContent = q;
        c.style.cursor = 'pointer';
        c.addEventListener('click', () => {
            // Jump to the Overview and ask the suggested query. The
            // Overview agent lives in views/overview.js now, so we
            // deep-link via a DOM event instead of a direct call.
            navigateTo('overview');
            document.dispatchEvent(new CustomEvent('epms:overview-ask', {
                detail: { query: q },
            }));
        });
        chipBox.appendChild(c);
    });
}

// P3-B: a retired route (e.g. #mission-control) lands on its canonical
// view; rewrite the hash so the address bar names the view on screen.
function _normaliseAliasHash(routeKey) {
    const r = window.__epmsRouter;
    if (!r || typeof r.resolveRoute !== 'function') return;
    const canon = r.resolveRoute(routeKey);
    if (!canon || canon === routeKey) return;
    if (window.location.hash !== `#${routeKey}`) return;
    if (typeof window !== 'undefined' && window.happyDOM) return;
    try {
        window.history.replaceState(null, '', `#${canon}`);
    } catch (_) { /* best-effort */ }
}

// ── Navigation ─────────────────────────────────────────────────────
function navigateTo(routeKey) {
    if (!routeKey) routeKey = 'overview';
    // Hackathon demo mode: a disallowed route (or an unknown one)
    // becomes the default view, never a hidden view or a blank page.
    // guardRoute() is a passthrough when demo mode is off.
    routeKey = guardRoute(routeKey);
    if (document.body) document.body.dataset.route = routeKey;

    // T2.2: ES-module routes are owned by core/router.js. Delegate any
    // registered route to it and return. After T2.1 closed, this covers
    // every view except `maintenance` + the `placeholder` stubs.
    if (window.__epmsRouter && window.__epmsRouter.isRegistered(routeKey)) {
        _normaliseAliasHash(routeKey);
        window.__epmsRouter.navigateTo(routeKey);
        return;
    }

    // Release R1: the legacy path below (placeholder stubs) needs the
    // same session guard the router applies to registered routes.
    if (navigationBlocked()) {
        requestLogin();
        return;
    }

    // Update nav active state
    document.querySelectorAll('.nav-item').forEach((n) => {
        n.classList.toggle('active', n.dataset.route === routeKey);
    });

    // Hide all views
    document.querySelectorAll('.view').forEach((v) => v.setAttribute('hidden', ''));

    const cfg = MODULES[routeKey];
    if (routeKey === 'overview' || !cfg) {
        // Defensive fallback — views/overview.js normally registers the
        // 'overview' route, so this branch only fires if it failed to load.
        const ov = $('view-overview');
        if (ov) ov.removeAttribute('hidden');
    } else if (cfg.kind === 'maintenance') {
        // v0.10.12: hand control to the ES-module renderer. We unhide
        // here so the MutationObserver in views/maintenance.js picks it
        // up immediately (no flash of overview).
        const v = $('view-maintenance');
        if (v) v.removeAttribute('hidden');
    } else if (cfg.kind === 'placeholder') {
        const v = $('view-placeholder');
        if (v) v.removeAttribute('hidden');
        renderPlaceholder(routeKey);
    }
}

function setupRouter() {
    document.querySelectorAll('.nav-item').forEach((item) => {
        item.addEventListener('click', () => {
            const route = item.dataset.route;
            if (route) {
                // Sync the URL hash so back/forward + bookmarks work.
                // Skip in happy-dom (vitest) -- happy-dom schedules a
                // hashchange timeout that throws inside Location.js
                // when document.title is null (common in test stubs).
                // Production browsers do not exhibit this.
                const isHappyDom = typeof window !== 'undefined' && window.happyDOM;
                if (!isHappyDom && window.location.hash !== `#${route}`) {
                    try {
                        window.history.replaceState(null, '', `#${route}`);
                    } catch (_) { /* belt-and-suspenders */ }
                }
                navigateTo(route);
            }
        });
    });

    // Direct-URL entry: read the hash on load so visiting
    // http://127.0.0.1:8080/#procedures-architect actually lands on
    // Procedure Architect (without this, the router only reacts to
    // nav-item clicks and direct hash URLs fall through to overview).
    window.addEventListener('hashchange', () => {
        const target = (window.location.hash || '').replace(/^#/, '');
        if (target) navigateTo(target);
    });

    // Initial route from URL hash. Run on next tick so any view that
    // registers via registerRoute() during module-init (procedures,
    // mission_control, etc.) has settled into __epmsRouter before we
    // route. Without the queueMicrotask, the early hash read can race
    // the route registrations and we silently fall through to overview.
    queueMicrotask(() => {
        const initialHash = (window.location.hash || '').replace(/^#/, '');
        if (initialHash && initialHash !== 'overview') {
            navigateTo(initialHash);
        }
    });
}

/** Release R1 -- land on the route named by the URL hash (default
 *  overview). main.js calls it right after a successful login: the
 *  login gate had hidden every view, and nothing re-revealed one, so
 *  the operator signed in to an empty main area until a nav click. */
export function navigateToCurrentRoute() {
    const fromHash = (window.location.hash || '').replace(/^#/, '');
    navigateTo(fromHash || 'overview');
}

/** Public entry — called once from main.js after all routes register. */
export function initBootstrap() {
    console.log(
        `%c DC-EPMS PRO v${APP_VERSION} %c a3semi %c Modular HMI — T2.1 closed`,
        'background:#00B8D4;color:#0B0D10;font-weight:700;padding:2px 6px;border-radius:2px;',
        'background:#1C2128;color:#00B8D4;padding:2px 6px;',
        'color:#9AA0A6;',
    );
    _stampAppVersion();
    setupRouter();
    console.log('[bootstrap] router glue ready — app.js IIFE eradicated (T2.1 Vector 4c)');
}

// ─── Test surface ──────────────────────────────────────────────────
export const __bootstrap_test__ = {
    MODULES,
    navigateTo,
    renderPlaceholder,
    setupRouter,
    navigateToCurrentRoute,
    stampAppVersion: _stampAppVersion,
    APP_VERSION,
};
