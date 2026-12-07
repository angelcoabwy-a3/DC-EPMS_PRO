/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — frontend/assets/js/core/campus_model.js
 *
 * Polish P4-B1 (roadmap 05, ADR-026): turns the campus site plan
 * (GET /api/design/site-plan, backend/site_plan.py) into scene
 * descriptors for the Facility Overview campus. Pure: no three.js,
 * no DOM, so it is unit-tested on its own.
 *
 * Coordinates. The plan is in metres, origin at the south-west lot
 * corner, x east, y north. The scene is centred on the lot and scaled
 * by M_TO_WORLD (world = metres x M_TO_WORLD). Plan x -> world +x,
 * plan y (north) -> world -z, height -> world +y.
 *
 * Heights are NOT in the site plan (it is a 2D plan). The values in
 * HEIGHTS_M are presentation assumptions, labelled as such, and never
 * shown as data.
 *
 * Drill targets keep the Mission Control contract: building_a,
 * building_b, building_d and yard (the Phase 1 utility substation pad,
 * which stands for the Phase 1 yard).
 * ════════════════════════════════════════════════════════════════ */

export const M_TO_WORLD = 0.2;
// Frame margin around the lot in the iso view (1 = edge to edge).
export const VIEW_MARGIN = 1.15;

// Presentation assumptions (metres). Not in the plan; not data.
export const HEIGHTS_M = Object.freeze({
    building: 12,
    building_d: 16,
    building_c: 7,
    generator: 4,
    bess: 3,
    pad: 0.4,
    substation: 0.6,
});

// Site-plan object -> Mission Control drill id.
export const DRILL_IDS = Object.freeze({
    building_a: 'building_a',
    building_b: 'building_b',
    building_d: 'building_d',
    utility_sub_p1: 'yard',
});

const DISPLAY = Object.freeze({
    building_a: 'Building A · Phase 1 · 480 VAC 3-phase 2N',
    building_b: 'Building B · Phase 1 · 480 VAC 3-phase 2N',
    building_d: 'Building D · 800 VDC unipolar TN-S · design',
    yard: 'Yard · Phase 1 utility and generators · design basis',
});

function _num(v) {
    const n = Number(v);
    return Number.isFinite(n) ? n : NaN;
}

function _validRect(r) {
    return !!r && ['x', 'y', 'w', 'd'].every((k) => Number.isFinite(_num(r[k])))
        && _num(r.w) > 0 && _num(r.d) > 0;
}

/**
 * Plan rectangle -> world box {cx, cz, sx, sz} (centre and size on the
 * ground plane), given the lot size in metres.
 */
export function toWorldBox(rect, lot) {
    const lw = _num(lot.w);
    const ld = _num(lot.d);
    const cxM = _num(rect.x) + _num(rect.w) / 2 - lw / 2;
    const cyM = _num(rect.y) + _num(rect.d) / 2 - ld / 2;
    return {
        cx: cxM * M_TO_WORLD,
        cz: -cyM * M_TO_WORLD,
        sx: _num(rect.w) * M_TO_WORLD,
        sz: _num(rect.d) * M_TO_WORLD,
    };
}

function _heightFor(kind, id) {
    if (kind === 'building') {
        if (id === 'building_d') return HEIGHTS_M.building_d;
        if (id === 'building_c') return HEIGHTS_M.building_c;
        return HEIGHTS_M.building;
    }
    if (kind === 'generator') return HEIGHTS_M.generator;
    if (kind === 'bess') return HEIGHTS_M.bess;
    if (kind === 'area') {
        return /sub/.test(id) ? HEIGHTS_M.substation : HEIGHTS_M.pad;
    }
    return HEIGHTS_M.pad;
}

/**
 * Screen extent (world units) of a sx x sz ground rectangle seen from
 * the fixed iso camera (azimuth 30 deg, elevation 30 deg).
 *   width  = sx cos(az) + sz sin(az)
 *   height = (sx sin(az) + sz cos(az)) sin(el)
 */
export function isoExtent(sx, sz) {
    const s30 = 0.5;
    const c30 = Math.sqrt(3) / 2;
    return { w: sx * c30 + sz * s30, h: (sx * s30 + sz * c30) * s30 };
}

