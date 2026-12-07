/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO -- frontend/assets/js/views/network.js
 * Polish P5-B (decision D12) -- Network & Zones view (ADR-027).
 *
 * Renders the network and IT layer design from GET /api/design/network
 * and the generated diagram /assets/img/design/network_zones.svg (the
 * same file scripts/render_network_diagram.py keeps in sync with the
 * model). The view does not lay the map out itself: it inlines that
 * SVG and wires the zone and conduit elements it already tags with
 * data-id, so the map cannot disagree with the model or the design note.
 *
 * DESIGN CONCEPT for a simulated facility. Read-only (ADR-006): no
 * control here changes state, and the design model is static, so the
 * view loads once per activation and never polls.
 * S-SEC-01: every interpolated value goes through escapeHTML; the SVG
 * is parsed as image/svg+xml and stripped of scripts, event handlers
 * and external references before it is inserted.
 * Status is never conveyed by colour alone: every check carries text.
 * ════════════════════════════════════════════════════════════════ */

import { registerRoute } from '../core/router.js';
import { escapeHTML } from '../core/sanitize.js';

const VIEW_ID = 'view-network';
const ROUTE_ID = 'network';
const ENDPOINT = '/api/design/network';
const SVG_URL = '/assets/img/design/network_zones.svg';
const SVG_NS = 'http://www.w3.org/2000/svg';

let _routeRegistered = false;
let _state = { payload: null, selected: null, filter: '' };

function $root() {
    return document.getElementById(VIEW_ID);
}

// ─── Pure helpers ───────────────────────────────────────────────────
/** ISA-101: PASS stays grey, WARN amber, FAIL red; the label says it too. */
function checkBadge(status) {
    if (status === 'FAIL') return { cls: 'ots-badge ots-badge-high', label: 'FAIL' };
    if (status === 'WARN') return { cls: 'ots-badge ots-badge-medium', label: 'WARN' };
    if (status === 'PASS') return { cls: 'ots-badge', label: 'PASS' };
    return { cls: 'ots-badge', label: String(status || '?').toUpperCase() };
}

function summarizeChecks(checks) {
    const out = { PASS: 0, WARN: 0, FAIL: 0, total: 0 };
    for (const c of Array.isArray(checks) ? checks : []) {
        out.total += 1;
        if (c.status in out) out[c.status] += 1;
    }
    return out;
}

function conduitsOf(payload, zoneId) {
    return (payload && Array.isArray(payload.conduits) ? payload.conduits : [])
        .filter((c) => c.a === zoneId || c.b === zoneId);
}

/** Arrow text for a conduit seen from one of its zones. */
function flowText(conduit, fromZone) {
    const other = conduit.a === fromZone ? conduit.b : conduit.a;
    if (conduit.direction === 'both') return `to and from ${other}`;
    // direction "up": data flows from a to b; "down": from b to a.
    const source = conduit.direction === 'up' ? conduit.a : conduit.b;
    return source === fromZone ? `out to ${other}` : `in from ${other}`;
}

function assetsOf(payload, zoneId, filter) {
    const q = String(filter || '').trim().toLowerCase();
    return (payload && Array.isArray(payload.assets) ? payload.assets : [])
        .filter((a) => a.zone === zoneId)
        .filter((a) => !q || [a.id, a.kind, a.source, a.path].some((v) => String(v || '').toLowerCase().includes(q)));
}

function slText(zone) {
    return zone && zone.sl_t !== null && zone.sl_t !== undefined
        ? `SL-T ${zone.sl_t}` : 'SL-T n/a (outside the OT model)';
}

/**
 * Parse the generated SVG and keep only safe content. Returns an
 * SVGElement owned by `doc`, or null when the text is not a usable SVG.
 */
function sanitizeSvg(text, doc = document) {
    if (typeof text !== 'string' || !text.includes('<svg')) return null;
    let parsed;
    try {
        parsed = new DOMParser().parseFromString(text, 'image/svg+xml');
    } catch (_e) {
        return null;
    }
    const svg = parsed && parsed.documentElement;
    if (!svg || svg.nodeName.toLowerCase() !== 'svg' || parsed.querySelector('parsererror')) return null;
    for (const bad of [...svg.querySelectorAll('script, foreignObject, iframe, object, embed')]) bad.remove();
    for (const el of [svg, ...svg.querySelectorAll('*')]) {
        for (const attr of [...el.attributes]) {
            const name = attr.name.toLowerCase();
            const value = String(attr.value || '').trim().toLowerCase();
            const external = (name === 'href' || name === 'xlink:href') && !value.startsWith('#');
            if (name.startsWith('on') || external || value.startsWith('javascript:')) {
                el.removeAttribute(attr.name);
            }
        }
    }
    return doc.importNode(svg, true);
}

