/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — frontend/assets/js/core/bldg_d_design.js
 *
 * Lots 14-15 (2026-11-27): Building D numbers the Power SLD draws, as
 * sized by the ADR-021 design model (backend/design_model.py, revision
 * 3). A pytest drift fence (tests/test_bldg_d_design_js.py) reads this
 * file and fails when a number here differs from the backend sizing,
 * so the drawing cannot drift from the design.
 *
 * Per path (2N, D-A and D-B):
 *   generator farm: 2 bus sections at 13.8 kV (3-phase AC), each
 *     13 sets of 3.2 MW, 12 required (N+1 per section);
 *   step-up 13.8 / 35 kV: 2 x 80 MVA, 1+1;
 *   rectifier group: 2 sections of 7 x 5 MW, 6 required per section,
 *     35 kV 3-phase AC in, 800 VDC unipolar TN-S out (S-VOCAB-01).
 * Pure module.
 * ════════════════════════════════════════════════════════════════ */

export const BLDG_D_DESIGN = Object.freeze({
    farm: Object.freeze({
        sections: 2,
        perSection: 13,
        requiredPerSection: 12,
        unitMw: 3.2,
        busKv: 13.8,
        sectionBusA: 2000,
    }),
    stepup: Object.freeze({ units: 2, mva: 80, redundancy: '1+1' }),
    rectifier: Object.freeze({ sections: 2, perSection: 7, requiredPerSection: 6, unitMw: 5 }),
});

/** Farm of one path: totals and per-section roster (design baseline). */
export function farmOfPath(path) {
    const f = BLDG_D_DESIGN.farm;
    const sets = f.sections * f.perSection;
    const p = String(path || 'a').toUpperCase();
    const sections = Array.from({ length: f.sections }, (_, s) => ({
        section: s + 1,
        units: Array.from({ length: f.perSection }, (_, i) => ({
            id: `${p}${s + 1}-G${String(i + 1).padStart(2, '0')}`,
            ratedMw: f.unitMw,
        })),
    }));
    return {
        path: p,
        sets,
        sections,
        perSection: f.perSection,
        requiredPerSection: f.requiredPerSection,
        unitMw: f.unitMw,
        installedMw: sets * f.unitMw,
        oneOutPerSectionMw: (sets - f.sections) * f.unitMw,
    };
}

/** One-line sizing text for the farm of a path. */
export function farmSizingText(path) {
    const f = farmOfPath(path);
    return `${f.sections.length} sections × (${f.requiredPerSection}+1) × ${f.unitMw} MW`
        + ` = ${f.sets} sets · ${f.installedMw.toFixed(1)} MW`;
}

/** Rectifier group label for a path. */
export function rectifierText() {
    const r = BLDG_D_DESIGN.rectifier;
    return `${r.sections} × ${r.perSection} × ${r.unitMw} MW`;
}