/** Ortho frustum height that shows the whole extent at this aspect. */
export function fitViewSize(fit, aspect) {
    const a = Number.isFinite(aspect) && aspect > 0 ? aspect : 16 / 9;
    return Math.max(fit.h, fit.w / a) * VIEW_MARGIN;
}

/**
 * Build the scene description from a site-plan payload.
 * Returns null when the payload is unusable (caller keeps its fallback).
 *
 * {
 *   lot:      {sx, sz}                       world size of the lot
 *   buildable:{cx, cz, sx, sz}
 *   boxes:    [{id, kind, phase, path, label, cx, cz, sx, sz, h, drillId}]
 *   units:    {generator: [...boxes], bess: [...boxes]}
 *   anchors:  {building_a: {x,y,z}, building_b, building_d, yard}
 *   flows:    [{from: {x,y,z}, to: {x,y,z}, design: bool, id}]
 *   viewSize: number                          ortho frustum height that frames the lot
 *   counts:   {generators, bess}
 * }
 */
export function buildCampus(payload) {
    if (!payload || !payload.lot || !Array.isArray(payload.buildings)) return null;
    const lot = payload.lot;
    if (!(_num(lot.w) > 0) || !(_num(lot.d) > 0)) return null;

    const boxes = [];
    const add = (obj, kind) => {
        if (!obj || !_validRect(obj.rect)) return;
        const wb = toWorldBox(obj.rect, lot);
        const id = String(obj.id || '');
        const drillId = DRILL_IDS[id] || null;
        boxes.push({
            id,
            kind,
            phase: Number(obj.phase) || 0,
            path: obj.path || null,
            label: String(obj.label || id),
            displayName: drillId ? DISPLAY[drillId] : String(obj.label || id),
            ...wb,
            h: _heightFor(kind, id) * M_TO_WORLD,
            drillId,
        });
    };
    payload.buildings.forEach((b) => add(b, 'building'));
    (payload.areas || []).forEach((a) => add(a, 'area'));

    const units = { generator: [], bess: [] };
    for (const u of payload.units || []) {
        if (!units[u.kind] || !_validRect(u.rect)) continue;
        const wb = toWorldBox(u.rect, lot);
        units[u.kind].push({
            id: String(u.id), kind: u.kind, phase: Number(u.phase) || 0, path: u.path || null,
            ...wb, h: _heightFor(u.kind, u.id) * M_TO_WORLD,
        });
    }

    const byId = Object.fromEntries(boxes.map((b) => [b.id, b]));
    const top = (b, extra = 0) => (b ? { x: b.cx, y: b.h + extra, z: b.cz } : null);
    const anchors = {
        building_a: top(byId.building_a, 1),
        building_b: top(byId.building_b, 1),
        building_d: top(byId.building_d, 1),
        yard: top(byId.utility_sub_p1, 1),
    };

    const flows = [];
    const src1 = top(byId.utility_sub_p1, 0.5);
    const src2 = top(byId.substation_35kv, 0.5);
    if (src1 && anchors.building_a) flows.push({ id: 'flow-a', from: src1, to: anchors.building_a, design: false });
    if (src1 && anchors.building_b) flows.push({ id: 'flow-b', from: src1, to: anchors.building_b, design: false });
    if (src2 && anchors.building_d) flows.push({ id: 'flow-d', from: src2, to: anchors.building_d, design: true });

    const bw = payload.buildable && _validRect(payload.buildable) ? toWorldBox(payload.buildable, lot) : null;
    const lotSx = _num(lot.w) * M_TO_WORLD;
    const lotSz = _num(lot.d) * M_TO_WORLD;
    // Iso view at 30 / 30 deg: the lot's screen height is about
    // sz * cos(az) * sin(el) + sx * sin(az) * sin(el); frame it with margin.
    const fit = isoExtent(lotSx, lotSz);
    const viewSize = fitViewSize(fit, 16 / 9);

    return {
        lot: { sx: lotSx, sz: lotSz },
        buildable: bw,
        boxes,
        units,
        anchors,
        flows,
        viewSize,
        fit,
        counts: { generators: units.generator.length, bess: units.bess.length },
    };
}

export const __campus_test__ = {
    toWorldBox, buildCampus, isoExtent, fitViewSize, M_TO_WORLD, VIEW_MARGIN, HEIGHTS_M, DRILL_IDS,
};