// ─── Render ─────────────────────────────────────────────────────────
function renderChecks(checks) {
    const s = summarizeChecks(checks);
    const chips = (Array.isArray(checks) ? checks : []).map((c) => {
        const b = checkBadge(c.status);
        return `
            <li class="nwz-check nwz-check-${escapeHTML(String(c.status || '').toLowerCase())}" data-check-id="${escapeHTML(c.id || '')}" title="${escapeHTML(c.detail || '')}">
                <span class="${b.cls}">${escapeHTML(b.label)}</span>
                <span class="nwz-check-id">${escapeHTML(c.id || '')}</span>
            </li>`;
    }).join('');
    const warned = (Array.isArray(checks) ? checks : []).filter((c) => c.status !== 'PASS');
    const notes = warned.map((c) => `
        <div class="nwz-check-note"><span class="${checkBadge(c.status).cls}">${escapeHTML(checkBadge(c.status).label)}</span>
            <span class="nwz-check-id">${escapeHTML(c.id || '')}</span> ${escapeHTML(c.detail || '')}</div>`).join('');
    return `
        <div class="nwz-checks-sum" data-pass="${s.PASS}" data-warn="${s.WARN}" data-fail="${s.FAIL}">
            Validator (backend/network_model.py): ${s.PASS} of ${s.total} checks pass, ${s.WARN} warning(s), ${s.FAIL} failure(s).
        </div>
        <ul class="nwz-checks">${chips}</ul>
        ${notes}`;
}

function renderZoneList(payload) {
    const zones = Array.isArray(payload.zones) ? payload.zones : [];
    return `<div class="nwz-zone-list" role="list" aria-label="Zones">${zones.map((z) => `
        <button type="button" role="listitem" class="nwz-zone-btn" data-nwz-zone="${escapeHTML(z.id)}">
            <span class="nwz-mono">${escapeHTML(z.id)}</span>
            <span class="nwz-dim">${escapeHTML(slText(z))} | ${escapeHTML(String(Number(z.assets) || 0))} assets</span>
        </button>`).join('')}</div>`;
}

function renderZoneDetail(payload, zoneId, filter) {
    const zone = (payload.zones || []).find((z) => z.id === zoneId);
    if (!zone) return '<div class="ots-empty">Unknown zone.</div>';
    const net = (payload.ot_networks || []).find((n) => n.zone === zoneId);
    const conduits = conduitsOf(payload, zoneId);
    const assets = assetsOf(payload, zoneId, filter);
    const total = assetsOf(payload, zoneId, '').length;
    const conduitRows = conduits.map((c) => `
        <tr>
            <td><button type="button" class="nwz-link" data-nwz-conduit="${escapeHTML(c.id)}">${escapeHTML(c.id)}</button></td>
            <td>${escapeHTML(flowText(c, zoneId))}</td>
            <td class="nwz-mono">${escapeHTML((c.protocols || []).join(', '))}</td>
        </tr>`).join('');
    const assetRows = assets.map((a) => `
        <tr>
            <td class="nwz-mono">${escapeHTML(a.id)}</td>
            <td>${escapeHTML(a.kind || '')}</td>
            <td>${escapeHTML(a.source === 'bms_tag' ? 'BMS tag' : 'site model')}</td>
            <td>${escapeHTML(a.path ? a.path.toUpperCase() : '-')}</td>
            <td>${a.writable ? '<span class="ots-badge ots-badge-medium">WRITABLE</span>' : 'read'}</td>
        </tr>`).join('');
    const isolatedNote = conduits.length === 0
        ? '<div class="nwz-sub">No conduit: this zone is isolated by design.</div>' : '';
    return `
        <div class="nwz-detail" data-nwz-detail="zone" data-zone-id="${escapeHTML(zone.id)}">
            <h3 class="nwz-detail-title">${escapeHTML(zone.id)}</h3>
            <div class="nwz-sub">${escapeHTML(zone.name || '')}</div>
            <table class="ots-kv"><tbody>
                <tr><td class="ots-k">Level</td><td class="ots-v">${escapeHTML(zone.level || '')}</td></tr>
                <tr><td class="ots-k">Kind</td><td class="ots-v">${escapeHTML(zone.kind || '')}</td></tr>
                <tr><td class="ots-k">Target security level</td><td class="ots-v">${escapeHTML(slText(zone))} <span class="nwz-tag">DESIGN</span></td></tr>
                <tr><td class="ots-k">Assets</td><td class="ots-v">${escapeHTML(String(total))} <span class="nwz-tag">MODEL</span></td></tr>
                ${net ? `<tr><td class="ots-k">OT network</td><td class="ots-v">${escapeHTML(`${net.topology}, ${net.switches} switches, ${net.route}`)} <span class="nwz-tag">ASSUMPTION</span></td></tr>` : ''}
            </tbody></table>
            ${isolatedNote}
            ${conduits.length ? `
            <table class="ots-table">
                <thead><tr><th>Conduit</th><th>Flow</th><th>Protocols</th></tr></thead>
                <tbody>${conduitRows}</tbody>
            </table>` : ''}
            ${total ? `
            <label class="nwz-filter">Filter assets
                <input type="search" data-nwz-filter value="${escapeHTML(filter || '')}" placeholder="id, type, path" autocomplete="off">
            </label>
            <div class="nwz-sub" data-nwz-count>${escapeHTML(String(assets.length))} of ${escapeHTML(String(total))} assets</div>
            <div class="nwz-assets">
                <table class="ots-table">
                    <thead><tr><th>Asset</th><th>Type</th><th>Source</th><th>Path</th><th>Access</th></tr></thead>
                    <tbody>${assetRows || '<tr><td colspan="5" class="ots-empty">No asset matches.</td></tr>'}</tbody>
                </table>
            </div>` : ''}
        </div>`;
}

