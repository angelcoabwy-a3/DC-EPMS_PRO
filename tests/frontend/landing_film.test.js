/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — tests/frontend/landing_film.test.js
 * Polish P4-C: the campus film on the public landing.
 * ════════════════════════════════════════════════════════════════ */
import { describe, it, expect, afterEach, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { __landing_film_test__ as F } from '/assets/js/views/landing_film.js';

const ROOT = resolve(__dirname, '../..');
const html = readFileSync(resolve(ROOT, 'frontend/index.html'), 'utf8');
const shipped = JSON.parse(readFileSync(resolve(ROOT, 'frontend/assets/video/manifest.json'), 'utf8'));

const OK = {
    available: true,
    file: '/assets/video/campus_loop.mp4',
    poster: '/assets/video/campus_loop_poster.webp',
};

function mount() {
    const start = html.indexOf('<section class="landing-section" aria-labelledby="landing-film"');
    const end = html.indexOf('</section>', start) + '</section>'.length;
    document.body.innerHTML = html.slice(start, end);
}

afterEach(() => {
    document.body.innerHTML = '';
    vi.restoreAllMocks();
    F.reset();
});

describe('P4-C — filmPlan', () => {
    it('hides the film until a render is published', () => {
        expect(F.filmPlan(null).show).toBe(false);
        expect(F.filmPlan({ available: false, file: OK.file }).show).toBe(false);
        expect(F.filmPlan(shipped).show).toBe(shipped.available === true);
    });

    it('autoplays muted, but not with reduced motion or data saving', () => {
        expect(F.filmPlan(OK)).toMatchObject({ show: true, autoplay: true, controls: false });
        expect(F.filmPlan(OK, { reducedMotion: true })).toMatchObject({ autoplay: false, controls: true });
        expect(F.filmPlan(OK, { saveData: true })).toMatchObject({ autoplay: false, controls: true });
    });

    it('only plays same-origin files under /assets/video/', () => {
        for (const bad of ['https://evil.example/x.mp4', '/assets/video/../../x.mp4', 'javascript:alert(1)',
            '/assets/img/x.mp4', '/assets/video/a b.mp4']) {
            expect(F.filmPlan({ ...OK, file: bad }).show, bad).toBe(false);
        }
        expect(F.filmPlan({ ...OK, poster: 'https://evil.example/p.webp' }).poster).toBe('');
    });
});

describe('P4-C — applyFilm on the landing markup', () => {
    it('the section ships hidden and stays hidden without a render', () => {
        mount();
        const section = document.querySelector('[data-landing-film]');
        expect(section.hidden).toBe(true);
        expect(F.applyFilm({ show: false })).toBe(false);
        expect(section.hidden).toBe(true);
    });

    it('shows a muted inline loop with the poster when published', () => {
        mount();
        const v = document.querySelector('[data-landing-video]');
        v.play = vi.fn(() => Promise.resolve());
        expect(F.applyFilm(F.filmPlan(OK))).toBe(true);
        expect(document.querySelector('[data-landing-film]').hidden).toBe(false);
        expect(v.muted).toBe(true);
        expect(v.loop).toBe(true);
        expect(v.hasAttribute('playsinline')).toBe(true);
        expect(v.getAttribute('src')).toBe(OK.file);
        expect(v.getAttribute('poster')).toBe(OK.poster);
        expect(v.play).toHaveBeenCalled();
    });

    it('shows controls when the browser refuses autoplay', async () => {
        mount();
        const v = document.querySelector('[data-landing-video]');
        v.play = vi.fn(() => Promise.reject(new Error('NotAllowedError')));
        F.applyFilm(F.filmPlan(OK));
        await Promise.resolve();
        await Promise.resolve();
        expect(v.controls).toBe(true);
    });

    it('the caption says DESIGN CONCEPT and that heights are illustrative', () => {
        mount();
        const cap = document.querySelector('.landing-film figcaption').textContent;
        expect(cap).toContain('DESIGN CONCEPT');
        expect(cap).toMatch(/Heights are illustrative/);
    });
});
