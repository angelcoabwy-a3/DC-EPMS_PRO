/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — frontend/assets/js/views/landing_film.js
 *
 * Polish P4-C (D6 = Blender): the campus cinematic loop on the public
 * landing. The film is rendered on the operator's GPU by
 * scripts/cinematic/render_cinematic.ps1, which writes
 * /assets/video/manifest.json. Until a render is published the manifest
 * says available:false and the section stays hidden: no broken player,
 * no 404 on the public page.
 *
 * Autoplay only when allowed: muted, inline, and never when the visitor
 * asks for reduced motion or data saving (then the player shows its
 * controls and waits). Only same-origin /assets/video/ URLs are used.
 * ════════════════════════════════════════════════════════════════ */

const MANIFEST_URL = '/assets/video/manifest.json';
const SAFE_URL = /^\/assets\/video\/[A-Za-z0-9_.-]+\.(mp4|webp|jpg|png)$/;

let _done = false;

/** Pure: decide what to do with a manifest. */
export function filmPlan(manifest, { reducedMotion = false, saveData = false } = {}) {
    if (!manifest || manifest.available !== true) return { show: false, reason: 'not available' };
    if (!SAFE_URL.test(String(manifest.file || ''))) return { show: false, reason: 'unsafe file url' };
    const poster = SAFE_URL.test(String(manifest.poster || '')) ? manifest.poster : '';
    const autoplay = !reducedMotion && !saveData;
    return { show: true, file: manifest.file, poster, autoplay, controls: !autoplay };
}

function _prefs() {
    const mm = (q) => typeof matchMedia === 'function' && matchMedia(q).matches;
    const conn = typeof navigator !== 'undefined' ? navigator.connection : null;
    return { reducedMotion: mm('(prefers-reduced-motion: reduce)'), saveData: !!(conn && conn.saveData) };
}

/** Apply a plan to the landing markup. Returns true when shown. */
export function applyFilm(plan, root = document) {
    const section = root.querySelector('[data-landing-film]');
    const video = root.querySelector('[data-landing-video]');
    if (!section || !video) return false;
    if (!plan.show) {
        section.hidden = true;
        return false;
    }
    video.muted = true;
    video.loop = true;
    video.playsInline = true;
    video.setAttribute('playsinline', '');
    if (plan.poster) video.setAttribute('poster', plan.poster);
    video.controls = plan.controls;
    video.preload = plan.autoplay ? 'auto' : 'metadata';
    video.src = plan.file;
    section.hidden = false;
    if (plan.autoplay) {
        const p = video.play && video.play();
        if (p && typeof p.catch === 'function') {
            p.catch(() => { video.controls = true; });   // autoplay refused: let the visitor start it
        }
    }
    return true;
}

export async function initLandingFilm() {
    if (_done) return;
    _done = true;
    try {
        const r = await fetch(MANIFEST_URL, { cache: 'no-cache' });
        if (!r.ok) return;
        applyFilm(filmPlan(await r.json(), _prefs()));
    } catch (_e) {
        /* manifest unreachable: the landing stays as it is */
    }
}

export const __landing_film_test__ = {
    filmPlan, applyFilm, MANIFEST_URL, SAFE_URL, reset: () => { _done = false; },
};