function renderConduitDetail(payload, conduitId) {
    const c = (payload.conduits || []).find((x) => x.id === conduitId);
    if (!c) return '<div class="ots-empty">Unknown conduit.</div>';
    const dir = c.direction === 'both' ? 'both ways'
        : c.direction === 'up' ? `${c.a} to ${c.b}` : `${c.b} to ${c.a}`;
    return `
        <div class="nwz-detail" data-nwz-detail="conduit" data-conduit-id="${escapeHTML(c.id)}">
            <h3 class="nwz-detail-title">${escapeHTML(c.id)} <span class="nwz-tag">DESIGN</span></h3>
            <table class="ots-kv"><tbody>
                <tr><td class="ots-k">Between</td><td class="ots-v">
                    <button type="button" class="nwz-link" data-nwz-zone="${escapeHTML(c.a)}">${escapeHTML(c.a)}</button> and
                    <button type="button" class="nwz-link" data-nwz-zone="${escapeHTML(c.b)}">${escapeHTML(c.b)}</button></td></tr>
                <tr><td class="ots-k">Data flow</td><td class="ots-v">${escapeHTML(dir)}</td></tr>
                <tr><td class="ots-k">Protocols</td><td class="ots-v">${escapeHTML((c.protocols || []).join(', '))}</td></tr>
            </tbody></table>
            ${c.note ? `<div class="nwz-sub">${escapeHTML(c.note)}</div>` : ''}
        </div>`;
}

function renderConduitTable(payload) {
    const rows = (Array.isArray(payload.conduits) ? payload.conduits : []).map((c) => `
        <tr>
            <td><button type="button" class="nwz-link" data-nwz-conduit="${escapeHTML(c.id)}">${escapeHTML(c.id)}</button></td>
            <td class="nwz-mono">${escapeHTML(c.a)}</td>
            <td class="nwz-mono">${escapeHTML(c.b)}</td>
            <td>${escapeHTML(c.direction || '')}</td>
            <td class="nwz-mono">${escapeHTML((c.protocols || []).join(', '))}</td>
        </tr>`).join('');
    return `
        <table class="ots-table nwz-conduits">
            <thead><tr><th>Conduit</th><th>Zone A</th><th>Zone B</th><th>Flow</th><th>Protocols</th></tr></thead>
            <tbody>${rows}</tbody>
        </table>`;
}

function renderDetail(payload, selected, filter) {
    if (selected && selected.type === 'zone') return renderZoneDetail(payload, selected.id, filter);
    if (selected && selected.type === 'conduit') return renderConduitDetail(payload, selected.id);
    return `
        <div class="nwz-detail" data-nwz-detail="none">
            <div class="nwz-sub">Select a zone or a conduit on the map, or a zone below.</div>
        </div>`;
}

function renderFabrics(fabrics) {
    const f = fabrics || {};
    const phases = (o) => Object.keys(o || {}).sort();
    const label = (ph) => ph.replace('phase_', 'Phase ');
    const compute = phases(f.compute).map((ph) => {
        const v = f.compute[ph];
        return `
            <div class="nwz-fab" data-fabric="compute" data-phase="${escapeHTML(ph)}">
                <div class="nwz-fab-hdr">GPU scale-out, ${escapeHTML(label(ph))} <span class="nwz-tag">MODEL</span></div>
                <div class="nwz-fab-val">${escapeHTML(String(v.leaves))} leaf / ${escapeHTML(String(v.spines))} spine</div>
                <div class="nwz-sub">${escapeHTML(String(v.racks))} racks, ${escapeHTML(String(v.gpus))} GPUs, ${escapeHTML(String(v.planes))} plane(s), ${escapeHTML(String(v.gbps_per_gpu))} Gb/s per GPU</div>
            </div>`;
    }).join('');
    const fe = phases(f.front_end).map((ph) => {
        const v = f.front_end[ph];
        return `
            <div class="nwz-fab" data-fabric="front_end" data-phase="${escapeHTML(ph)}">
                <div class="nwz-fab-hdr">Front-end, ${escapeHTML(label(ph))} <span class="nwz-tag">MODEL</span></div>
                <div class="nwz-fab-val">${escapeHTML(String(v.leaves))} leaf / ${escapeHTML(String(v.spines))} spine</div>
                <div class="nwz-sub">${escapeHTML(String(v.endpoints))} endpoints</div>
            </div>`;
    }).join('');
    const mg = phases(f.management).map((ph) => {
        const v = f.management[ph];
        return `
            <div class="nwz-fab" data-fabric="management" data-phase="${escapeHTML(ph)}">
                <div class="nwz-fab-hdr">Out-of-band, ${escapeHTML(label(ph))} <span class="nwz-tag">MODEL</span></div>
                <div class="nwz-fab-val">${escapeHTML(String(v.switches))} switches</div>
                <div class="nwz-sub">${escapeHTML(String(v.ports_per_rack))} ports per rack</div>
            </div>`;
    }).join('');
    return `
        <div class="nwz-fabs">${compute}${fe}${mg}</div>
        <div class="nwz-sub">Switch counts are computed from the rack counts in pue_targets.yml and building_d.yml
            and from port figures that are assumptions unless network.yml names a source.
            Two tiers, non-blocking leaf-spine. Decision D10: open multi-vendor Ethernet, RoCEv2.</div>`;
}

function renderBody(payload) {
    const p = payload || {};
    const notes = (Array.isArray(p.notes) ? p.notes : []).map((n) => `<li>${escapeHTML(n)}</li>`).join('');
    return `
        <div class="ots-disclaimer" role="note">${escapeHTML(p.status || 'DESIGN CONCEPT')}.
            ${escapeHTML(p.provenance || '')}. Not a deployed network and not an IEC 62443-3-2 risk assessment.</div>
        <section class="ots-panel nwz-checks-panel">
            <h3>Design checks</h3>
            ${renderChecks(p.checks)}
        </section>
        <div class="nwz-grid">
            <section class="ots-panel nwz-map-panel">
                <h3>Zones and conduits <span class="nwz-tag">DESIGN</span></h3>
                <div class="nwz-map" data-nwz-map><div class="ots-empty">Loading the diagram...</div></div>
                <div class="nwz-sub">Arrows point the way data flows; up is toward the DMZ. Red: forbidden flow or isolated zone.
                    OT to enterprise or IT without the DMZ is also forbidden and checked, but not drawn.</div>
                ${renderConduitTable(p)}
            </section>
            <section class="ots-panel nwz-side">
                <h3>Detail</h3>
                <div data-nwz-detail-slot>${renderDetail(p, _state.selected, _state.filter)}</div>
                ${renderZoneList(p)}
            </section>
        </div>
        <section class="ots-panel">
            <h3>IT fabrics (computed)</h3>
            ${renderFabrics(p.fabrics)}
        </section>
        ${notes ? `<section class="ots-panel"><h3>Notes</h3><ul class="nwz-notes">${notes}</ul></section>` : ''}
        <div class="ots-foot">Source GET ${escapeHTML(ENDPOINT)} and the generated diagram ${escapeHTML(SVG_URL)}.
            Design note docs/design/NETWORK_DESIGN.md. Read-only (ADR-006).</div>`;
}

function renderShell() {
    const root = $root();
    if (!root || root.querySelector('[data-nwz-body]')) return;
    root.innerHTML = `
        <div class="view-hdr">
            <h2>Network &amp; Zones: OT and IT layer design</h2>
            <div class="view-sub">IEC 62443 style zones and conduits, the physical 2N split of the electrical OT networks, and the computed IT fabrics. Design concept.</div>
        </div>
        <div data-nwz-body><div class="ots-empty">Loading...</div></div>`;
}

function renderError(message) {
    const body = $root() && $root().querySelector('[data-nwz-body]');
    if (body) body.innerHTML = `<div class="ots-empty ots-error">${escapeHTML(message)}</div>`;
}

// ─── Selection ──────────────────────────────────────────────────────
function applyHighlight() {
    const root = $root();
    if (!root) return;
    const sel = _state.selected;
    for (const el of root.querySelectorAll('[data-nwz-map] .zone[data-id]')) {
        const on = !!sel && sel.type === 'zone' && el.getAttribute('data-id') === sel.id;
        el.classList.toggle('nwz-selected', on);
        el.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    const hot = new Set();
    if (sel && sel.type === 'zone' && _state.payload) {
        for (const c of conduitsOf(_state.payload, sel.id)) hot.add(c.id);
    }
    if (sel && sel.type === 'conduit') hot.add(sel.id);
    for (const el of root.querySelectorAll('[data-nwz-map] .conduit[data-id]')) {
        el.classList.toggle('nwz-hot', hot.has(el.getAttribute('data-id')));
    }
    for (const el of root.querySelectorAll('.nwz-zone-btn')) {
        el.classList.toggle('active', !!sel && sel.type === 'zone' && el.dataset.nwzZone === sel.id);
    }
}

function renderDetailSlot() {
    const slot = $root() && $root().querySelector('[data-nwz-detail-slot]');
    if (slot && _state.payload) slot.innerHTML = renderDetail(_state.payload, _state.selected, _state.filter);
}

function select(type, id, { reveal = false } = {}) {
    if (!_state.payload) return;
    const known = type === 'zone'
        ? (_state.payload.zones || []).some((z) => z.id === id)
        : (_state.payload.conduits || []).some((c) => c.id === id);
    if (!known) return;
    _state.selected = { type, id };
    _state.filter = '';
    renderDetailSlot();
    applyHighlight();
    // A click on the map leaves the detail panel below the fold: bring it up.
    const slot = reveal && $root() && $root().querySelector('[data-nwz-detail-slot]');
    if (slot && typeof slot.scrollIntoView === 'function') slot.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

function onFilter(value) {
    _state.filter = String(value || '');
    const root = $root();
    if (!root || !_state.payload || !_state.selected || _state.selected.type !== 'zone') return;
    // Re-render only the table rows and the count so the input keeps focus.
    const zid = _state.selected.id;
    const detail = document.createElement('div');
    detail.innerHTML = renderZoneDetail(_state.payload, zid, _state.filter);
    const newBody = detail.querySelector('.nwz-assets');
    const newCount = detail.querySelector('[data-nwz-count]');
    const body = root.querySelector('.nwz-assets');
    const count = root.querySelector('[data-nwz-count]');
    if (body && newBody) body.innerHTML = newBody.innerHTML;
    if (count && newCount) count.textContent = newCount.textContent;
}

function wireMap(svgEl) {
    for (const el of svgEl.querySelectorAll('.zone[data-id]')) {
        const id = el.getAttribute('data-id');
        el.setAttribute('tabindex', '0');
        el.setAttribute('role', 'button');
        el.setAttribute('aria-label', `Zone ${id}`);
    }
    for (const el of svgEl.querySelectorAll('.conduit[data-id]')) {
        el.setAttribute('aria-label', `Conduit ${el.getAttribute('data-id')}`);
    }
}

function onClick(ev) {
    const t = ev.target;
    if (!t || typeof t.closest !== 'function') return;
    const zoneBtn = t.closest('[data-nwz-zone]');
    if (zoneBtn) { select('zone', zoneBtn.getAttribute('data-nwz-zone')); return; }
    const conduitBtn = t.closest('[data-nwz-conduit]');
    if (conduitBtn) { select('conduit', conduitBtn.getAttribute('data-nwz-conduit'), { reveal: true }); return; }
    const zoneEl = t.closest('[data-nwz-map] .zone[data-id]');
    if (zoneEl) { select('zone', zoneEl.getAttribute('data-id'), { reveal: true }); return; }
    const conduitEl = t.closest('[data-nwz-map] .conduit[data-id]');
    if (conduitEl) select('conduit', conduitEl.getAttribute('data-id'), { reveal: true });
}

function onKeydown(ev) {
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    const t = ev.target;
    const zoneEl = t && typeof t.closest === 'function' && t.closest('[data-nwz-map] .zone[data-id]');
    if (zoneEl) {
        ev.preventDefault();
        select('zone', zoneEl.getAttribute('data-id'), { reveal: true });
    }
}

function onInput(ev) {
    const t = ev.target;
    if (t && t.matches && t.matches('[data-nwz-filter]')) onFilter(t.value);
}

let _wired = false;
function wireRoot() {
    const root = $root();
    if (!root || _wired) return;
    root.addEventListener('click', onClick);
    root.addEventListener('keydown', onKeydown);
    root.addEventListener('input', onInput);
    _wired = true;
}

// ─── Fetch + lifecycle ──────────────────────────────────────────────
async function loadSvg() {
    const slot = $root() && $root().querySelector('[data-nwz-map]');
    if (!slot) return;
    let text = null;
    try {
        const res = await fetch(SVG_URL);
        if (res && res.ok) text = await res.text();
    } catch (_e) {
        text = null;
    }
    const svg = sanitizeSvg(text);
    if (!svg) {
        slot.innerHTML = '<div class="ots-empty ots-error">Diagram unavailable. The tables in the detail panel still reflect the model.</div>';
        return;
    }
    // Crop to the map: the conduit table and legend under it are shown
    // by this view as HTML, larger and selectable.
    const vb = String(svg.getAttribute('viewBox') || '').split(/\s+/).map(Number);
    const cropH = Number(svg.getAttribute('data-diagram-height'));
    if (vb.length === 4 && vb.every(Number.isFinite) && Number.isFinite(cropH) && cropH > 0 && cropH < vb[3]) {
        svg.setAttribute('viewBox', `${vb[0]} ${vb[1]} ${vb[2]} ${cropH}`);
    }
    svg.removeAttribute('width');
    svg.removeAttribute('height');
    svg.classList.add('nwz-svg');
    wireMap(svg);
    slot.innerHTML = '';
    slot.appendChild(svg);
    applyHighlight();
}

async function load() {
    const root = $root();
    if (!root) return;
    renderShell();
    wireRoot();
    let res;
    try {
        res = await fetch(ENDPOINT);
    } catch (_e) {
        renderError('Network design endpoint unreachable.');
        return;
    }
    if (!res || !res.ok) {
        renderError(`Network design unavailable (HTTP ${res ? res.status : '?'}).`);
        return;
    }
    let payload;
    try {
        payload = await res.json();
    } catch (_e) {
        renderError('Network design response could not be parsed.');
        return;
    }
    if (!payload || !Array.isArray(payload.zones)) {
        renderError('Network design response has no zones.');
        return;
    }
    _state.payload = payload;
    const body = root.querySelector('[data-nwz-body]');
    if (body) body.innerHTML = renderBody(payload);
    await loadSvg();
}

function activate() {
    // The design model is static: load once, keep the selection.
    if (_state.payload && $root() && $root().querySelector('[data-nwz-map] svg')) return Promise.resolve();
    return load();
}

function initNetworkView() {
    if (_routeRegistered) return;
    registerRoute(ROUTE_ID, {
        viewId: VIEW_ID,
        activate: () => { activate(); },
    });
    _routeRegistered = true;
}

function reset() {
    _routeRegistered = false;
    _wired = false;
    _state = { payload: null, selected: null, filter: '' };
}

export { initNetworkView };

export const __network_test__ = {
    checkBadge,
    summarizeChecks,
    conduitsOf,
    flowText,
    assetsOf,
    slText,
    sanitizeSvg,
    renderChecks,
    renderZoneDetail,
    renderConduitDetail,
    renderConduitTable,
    renderFabrics,
    renderBody,
    load,
    activate,
    select,
    state: () => _state,
    reset,
    ENDPOINT,
    SVG_URL,
    SVG_NS,
};
