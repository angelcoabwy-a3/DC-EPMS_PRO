/* ════════════════════════════════════════════════════════════════
 * DC-EPMS PRO — views/mission_control.js
 *
 * B1 — Mission Control (Tesla Megapack Grid Operations
 *                                  aesthetic, click-to-drill).
 *
 * Implements the contract from
 * docs/design/B1-mission-control-brief.md:
 *
 *   - 4 building meshes (A, B, D, Yard) with glass-panel
 *     translucent MeshStandardMaterial + EdgesGeometry overlays
 *   - OrthographicCamera at fixed isometric angle (30° / 30°)
 *   - HUD MODE overlay panels (glassmorphism): 4 cards at a fixed,
 *     draggable, localStorage-persisted corner layout — replaces the
 *     old world→screen projection that collapsed them into an
 *     unreadable central stack. Live data from /api/physics/pue
 *     + /api/cmms/assets + /api/cmms/work-orders. SVG connector lines
 *     keep the panel↔building cognitive anchor. See _hud* functions.
 *   - Animated power flow: cyan particle InstancedMesh sliding
 *     along CatmullRomCurve3 from Yard → A and Yard → B
 *   - Raycaster click on a building → smooth 0.6 s zoom-and-fade
 *     transition → programmatic nav to the correct detail view
 *
 * P4-B1 (ADR-026): when GET /api/design/site-plan answers, the scene
 * is the campus site plan (lot, setbacks, buildings, pads, 70 gensets
 * and 12 BESS blocks as instanced meshes, soft shadows rendered once,
 * ACES tone mapping) via core/campus_model.js. The hand-placed scene
 * below stays as the fallback when the plan is unavailable.
 *
 * Spike acceptance criteria from v0.10.3-b1-spike preserved:
 *   FPS HUD bottom-right + state.js subscribe + Raycaster pattern.
 * ════════════════════════════════════════════════════════════════ */

import * as THREE from '/assets/vendor/three.module.min.js';
import { subscribe, setState } from '../core/state.js';
import { registerAlias } from '../core/router.js';
import {
    buildCampus, fitViewSize, campusQuality, initialQualityLevel, MODES, nextMode,
} from '../core/campus_model.js';
import { governQuality } from '../core/hall3d_model.js';
// P4-B2: post-processing addons load on demand (_loadFxAddons), only
// when the campus boots; a failed load leaves the plain renderer path.
const FX_ADDONS = Object.freeze({
    composer: '/assets/vendor/three-addons/postprocessing/EffectComposer.js',
    render: '/assets/vendor/three-addons/postprocessing/RenderPass.js',
    bloom: '/assets/vendor/three-addons/postprocessing/UnrealBloomPass.js',
    output: '/assets/vendor/three-addons/postprocessing/OutputPass.js',
    room: '/assets/vendor/three-addons/environments/RoomEnvironment.js',
});
import { escapeHTML } from '../core/sanitize.js';

const API_BASE = '';

// ─── State ───────────────────────────────────────────────────────
let _initialized = false;
let _scene = null;
let _camera = null;
let _renderer = null;
let _rafId = null;
let _raycaster = null;
let _pointer = null;
let _hudFps = null;
let _hudDraw = null;
let _hudTris = null;
let _statusEl = null;
let _tooltipEl = null;
let _fadeEl = null;
let _overlayLayer = null;

// Buildings: {mesh, edges, id, displayName, anchor (world Vec3 above mesh top), cardEl}
let _buildings = [];
let _hovered = null;
let _liveData = {
    phase_1: { pue: null, racks: 0, mw: 0, anomaly: 0 },
    phase_2: { pue: null, racks: 0, mw: 0, anomaly: 0 },
};
let _hermesAlertHandler = null;   // T3.1: bound hermes:cmms-alert / :agent-consensus listener
let _transitioning = false;
let _transitionWatchdog = null;   // fail-safe timer for _transitioning (see _animateDrillDown)

// Particle flow
let _flowGroups = [];

// P4-B1: campus from config/design/site_plan.yml (null = legacy scene)
let _campus = null;
let _viewSize = 95;
const LEGACY_VIEW_SIZE = 95;

// P4-B2: post-processing, quality governor, day / night (campus only).
const MODE_LS_KEY = 'mc_campus_mode_v1';
let _composer = null;
let _bloom = null;
let _fx = null;                   // { hemi, key, groundMat, lotMat }
let _quality = { level: 2, low: 0, manual: false };
let _mode = 'night';
let _qWin = { frames: 0, t0: 0 };
let _ctrlEl = null;   // [{ instMesh, curve, count, speed, t[] }]

// FPS HUD
let _fpsBuffer = [];
let _lastFrameTs = 0;

// ─── HTML escape ─────────────────────────────────────────────────
// P4-B1: labels now come from the site-plan API; escape them.
function _esc(s) { return escapeHTML(String(s ?? '')); }

// ─── Status badge ────────────────────────────────────────────────
function _setStatus(text, tone) {
    if (!_statusEl) return;
    _statusEl.textContent = text;
    _statusEl.setAttribute('data-tone', tone || 'info');
}

// ─── Build the scene (production, glass-panel) ───────────────────
// ─── P4-B1: campus scene from the site plan (ADR-026) ───────────
// Geometry comes from GET /api/design/site-plan through
// core/campus_model.js. Footprints and positions are the plan's
// (assumptions, decision D5); heights are presentation values. Unit
// counts (70 generators, 12 BESS blocks) come from their owners.
const CAMPUS_COL = Object.freeze({
    ground: 0x0A0D11, lot: 0x141B22, setback: 0x2A3440, pad: 0x161C23,
    glass: 0x00B8D4, edge: 0x00B8D4, design: 0x9AA8B8, neutral: 0x3A4452,
    generator: 0xB38A2E, bess: 0x3F8F6B, pathA: 0x00B8D4, pathB: 0xA78BFA,
});

function _isoCamera(width, height, viewSize, target) {
    const aspect = width / height;
    const cam = new THREE.OrthographicCamera(
        (-viewSize * aspect) / 2, (viewSize * aspect) / 2,
         viewSize / 2,             -viewSize / 2,
        -400, 800,
    );
    const az = THREE.MathUtils.degToRad(30);
    const el = THREE.MathUtils.degToRad(30);
    const r = 160;
    cam.position.set(
        target.x + r * Math.cos(el) * Math.sin(az),
        target.y + r * Math.sin(el),
        target.z + r * Math.cos(el) * Math.cos(az),
    );
    cam.lookAt(target);
    cam.userData = { _origPos: cam.position.clone(), _origLook: target.clone() };
    return cam;
}

function _edgeBox(scene, geo, pos, color, opacity, dashed = false) {
    const mat = dashed
        ? new THREE.LineDashedMaterial({ color, dashSize: 1.2, gapSize: 0.7, transparent: true, opacity })
        : new THREE.LineBasicMaterial({ color, transparent: true, opacity });
    const e = new THREE.LineSegments(new THREE.EdgesGeometry(geo), mat);
    if (dashed) e.computeLineDistances();
    e.position.copy(pos);
    scene.add(e);
    return e;
}

function _buildCampusScene(width, height, campus) {
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0B0D10);

    // Lights: soft sky fill + one shadow-casting key (sun from the south-west).
    const hemi = new THREE.HemisphereLight(0x9fb4c8, 0x0b0d10, 0.55);
    scene.add(hemi);
    const key = new THREE.DirectionalLight(0xdcecff, 1.15);
    key.position.set(-40, 70, 45);
    key.castShadow = true;
    const half = Math.max(campus.lot.sx, campus.lot.sz) * 0.6;
    Object.assign(key.shadow.camera, { left: -half, right: half, top: half, bottom: -half, near: 1, far: 260 });
    const narrow = typeof window !== 'undefined' && window.innerWidth < 640;
    key.shadow.mapSize.set(narrow ? 1024 : 2048, narrow ? 1024 : 2048);
    key.shadow.bias = -0.0008;
    key.shadow.radius = 3;
    scene.add(key);
    const rim = new THREE.DirectionalLight(0x00B8D4, 0.2);
    rim.position.set(50, 25, -40);
    scene.add(rim);

    // Ground, lot and setback line.
    const ground = new THREE.Mesh(
        new THREE.PlaneGeometry(campus.lot.sx * 1.6, campus.lot.sz * 2.2),
        new THREE.MeshStandardMaterial({ color: CAMPUS_COL.ground, roughness: 0.95, metalness: 0 }),
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = -0.06;
    _fx = { hemi, key, groundMat: ground.material, lotMat: null, pads: [] };
    ground.receiveShadow = true;
    scene.add(ground);
    const lot = new THREE.Mesh(
        new THREE.PlaneGeometry(campus.lot.sx, campus.lot.sz),
        new THREE.MeshStandardMaterial({ color: CAMPUS_COL.lot, roughness: 0.9, metalness: 0.05 }),
    );
    lot.rotation.x = -Math.PI / 2;
    lot.position.y = -0.03;
    _fx.lotMat = lot.material;
    lot.receiveShadow = true;
    scene.add(lot);
    if (campus.buildable) {
        const b = campus.buildable;
        const pts = [
            [b.cx - b.sx / 2, b.cz - b.sz / 2], [b.cx + b.sx / 2, b.cz - b.sz / 2],
            [b.cx + b.sx / 2, b.cz + b.sz / 2], [b.cx - b.sx / 2, b.cz + b.sz / 2],
            [b.cx - b.sx / 2, b.cz - b.sz / 2],
        ].map(([x, z]) => new THREE.Vector3(x, 0.02, z));
        const line = new THREE.Line(
            new THREE.BufferGeometry().setFromPoints(pts),
            new THREE.LineDashedMaterial({ color: CAMPUS_COL.setback, dashSize: 1.5, gapSize: 1, transparent: true, opacity: 0.9 }),
        );
        line.computeLineDistances();
        scene.add(line);
    }

    // Buildings and pads.
    const drill = {};
    for (const bx of campus.boxes) {
        const geo = new THREE.BoxGeometry(bx.sx, bx.h, bx.sz);
        const pos = new THREE.Vector3(bx.cx, bx.h / 2, bx.cz);
        let mat;
        let mesh;
        if (bx.kind === 'building') {
            const isD = bx.id === 'building_d';
            const isC = bx.id === 'building_c';
            mat = new THREE.MeshStandardMaterial({
                color: isD ? CAMPUS_COL.design : (isC ? CAMPUS_COL.neutral : CAMPUS_COL.glass),
                metalness: isC ? 0.2 : 0.6, roughness: isC ? 0.7 : 0.25,
                transparent: true, opacity: isD ? 0.14 : (isC ? 0.55 : 0.22),
                emissive: isC ? 0x000000 : 0x002430, emissiveIntensity: isC ? 0 : 0.6,
            });
            mesh = new THREE.Mesh(geo, mat);
            mesh.castShadow = !isD;
            _edgeBox(scene, geo, pos, isD ? CAMPUS_COL.design : (isC ? CAMPUS_COL.neutral : CAMPUS_COL.edge),
                isD ? 0.7 : 0.95, isD);
        } else {
            const sub = /sub/.test(bx.id);
            mat = new THREE.MeshStandardMaterial({
                color: sub ? 0x1E262F : CAMPUS_COL.pad, roughness: 0.85, metalness: 0.1,
                // Drillable pad (Phase 1 yard) glows cyan on hover only.
                emissive: bx.drillId ? 0x00B8D4 : 0x000000, emissiveIntensity: 0,
            });
            mesh = new THREE.Mesh(geo, mat);
            mesh.receiveShadow = true;
            _fx.pads.push({ mat, sub });
            _edgeBox(scene, geo, pos, CAMPUS_COL.setback, 0.8);
        }
        mesh.position.copy(pos);
        mesh.userData = {
            id: bx.drillId || bx.id, displayName: bx.displayName,
            clickable: !!bx.drillId, baseEmissive: mat.emissiveIntensity,
        };
        scene.add(mesh);
        if (bx.drillId) drill[bx.drillId] = mesh;
    }

    // Counted units, one instance each (InstancedMesh per kind and path).
    const dummy = new THREE.Object3D();
    const unitGroups = [
        ['generator', 'a', CAMPUS_COL.generator, CAMPUS_COL.pathA],
        ['generator', 'b', CAMPUS_COL.generator, CAMPUS_COL.pathB],
        ['bess', 'a', CAMPUS_COL.bess, CAMPUS_COL.pathA],
        ['bess', 'b', CAMPUS_COL.bess, CAMPUS_COL.pathB],
    ];
    for (const [kind, path, color, rimColor] of unitGroups) {
        const list = (campus.units[kind] || []).filter((u) => u.path === path);
        if (!list.length) continue;
        const geo = new THREE.BoxGeometry(1, 1, 1);
        const mat = new THREE.MeshStandardMaterial({
            color, roughness: 0.55, metalness: 0.35,
            emissive: rimColor, emissiveIntensity: 0.08,
        });
        const inst = new THREE.InstancedMesh(geo, mat, list.length);
        inst.castShadow = true;
        inst.receiveShadow = true;
        list.forEach((u, i) => {
            dummy.position.set(u.cx, u.h / 2, u.cz);
            dummy.scale.set(u.sx, u.h, u.sz);
            dummy.updateMatrix();
            inst.setMatrixAt(i, dummy.matrix);
        });
        inst.instanceMatrix.needsUpdate = true;
        inst.userData = { kind, path, count: list.length };
        scene.add(inst);
    }

    const anchor = (k) => {
        const a = campus.anchors[k];
        return a ? new THREE.Vector3(a.x, a.y, a.z) : new THREE.Vector3();
    };
    _buildings = ['yard', 'building_a', 'building_b', 'building_d']
        .filter((k) => drill[k])
        .map((k) => ({
            mesh: drill[k], edges: null, id: k, displayName: drill[k].userData.displayName,
            anchor: anchor(k), cardEl: null,
        }));

    _viewSize = fitViewSize(campus.fit, width / height);
    const cam = _isoCamera(width, height, _viewSize, new THREE.Vector3(0, 0, 0));
    return { scene, camera: cam };
}

function _setupCampusFlow(scene, campus) {
    _flowGroups = [];
    const v = (p) => new THREE.Vector3(p.x, p.y, p.z);
    const curveOf = (f) => {
        const a = v(f.from);
        const b = v(f.to);
        const mid = new THREE.Vector3((a.x + b.x) / 2, Math.max(a.y, b.y) + 6, (a.z + b.z) / 2);
        return new THREE.CatmullRomCurve3([a, mid, b]);
    };
    const particleGeo = new THREE.SphereGeometry(0.35, 10, 8);
    const particleMat = new THREE.MeshBasicMaterial({ color: 0x67e8f9, transparent: true, opacity: 0.95 });
    for (const f of campus.flows) {
        const curve = curveOf(f);
        const geo = new THREE.BufferGeometry().setFromPoints(curve.getPoints(48));
        if (f.design) {
            const line = new THREE.Line(geo, new THREE.LineDashedMaterial({
                color: 0x6a7a8b, dashSize: 1.2, gapSize: 0.8, transparent: true, opacity: 0.5,
            }));
            line.computeLineDistances();
            scene.add(line);
            continue;   // design: no animated flow
        }
        scene.add(new THREE.Line(geo, new THREE.LineBasicMaterial({ color: 0x00B8D4, transparent: true, opacity: 0.2 })));
        const n = 14;
        const inst = new THREE.InstancedMesh(particleGeo, particleMat, n);
        inst.frustumCulled = false;
        scene.add(inst);
        _flowGroups.push({ instMesh: inst, curve, count: n, speed: 0.12, t: Array.from({ length: n }, (_, i) => i / n) });
    }
}

// ─── P4-B2: sky, bloom, quality governor, day / night ───────────
function _skyTexture(top, bottom) {
    if (typeof document === 'undefined') return null;
    const c = document.createElement('canvas');
    c.width = 2;
    c.height = 256;
    const g = c.getContext && c.getContext('2d');
    if (!g) return null;
    const grad = g.createLinearGradient(0, 0, 0, 256);
    grad.addColorStop(0, top);
    grad.addColorStop(1, bottom);
    g.fillStyle = grad;
    g.fillRect(0, 0, 2, 256);
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    return t;
}

function _loadMode() {
    try {
        const m = window.localStorage.getItem(MODE_LS_KEY);
        return m === 'day' ? 'day' : 'night';
    } catch { return 'night'; }
}

function _applyMode(mode) {
    _mode = mode === 'day' ? 'day' : 'night';
    const m = MODES[_mode];
    if (_scene) {
        const old = _scene.background;
        _scene.background = _skyTexture(m.skyTop, m.skyBottom) || new THREE.Color(m.skyBottom);
        if (old && old.isTexture) old.dispose();
        _scene.environmentIntensity = m.env;
    }
    if (_fx) {
        _fx.hemi.intensity = m.hemi;
        _fx.key.intensity = m.key;
        _fx.groundMat.color.setHex(m.ground);
        if (_fx.lotMat) _fx.lotMat.color.setHex(m.lot);
        for (const p of _fx.pads || []) p.mat.color.setHex(p.sub ? m.substation : m.pad);
    }
    if (_renderer) {
        _renderer.toneMappingExposure = m.exposure;
        _renderer.shadowMap.needsUpdate = true;
    }
    if (_bloom) {
        _bloom.strength = m.bloomStrength;
        _bloom.threshold = m.bloomThreshold;
    }
    try { window.localStorage.setItem(MODE_LS_KEY, _mode); } catch { /* storage unavailable */ }
    _refreshControls();
}

function _applyQuality(q) {
    _quality = q;
    const set = campusQuality(q.level);
    if (_bloom) _bloom.enabled = set.bloom;
    if (_renderer) {
        const pr = Math.min(window.devicePixelRatio || 1, set.pixelRatio);
        _renderer.setPixelRatio(pr);
        if (_composer) _composer.setPixelRatio(pr);
        if (_renderer.shadowMap.enabled !== set.shadows) {
            _renderer.shadowMap.enabled = set.shadows;
            // Materials compile with or without shadow code: rebuild them.
            if (_scene) _scene.traverse((o) => { if (o.material) o.material.needsUpdate = true; });
        }
        _renderer.shadowMap.needsUpdate = true;
    }
    _resize();
    _refreshControls();
}

function _refreshControls() {
    if (!_ctrlEl) return;
    const mb = _ctrlEl.querySelector('[data-mc-mode]');
    const qb = _ctrlEl.querySelector('[data-mc-quality]');
    if (mb) mb.textContent = _mode === 'day' ? 'Day' : 'Night';
    if (qb) qb.textContent = campusQuality(_quality.level).label + (_quality.manual ? '' : ' (auto)');
}

function _buildControls(wrap) {
    if (_ctrlEl || !wrap) return;
    const el = document.createElement('div');
    el.className = 'mc-ctrl';
    el.innerHTML =
        '<button type="button" class="mc-ctrl-btn" data-mc-mode title="Lighting: night or day">Night</button>'
        + '<button type="button" class="mc-ctrl-btn" data-mc-quality '
        + 'title="Rendering quality. Drops automatically below 30 fps; click to set it by hand.">HIGH</button>'
        + '<span class="mc-ctrl-note">procedural sky, heights illustrative</span>';
    el.addEventListener('click', (e) => {
        if (e.target.closest('[data-mc-mode]')) _applyMode(nextMode(_mode));
        else if (e.target.closest('[data-mc-quality]')) {
            _applyQuality({ level: (_quality.level + 2) % 3, low: 0, manual: true });   // HIGH -> LOW -> MEDIUM
        }
    });
    wrap.appendChild(el);
    _ctrlEl = el;
}

async function _loadFxAddons() {
    const [c, r, b, o, e] = await Promise.all([
        import(FX_ADDONS.composer), import(FX_ADDONS.render), import(FX_ADDONS.bloom),
        import(FX_ADDONS.output), import(FX_ADDONS.room),
    ]);
    return {
        EffectComposer: c.EffectComposer, RenderPass: r.RenderPass, UnrealBloomPass: b.UnrealBloomPass,
        OutputPass: o.OutputPass, RoomEnvironment: e.RoomEnvironment,
    };
}

async function _setupCampusFx(wrap, w, h) {
    try {
        const A = await _loadFxAddons();
        const pmrem = new THREE.PMREMGenerator(_renderer);
        _scene.environment = pmrem.fromScene(new A.RoomEnvironment(), 0.04).texture;
        pmrem.dispose();
        const composer = new A.EffectComposer(_renderer);
        composer.addPass(new A.RenderPass(_scene, _camera));
        _bloom = new A.UnrealBloomPass(new THREE.Vector2(Math.max(1, w / 2), Math.max(1, h / 2)), 0.55, 0.4, 0.62);
        composer.addPass(_bloom);
        composer.addPass(new A.OutputPass());
        composer.setSize(w, h);
        _composer = composer;
    } catch (e) {
        // Plain renderer path: no bloom, no environment reflections.
        console.warn('[mission_control] post-processing unavailable:', e);
        _composer = null;
        _bloom = null;
    }
    _buildControls(wrap);
    const coarse = typeof matchMedia === 'function' && matchMedia('(pointer: coarse)').matches;
    _applyMode(_loadMode());
    _applyQuality({ level: initialQualityLevel({ width: window.innerWidth, coarsePointer: coarse }), low: 0, manual: false });
}

async function _fetchCampus() {
    try {
        const r = await fetch(`${API_BASE}/api/design/site-plan`);
        if (!r.ok) return null;
        return buildCampus(await r.json());
    } catch (e) {
        console.warn('[mission_control] site plan unavailable, legacy scene:', e);
        return null;
    }
}

function _buildScene(width, height) {
    if (_campus) return _buildCampusScene(width, height, _campus);
    _viewSize = LEGACY_VIEW_SIZE;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0B0D10);

    // ── Lights ──────────────────────────────────────────────────
    scene.add(new THREE.AmbientLight(0x202830, 0.55));
    const key = new THREE.DirectionalLight(0xcceaff, 0.9);
    key.position.set(-50, 80, 35);
    scene.add(key);
    const fill = new THREE.DirectionalLight(0x00B8D4, 0.18);
    fill.position.set(40, 30, -20);
    scene.add(fill);

    // ── Iso ortho camera ────────────────────────────────────────
    const aspect = width / height;
    const viewSize = 95;
    const cam = new THREE.OrthographicCamera(
        (-viewSize * aspect) / 2, (viewSize * aspect) / 2,
         viewSize / 2,             -viewSize / 2,
        -200, 500,
    );
    const az = THREE.MathUtils.degToRad(30);
    const el = THREE.MathUtils.degToRad(30);
    const r = 100;
    cam.position.set(
        r * Math.cos(el) * Math.sin(az),
        r * Math.sin(el),
        r * Math.cos(el) * Math.cos(az),
    );
    cam.lookAt(0, 0, 0);
    cam.userData = { _origPos: cam.position.clone(), _origLook: new THREE.Vector3(0, 0, 0) };

    // ── Yard plate (subtle grid via opacity gradient) ──────────
    const yardGeo = new THREE.PlaneGeometry(140, 90);
    const yardMat = new THREE.MeshStandardMaterial({
        color: 0x0E1318, metalness: 0.15, roughness: 0.9,
        side: THREE.DoubleSide,
    });
    const yard = new THREE.Mesh(yardGeo, yardMat);
    yard.rotation.x = -Math.PI / 2;
    yard.position.y = -0.05;
    yard.userData = { id: 'yard', displayName: 'Yard · A3-Alpha · Path C2', clickable: true };
    scene.add(yard);

    // Subtle grid lines on the yard for spatial cue
    const gridHelper = new THREE.GridHelper(140, 14, 0x14202a, 0x0e1620);
    gridHelper.position.y = 0.01;
    scene.add(gridHelper);

    // ── Building A (Phase 1, deployed) ────────────────────────
    const aGeo = new THREE.BoxGeometry(28, 12, 18);
    const glassMat = new THREE.MeshStandardMaterial({
        color: 0x00B8D4, metalness: 0.85, roughness: 0.18,
        transparent: true, opacity: 0.16,
        emissive: 0x002430, emissiveIntensity: 0.6,
    });
    const buildingA = new THREE.Mesh(aGeo, glassMat);
    buildingA.position.set(-22, 6, -8);
    buildingA.userData = { id: 'building_a', displayName: 'Building A · A3-Alpha · Path C2', clickable: true };
    scene.add(buildingA);
    const aEdges = new THREE.LineSegments(
        new THREE.EdgesGeometry(aGeo),
        new THREE.LineBasicMaterial({ color: 0x00B8D4, transparent: true, opacity: 0.95 }),
    );
    aEdges.position.copy(buildingA.position);
    scene.add(aEdges);

    // ── Building B (Phase 1, mirror) ──────────────────────────
    const buildingB = new THREE.Mesh(aGeo.clone(), glassMat.clone());
    buildingB.position.set(22, 6, -8);
    buildingB.userData = { id: 'building_b', displayName: 'Building B · A3-Alpha · Path C2', clickable: true };
    scene.add(buildingB);
    const bEdges = new THREE.LineSegments(
        new THREE.EdgesGeometry(buildingB.geometry),
        new THREE.LineBasicMaterial({ color: 0x00B8D4, transparent: true, opacity: 0.95 }),
    );
    bEdges.position.copy(buildingB.position);
    scene.add(bEdges);

    // ── Building D (Phase 2, design — dim + dashed edges) ─────
    const dGeo = new THREE.BoxGeometry(40, 18, 25);
    const dMat = new THREE.MeshStandardMaterial({
        color: 0x6a7a8b, metalness: 0.3, roughness: 0.55,
        transparent: true, opacity: 0.06,
    });
    const buildingD = new THREE.Mesh(dGeo, dMat);
    buildingD.position.set(0, 9, 22);
    buildingD.userData = { id: 'building_d', displayName: 'Building D · 800 VDC unipolar TN-S · design', clickable: true };
    scene.add(buildingD);
    const dEdges = new THREE.LineSegments(
        new THREE.EdgesGeometry(dGeo),
        new THREE.LineDashedMaterial({
            color: 0x9aa8b8, dashSize: 1.6, gapSize: 0.8,
            transparent: true, opacity: 0.55,
        }),
    );
    dEdges.computeLineDistances();
    dEdges.position.copy(buildingD.position);
    scene.add(dEdges);

    _buildings = [
        { mesh: yard,      edges: null,    id: 'yard',        displayName: yard.userData.displayName,      anchor: new THREE.Vector3(-30, 4, 18),  cardEl: null },
        { mesh: buildingA, edges: aEdges,  id: 'building_a',  displayName: buildingA.userData.displayName, anchor: new THREE.Vector3(-22, 14, -8), cardEl: null },
        { mesh: buildingB, edges: bEdges,  id: 'building_b',  displayName: buildingB.userData.displayName, anchor: new THREE.Vector3( 22, 14, -8), cardEl: null },
        { mesh: buildingD, edges: dEdges,  id: 'building_d',  displayName: buildingD.userData.displayName, anchor: new THREE.Vector3(  0, 19, 22), cardEl: null },
    ];

    // ── Yard fixtures (visual cues, not clickable) ────────────
    const fxMat = new THREE.MeshStandardMaterial({
        color: 0xf59e0b, metalness: 0.5, roughness: 0.4,
        emissive: 0x2a1d05, emissiveIntensity: 0.3,
    });
    const fxEdgeMat = new THREE.LineBasicMaterial({ color: 0xfbbf24, transparent: true, opacity: 0.55 });
    const fixtures = [
        { pos: [-32,  1.5,  18], size: [4, 3, 4] },     // utility intake
        { pos: [-22,  1.0,  22], size: [3, 2, 3] },     // mvtc_a (MV transfer, 13.8 kV)
        { pos: [-12,  1.0,  22], size: [3, 2, 3] },     // mvtc_b (MV transfer, 13.8 kV)
        { pos: [ 12,  1.5,  22], size: [4, 3, 4] },     // gensets cluster
        { pos: [ 28,  2.0,  18], size: [5, 4, 5] },     // chiller plant
    ];
    for (const f of fixtures) {
        const g = new THREE.BoxGeometry(...f.size);
        const m = new THREE.Mesh(g, fxMat);
        m.position.set(...f.pos);
        scene.add(m);
        const eg = new THREE.LineSegments(new THREE.EdgesGeometry(g), fxEdgeMat);
        eg.position.copy(m.position);
        scene.add(eg);
    }

    return { scene, camera: cam };
}

// ─── Power flow particles (Yard → A and Yard → B) ──────────────
function _setupPowerFlow(scene) {
    _flowGroups = [];
    const buildPath = (from, to) => {
        // Curve goes up out of yard, arcs over, descends into building roof
        const mid = new THREE.Vector3(
            (from.x + to.x) / 2, Math.max(from.y, to.y) + 8, (from.z + to.z) / 2,
        );
        return new THREE.CatmullRomCurve3([from.clone(), mid, to.clone()]);
    };
    const yardSrc = new THREE.Vector3(-30, 3, 18);
    const aDst = new THREE.Vector3(-22, 12, -8);
    const bDst = new THREE.Vector3( 22, 12, -8);
    const dDst = new THREE.Vector3(  0, 18, 22);

    // ── Static curve preview lines (subtle, behind particles) ──
    const flowLineMat = new THREE.LineBasicMaterial({
        color: 0x00B8D4, transparent: true, opacity: 0.18,
    });
    [[yardSrc, aDst], [yardSrc, bDst]].forEach(([a, b]) => {
        const curve = buildPath(a, b);
        const points = curve.getPoints(48);
        const geo = new THREE.BufferGeometry().setFromPoints(points);
        scene.add(new THREE.Line(geo, flowLineMat));
    });

    // Building D dashed line (no animation — design)
    const dCurve = buildPath(yardSrc, dDst);
    const dPoints = dCurve.getPoints(48);
    const dDashedGeo = new THREE.BufferGeometry().setFromPoints(dPoints);
    const dDashedMat = new THREE.LineDashedMaterial({
        color: 0x6a7a8b, dashSize: 1.4, gapSize: 0.9,
        transparent: true, opacity: 0.45,
    });
    const dDashedLine = new THREE.Line(dDashedGeo, dDashedMat);
    dDashedLine.computeLineDistances();
    scene.add(dDashedLine);

    // ── Animated particles (InstancedMesh of small spheres) ───
    const particleGeo = new THREE.SphereGeometry(0.45, 12, 10);
    const particleMat = new THREE.MeshBasicMaterial({
        color: 0x67e8f9, transparent: true, opacity: 0.95,
    });
    const PARTICLES_PER_LINE = 14;
    const SPEED = 0.12;     // curve fraction per second

    [
        { from: yardSrc, to: aDst, label: 'flow-a' },
        { from: yardSrc, to: bDst, label: 'flow-b' },
    ].forEach((cfg, idx) => {
        const curve = buildPath(cfg.from, cfg.to);
        const inst = new THREE.InstancedMesh(particleGeo, particleMat, PARTICLES_PER_LINE);
        inst.frustumCulled = false;
        scene.add(inst);
        const t = new Array(PARTICLES_PER_LINE);
        for (let i = 0; i < PARTICLES_PER_LINE; i++) {
            t[i] = i / PARTICLES_PER_LINE;   // staggered initial positions
        }
        _flowGroups.push({ instMesh: inst, curve, count: PARTICLES_PER_LINE, speed: SPEED, t });
    });
}

function _updatePowerFlow(dt) {
    const dummy = new THREE.Object3D();
    for (const g of _flowGroups) {
        for (let i = 0; i < g.count; i++) {
            g.t[i] = (g.t[i] + g.speed * dt) % 1;
            const p = g.curve.getPoint(g.t[i]);
            dummy.position.copy(p);
            // Subtle scale pulse near apex
            const sc = 0.85 + Math.sin(g.t[i] * Math.PI) * 0.4;
            dummy.scale.setScalar(sc);
            dummy.updateMatrix();
            g.instMesh.setMatrixAt(i, dummy.matrix);
        }
        g.instMesh.instanceMatrix.needsUpdate = true;
    }
}

// ─── HTML overlay cards — bind + un-hide ─────────────────────────
function _bindOverlayCards() {
    _buildings.forEach(b => {
        b.cardEl = document.getElementById('mc-card-' + b.id.replace('building_', ''));
        if (!b.cardEl) return;
        b.cardEl.removeAttribute('hidden');
        // T2.5 A11y-1 (WCAG 2.1.1) — keyboard-equivalent drill-down. The
        // raycaster click path in _onClick is mouse-only; the overlay
        // card (role="button" tabindex="0" in index.html) is the keyboard
        // route. Enter/Space mirrors _onClick's navigate-then-zoom order.
        if (!b.cardEl.dataset.a11yKeyBound) {
            b.cardEl.dataset.a11yKeyBound = '1';
            b.cardEl.addEventListener('keydown', (e) => {
                if (e.key !== 'Enter' && e.key !== ' ' && e.key !== 'Spacebar') return;
                e.preventDefault();
                const route = DRILL_TARGETS[b.id];
                if (!route) return;
                console.log('[mission_control] keyboard drill → %s → %s', b.id, route);
                _drillTo(b.id, route);
                if (b.mesh) _animateDrillDown(b.mesh);
            });
        }
    });
}

// ════════════════════════════════════════════════════════════════
//  B1 HUD MODE — fixed / draggable / persisted overlay panels
//
//  Replaces the original _updateOverlayCards() world→screen
//  projection, which collapsed the 4 cards into an unreadable
//  central stack whenever the render loop was unstable. HUD MODE:
//    - 4 panels at a deliberate corner layout on load (no overlap)
//    - independent drag-and-drop per panel (pointer capture)
//    - position persisted in localStorage, survives reload
//    - [Reset Panel Layout] ghost button restores default corners
//    - SVG connector line panel↔building (cognitive anchor)
//    - hover a 3D building → its panel blurs up + connector lights
//  Entirely decoupled from the (unstable) render loop: panels are
//  repositioned only on drag / resize / reset.
// ════════════════════════════════════════════════════════════════

const HUD_LS_KEY = 'mc_panel_layout_v1';
const HUD_MARGIN = 14;            // px gap from wrap edge
const HUD_BOTTOM_RESERVED = 72;   // px kept clear bottom-right (FPS HUD + reset btn)
const HUD_SVG_NS = 'http://www.w3.org/2000/svg';

let _hudCardW = 200;              // measured from a live card at setup
let _hudCardH = 138;              // measured from a live card at setup
let _panelLayout = null;          // { a|b|d|yard: {x,y} } px relative to wrap
let _hudDrag = null;              // active drag descriptor or null
let _connectorSvg = null;
let _connectorLines = {};         // buildingId → <line>
let _resetBtn = null;
let _buildingScreenPos = {};      // buildingId → {x,y} (static, fixed camera)

// card DOM-id suffix for a building id ('building_a'→'a', 'yard'→'yard')
function _hudCardKey(buildingId) { return buildingId.replace('building_', ''); }

// ─── Default corner layout (computed from live wrap size) ──────────
function _hudDefaultLayout(W, H) {
    const xL = HUD_MARGIN;
    const xR = Math.max(HUD_MARGIN, W - _hudCardW - HUD_MARGIN);
    const yT = HUD_MARGIN;
    const yB = Math.max(HUD_MARGIN, H - _hudCardH - HUD_MARGIN - HUD_BOTTOM_RESERVED);
    return {
        a:    { x: xL, y: yT },   // Building A — top-left
        b:    { x: xR, y: yT },   // Building B — top-right
        yard: { x: xL, y: yB },   // Yard       — bottom-left
        d:    { x: xR, y: yB },   // Building D — bottom-right
    };
}

// ─── Clamp a point so the card stays fully inside the wrap ─────────
function _hudClamp(p, W, H) {
    return {
        x: Math.min(Math.max(0, p.x), Math.max(0, W - _hudCardW)),
        y: Math.min(Math.max(0, p.y), Math.max(0, H - _hudCardH)),
    };
}

// ─── localStorage persistence ──────────────────────────────────────
function _hudLoadLayout() {
    try {
        const raw = localStorage.getItem(HUD_LS_KEY);
        if (!raw) return null;
        const obj = JSON.parse(raw);
        for (const k of ['a', 'b', 'd', 'yard']) {
            if (!obj || !obj[k] ||
                typeof obj[k].x !== 'number' || typeof obj[k].y !== 'number') {
                return null;   // missing/corrupt → fall back to defaults
            }
        }
        return obj;
    } catch (e) {
        console.warn('[mission_control] layout load failed, using defaults:', e);
        return null;
    }
}

function _hudSaveLayout() {
    try {
        localStorage.setItem(HUD_LS_KEY, JSON.stringify(_panelLayout));
    } catch (e) {
        console.warn('[mission_control] layout save failed (storage blocked/full):', e);
    }
}

// ─── Apply current layout to the DOM + redraw connectors ───────────
function _hudApplyLayout() {
    for (const b of _buildings) {
        if (!b.cardEl) continue;
        const pos = _panelLayout[_hudCardKey(b.id)];
        if (!pos) continue;
        b.cardEl.style.transform = 'none';   // kill any legacy projection transform
        b.cardEl.style.left = pos.x + 'px';
        b.cardEl.style.top  = pos.y + 'px';
    }
    _hudUpdateConnectors();
}

// ─── Drag and drop (pointer-capture based) ─────────────────────────
// P3-B: a press that does not travel is a tap and drills into the
// building (mouse, pen or touch). Before this the cards drilled only
// from the keyboard; a mouse press always started a drag.
const TAP_SLOP_PX = 6;
let _tapStart = null;

// Phone layout (app.css): the cards sit in a static grid, no drag.
function _hudIsStatic() {
    return !!_overlayLayer && typeof getComputedStyle === 'function'
        && getComputedStyle(_overlayLayer).position === 'static';
}

function _hudTapDrill(e) {
    const t = _tapStart;
    _tapStart = null;
    if (!t || !e || e.type !== 'pointerup') return false;
    if (Math.hypot((e.clientX ?? 0) - t.x, (e.clientY ?? 0) - t.y) > TAP_SLOP_PX) return false;
    const route = DRILL_TARGETS[t.id];
    if (!route) return false;
    _drillTo(t.id, route);
    const b = _buildings.find((x) => x.id === t.id);
    if (b && b.mesh) _animateDrillDown(b.mesh);
    return true;
}

function _hudOnPointerDown(e, buildingId, cardEl) {
    if (e.button !== undefined && e.button !== 0) return;   // primary button only
    _tapStart = { id: buildingId, x: e.clientX ?? 0, y: e.clientY ?? 0 };
    if (_hudIsStatic()) return;   // phone grid: tap only, let the page scroll
    const wrap = document.getElementById('mc-canvas-wrap');
    if (!wrap || !_panelLayout) return;
    const wrapRect = wrap.getBoundingClientRect();
    const pos = _panelLayout[_hudCardKey(buildingId)] || { x: 0, y: 0 };
    _hudDrag = {
        id: buildingId,
        cardEl,
        grabDX: (e.clientX - wrapRect.left) - pos.x,
        grabDY: (e.clientY - wrapRect.top)  - pos.y,
    };
    cardEl.classList.add('is-dragging');
    try { cardEl.setPointerCapture(e.pointerId); } catch { /* capture unsupported */ }
    e.preventDefault();
}

function _hudOnPointerDrag(e) {
    if (!_hudDrag) return;
    const wrap = document.getElementById('mc-canvas-wrap');
    if (!wrap) return;
    const wrapRect = wrap.getBoundingClientRect();
    const clamped = _hudClamp({
        x: (e.clientX - wrapRect.left) - _hudDrag.grabDX,
        y: (e.clientY - wrapRect.top)  - _hudDrag.grabDY,
    }, wrapRect.width, wrapRect.height);
    _panelLayout[_hudCardKey(_hudDrag.id)] = clamped;
    _hudDrag.cardEl.style.left = clamped.x + 'px';
    _hudDrag.cardEl.style.top  = clamped.y + 'px';
    _hudUpdateConnectors();
}

function _hudOnPointerUp(e) {
    if (_hudTapDrill(e)) {
        if (_hudDrag) {
            _hudDrag.cardEl.classList.remove('is-dragging');
            try { _hudDrag.cardEl.releasePointerCapture(e.pointerId); } catch { /* noop */ }
            _hudDrag = null;
        }
        return;
    }
    if (!_hudDrag) return;
    _hudDrag.cardEl.classList.remove('is-dragging');
    try { _hudDrag.cardEl.releasePointerCapture(e.pointerId); } catch { /* noop */ }
    _hudDrag = null;
    _hudSaveLayout();
}

// ─── SVG connector lines (panel centre ↔ building anchor) ──────────
function _hudBuildConnectorSvg(wrap) {
    let svg = document.getElementById('mc-connector-svg');
    if (!svg) {
        svg = document.createElementNS(HUD_SVG_NS, 'svg');
        svg.setAttribute('id', 'mc-connector-svg');
        svg.setAttribute('class', 'mc-connector-svg');
        const canvas = document.getElementById('mc-canvas');
        if (canvas) wrap.insertBefore(svg, canvas.nextSibling);
        else wrap.appendChild(svg);
    }
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    _connectorLines = {};
    for (const b of _buildings) {
        const line = document.createElementNS(HUD_SVG_NS, 'line');
        line.setAttribute('class', 'mc-connector-line');
        line.setAttribute('data-building', b.id);
        svg.appendChild(line);
        _connectorLines[b.id] = line;
    }
    _connectorSvg = svg;
}

// Project each building anchor → wrap-relative px. Recomputes the
// camera inverse explicitly so it does NOT depend on the render loop.
function _hudComputeBuildingScreenPositions() {
    if (!_camera || !_renderer) return;
    _camera.updateMatrixWorld(true);
    _camera.matrixWorldInverse.copy(_camera.matrixWorld).invert();
    const rect = _renderer.domElement.getBoundingClientRect();
    const v = new THREE.Vector3();
    _buildingScreenPos = {};
    for (const b of _buildings) {
        v.copy(b.anchor).project(_camera);
        _buildingScreenPos[b.id] = {
            x: (v.x + 1) / 2 * rect.width,
            y: (-v.y + 1) / 2 * rect.height,
        };
    }
}

function _hudUpdateConnectors() {
    if (!_connectorSvg) return;
    for (const b of _buildings) {
        const line = _connectorLines[b.id];
        const pos  = _panelLayout ? _panelLayout[_hudCardKey(b.id)] : null;
        const bs   = _buildingScreenPos[b.id];
        if (!line || !pos || !bs || !b.cardEl) continue;
        const px = pos.x + b.cardEl.offsetWidth / 2;
        const py = pos.y + b.cardEl.offsetHeight / 2;
        line.setAttribute('x1', px.toFixed(1));
        line.setAttribute('y1', py.toFixed(1));
        line.setAttribute('x2', bs.x.toFixed(1));
        line.setAttribute('y2', bs.y.toFixed(1));
    }
}

// ─── Reset-to-default-layout ghost button ──────────────────────────
function _hudBuildResetButton(wrap) {
    if (document.getElementById('mc-reset-layout-btn')) {
        _resetBtn = document.getElementById('mc-reset-layout-btn');
        return;
    }
    const btn = document.createElement('button');
    btn.id = 'mc-reset-layout-btn';
    btn.className = 'mc-reset-layout-btn';
    btn.type = 'button';
    btn.title = 'Reset the 4 panels to their default corner layout';
    btn.innerHTML =
        '<svg xmlns="http://www.w3.org/2000/svg" width="13" height="13" ' +
        'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>' +
        '<path d="M3 3v5h5"/></svg><span>Reset Panel Layout</span>';
    btn.addEventListener('click', _hudResetLayout);
    wrap.appendChild(btn);
    _resetBtn = btn;
}

function _hudResetLayout() {
    const wrap = document.getElementById('mc-canvas-wrap');
    if (!wrap) return;
    const rect = wrap.getBoundingClientRect();
    _panelLayout = _hudDefaultLayout(rect.width, rect.height);
    try { localStorage.removeItem(HUD_LS_KEY); } catch { /* noop */ }
    _hudApplyLayout();
    _setStatus('panel layout reset to default corners', 'ok');
}

// ─── Hover-link: hovered 3D building → its panel + connector ───────
function _hudSetLinkedHover(buildingId) {
    for (const b of _buildings) {
        const on = (b.id === buildingId);
        if (b.cardEl) b.cardEl.classList.toggle('is-linked-hover', on);
        const line = _connectorLines[b.id];
        if (line) line.classList.toggle('is-active', on);
    }
}

// ─── HUD setup — called once from _boot after _bindOverlayCards ────
function _hudSetup() {
    const wrap = document.getElementById('mc-canvas-wrap');
    if (!wrap) return;
    const rect = wrap.getBoundingClientRect();

    // Measure a real card so corner math + connector centres are exact
    const sample = _buildings.find(b => b.cardEl);
    if (sample && sample.cardEl) {
        _hudCardW = sample.cardEl.offsetWidth  || _hudCardW;
        _hudCardH = sample.cardEl.offsetHeight || _hudCardH;
    }

    // Layout: persisted (clamped into current bounds) else defaults
    const saved = _hudLoadLayout();
    if (saved) {
        _panelLayout = {};
        for (const k of ['a', 'b', 'd', 'yard']) {
            _panelLayout[k] = _hudClamp(saved[k], rect.width, rect.height);
        }
    } else {
        _panelLayout = _hudDefaultLayout(rect.width, rect.height);
    }

    // Wire drag handlers on every card
    for (const b of _buildings) {
        if (!b.cardEl) continue;
        b.cardEl.classList.add('mc-hud-card');
        b.cardEl.addEventListener('pointerdown', (e) => _hudOnPointerDown(e, b.id, b.cardEl));
        b.cardEl.addEventListener('pointermove', _hudOnPointerDrag);
        b.cardEl.addEventListener('pointerup', _hudOnPointerUp);
        b.cardEl.addEventListener('pointercancel', _hudOnPointerUp);
    }

    _hudBuildConnectorSvg(wrap);
    _hudBuildResetButton(wrap);
    _hudComputeBuildingScreenPositions();
    _hudApplyLayout();
    console.log('[mission_control] HUD MODE ready — 4 panels, drag + persist + connectors');
}

// ─── HUD resize — re-clamp panels, recompute anchors, redraw ───────
function _hudOnResize() {
    const wrap = document.getElementById('mc-canvas-wrap');
    if (!wrap || !_panelLayout) return;
    const rect = wrap.getBoundingClientRect();
    for (const k of ['a', 'b', 'd', 'yard']) {
        if (_panelLayout[k]) {
            _panelLayout[k] = _hudClamp(_panelLayout[k], rect.width, rect.height);
        }
    }
    _hudComputeBuildingScreenPositions();
    _hudApplyLayout();
}

// DC-EPMS-055: honest rack wording. Counts on the building cards are the
// racks modelled in the site model, not the Phase 1 design count.
function rackNoteText(modelled, design) {
    const m = Number.isFinite(modelled) ? modelled : null;
    const d = Number.isFinite(design) && design > 0 ? design : null;
    if (m === null) return 'Rack counts: racks modelled in the site model.';
    if (d === null) return `Rack counts: ${m} racks modelled in the site model.`;
    return `Rack counts: ${m} of ${d} Phase 1 design racks modelled in the site model.`;
}

// ─── Live data fetch + apply to overlay cards ──────────────────
async function _fetchLiveData() {
    try {
        const [pueResp, assetsResp, wosResp] = await Promise.all([
            fetch(`${API_BASE}/api/physics/pue`).then(r => r.ok ? r.json() : null),
            fetch(`${API_BASE}/api/cmms/assets?asset_type=it_rack&limit=200`).then(r => r.ok ? r.json() : null),
            fetch(`${API_BASE}/api/cmms/work-orders?trigger_source=predictive_kalman&only_open=true&limit=200`).then(r => r.ok ? r.json() : null),
        ]);

        // PUE
        if (pueResp) {
            _liveData.phase_1.pue = pueResp.phase_1?.pue;
            _liveData.phase_2.pue = pueResp.phase_2?.pue;
        }
        // Racks per path + IT MW
        if (assetsResp?.assets) {
            const byPath = { A: 0, B: 0 };
            for (const a of assetsResp.assets) {
                if (a.path === 'A') byPath.A++;
                else if (a.path === 'B') byPath.B++;
            }
            _liveData.phase_1.racks = byPath.A + byPath.B;     // total Phase 1 (informational)
            _liveData.A_racks = byPath.A;
            _liveData.B_racks = byPath.B;
            _liveData.A_mw = (byPath.A * 142) / 1000;          // GB200 142 kW/rack
            _liveData.B_mw = (byPath.B * 142) / 1000;
            // DC-EPMS-055: say what the counts are. Design count from
            // config/pue_targets.yml via /api/physics/pue.
            const note = document.getElementById('mc-rack-note');
            if (note) note.textContent = rackNoteText(byPath.A + byPath.B, pueResp?.phase_1?.rack_count);
        }
        // Anomaly count per path: count predictive_kalman pending WOs
        // whose asset_id contains a path-letter pattern. Matches our
        // simulator burst convention.
        if (wosResp?.work_orders) {
            // Build asset_id → path map from assetsResp once
            const pathMap = new Map();
            if (assetsResp?.assets) {
                for (const a of assetsResp.assets) pathMap.set(a.asset_id, a.path);
            }
            const anomA = wosResp.work_orders.filter(
                w => w.status === 'pending_approval' &&
                     (pathMap.get(w.asset_id) === 'A' ||
                      /(^|[_-])a([_-]|$)|_a_/.test(w.asset_id))).length;
            const anomB = wosResp.work_orders.filter(
                w => w.status === 'pending_approval' &&
                     (pathMap.get(w.asset_id) === 'B' ||
                      /(^|[_-])b([_-]|$)|_b_/.test(w.asset_id))).length;
            _liveData.A_anom = anomA;
            _liveData.B_anom = anomB;
        }

        _applyLiveDataToCards();
    } catch (e) {
        console.warn('[mission_control] live data fetch failed:', e);
    }
}

function _applyLiveDataToCards() {
    const set = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
    const fmtPue = (v) => (typeof v === 'number') ? v.toFixed(2) : '—';
    const fmtMw  = (v) => (typeof v === 'number') ? v.toFixed(1) + ' MW' : '—';
    set('mc-card-a-pue',   fmtPue(_liveData.phase_1.pue));
    set('mc-card-b-pue',   fmtPue(_liveData.phase_1.pue ? _liveData.phase_1.pue : null));   // both phases share P1 PUE for now
    set('mc-card-a-mw',    fmtMw(_liveData.A_mw));
    set('mc-card-b-mw',    fmtMw(_liveData.B_mw));
    set('mc-card-a-racks', _liveData.A_racks ?? '—');
    set('mc-card-b-racks', _liveData.B_racks ?? '—');
    set('mc-card-a-anom',  _liveData.A_anom ?? 0);
    set('mc-card-b-anom',  _liveData.B_anom ?? 0);

    // State coloring per anomaly count
    const cardA = document.getElementById('mc-card-a');
    const cardB = document.getElementById('mc-card-b');
    if (cardA) cardA.setAttribute('data-state', (_liveData.A_anom > 0) ? 'warn' : 'healthy');
    if (cardB) cardB.setAttribute('data-state', (_liveData.B_anom > 0) ? 'warn' : 'healthy');
    const stateA = document.getElementById('mc-card-a-state');
    const stateB = document.getElementById('mc-card-b-state');
    if (stateA) stateA.textContent = (_liveData.A_anom > 0) ? 'CAUTION' : 'HEALTHY';
    if (stateB) stateB.textContent = (_liveData.B_anom > 0) ? 'CAUTION' : 'HEALTHY';
}

// ─── Render loop ─────────────────────────────────────────────────
// P3-B: the campus now sits on the home view, so it boots on every
// session. Do not spend GPU time while the home is not on screen (other
// route active, or the tab in the background).
function _campusVisible() {
    if (typeof document !== 'undefined' && document.hidden) return false;
    const wrap = document.getElementById('mc-canvas-wrap');
    return !!wrap && wrap.clientWidth > 0 && !wrap.closest('.view[hidden]');
}

function _tick(ts) {
    _rafId = requestAnimationFrame(_tick);
    if (!_renderer || !_scene || !_camera) return;
    if (!_campusVisible()) { _lastFrameTs = 0; _qWin.t0 = 0; return; }

    const dt = _lastFrameTs ? (ts - _lastFrameTs) / 1000 : 0.016;
    _lastFrameTs = ts;

    // Particle flow advance
    _updatePowerFlow(Math.min(dt, 0.1));   // cap dt to avoid jumps after tab-switch

    // Render (P4-B2: through the composer when the campus has one). The
    // composer renders several passes; count the frame, not the last pass.
    if (_composer) {
        _renderer.info.autoReset = false;
        _renderer.info.reset();
        _composer.render();
    } else {
        _renderer.render(_scene, _camera);
    }
    _governTick(ts);

    // Overlay panels are HUD MODE — positioned on drag/resize/reset,
    // intentionally decoupled from this (possibly unstable) render loop.

    // FPS HUD (twice/sec)
    if (dt > 0) _fpsBuffer.push(1 / dt);
    if (_fpsBuffer.length > 60) _fpsBuffer.shift();
    if ((ts | 0) % 500 < 17 && _fpsBuffer.length > 10) {
        const avg = _fpsBuffer.reduce((a, b) => a + b, 0) / _fpsBuffer.length;
        if (_hudFps) _hudFps.textContent = avg.toFixed(0);
        const info = _renderer.info;
        if (_hudDraw) _hudDraw.textContent = String(info.render.calls);
        if (_hudTris) _hudTris.textContent = String(info.render.triangles);
    }
}

// P4-B2: one-second fps windows feed the quality governor.
function _governTick(ts) {
    if (!_campus && !_composer) return;
    if (!_qWin.t0) { _qWin = { frames: 0, t0: ts }; return; }
    _qWin.frames += 1;
    if (ts - _qWin.t0 < 1000) return;
    const fps = (_qWin.frames * 1000) / (ts - _qWin.t0);
    _qWin = { frames: 0, t0: ts };
    const q = governQuality(_quality, fps);
    if (q.level !== _quality.level) _applyQuality(q);
    else _quality = q;
}

// ─── Hover + tooltip ────────────────────────────────────────────
function _onPointerMove(e) {
    // No _transitioning gate — a cosmetic camera animation must never be
    // able to deadlock hover (drill-down deadlock fix, DC-EPMS-MC-001).
    if (!_renderer || !_camera || !_raycaster) return;
    const rect = _renderer.domElement.getBoundingClientRect();
    _pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    _pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
    _raycaster.setFromCamera(_pointer, _camera);
    const meshes = _buildings.map(b => b.mesh);
    const hits = _raycaster.intersectObjects(meshes, false);
    const next = hits.length ? hits[0].object : null;
    if (next === _hovered) {
        if (_hovered && _tooltipEl) {
            _tooltipEl.style.left = (e.clientX - rect.left + 14) + 'px';
            _tooltipEl.style.top  = (e.clientY - rect.top + 14) + 'px';
        }
        return;
    }
    if (_hovered) {
        _hovered.material.emissiveIntensity = _hovered.userData?.baseEmissive ?? (_hovered === _buildings[0].mesh ? 0 : 0.6);
        _renderer.domElement.style.cursor = 'default';
    }
    _hovered = next;
    if (_hovered) {
        _hovered.material.emissiveIntensity = 1.1;
        _renderer.domElement.style.cursor = 'pointer';
        if (_tooltipEl) {
            const ud = _hovered.userData;
            _tooltipEl.innerHTML = `<strong>${_esc(ud.id)}</strong><br><span class="mc-tip-sub">${_esc(ud.displayName)}</span>`;
            _tooltipEl.removeAttribute('hidden');
            _tooltipEl.style.left = (e.clientX - rect.left + 14) + 'px';
            _tooltipEl.style.top  = (e.clientY - rect.top + 14) + 'px';
        }
    } else if (_tooltipEl) {
        _tooltipEl.setAttribute('hidden', '');
    }
    // HUD MODE: light the linked panel + connector for the hovered building
    _hudSetLinkedHover(_hovered ? _hovered.userData?.id : null);
}

function _onPointerLeave() {
    if (_tooltipEl) _tooltipEl.setAttribute('hidden', '');
}

// ─── Click → drill-down ─────────────────────────────────────────
// Batch 6: building_d now drills into the Power SLD, where its
// Phase 2 800 VDC unipolar TN-S branch lives (was tech-assist).
const DRILL_TARGETS = {
    yard:        'site_topology',
    building_a:  'rack-heatmap',
    building_b:  'rack-heatmap',
    building_d:  'power',
};

// P3-B: the campus lives on the home (Facility Overview); the old
// Mission Control route is an alias kept for bookmarks.
const HOME_ROUTE = 'overview';
const HOME_LABEL = 'Facility Overview';
const LEGACY_ROUTE = 'mission-control';

const ROUTE_LABELS = {
    'site_topology': 'Site Topology',
    'rack-heatmap': 'Rack Heatmap',
    'power': 'Power & UPS SLD',
};

function _navigateTo(route) {
    const navItem = document.querySelector(`.nav-item[data-route="${route}"]`);
    if (!navItem) {
        console.warn('[mission_control] no nav-item for route=%s', route);
        return;
    }
    navItem.click();
}

// ─── Breadcrumb (Batch 6) ────────────────────────────────────────
// Drill-down trail that SURVIVES the navigation: it lives on
// document.body, not inside the home view. The first
// segment is a button back to the Facility Overview; any MANUAL nav-item
// click breaks the trail and dismisses it (wired in init via a
// delegated listener — note _drillTo shows the crumb AFTER its own
// _navigateTo click, so programmatic drills never self-dismiss).
function _hideBreadcrumb() {
    const el = document.getElementById('mc-breadcrumb');
    if (el) el.setAttribute('hidden', '');
}

function _showBreadcrumb(buildingId, route) {
    let el = document.getElementById('mc-breadcrumb');
    if (!el) {
        el = document.createElement('div');
        el.id = 'mc-breadcrumb';
        el.className = 'mc-breadcrumb';
        document.body.appendChild(el);
        el.addEventListener('click', (e) => {
            if (e.target.closest('[data-mc-home]')) {
                _hideBreadcrumb();
                _navigateTo(HOME_ROUTE);
            }
        });
    }
    const b = _buildings.find((x) => x.id === buildingId);
    const building = escapeHTML((b && b.displayName) ? b.displayName.split('·')[0].trim() : buildingId);
    const target = escapeHTML(ROUTE_LABELS[route] || route);
    el.innerHTML =
        `<button type="button" class="mc-crumb mc-crumb-home" data-mc-home="1">${HOME_LABEL}</button>`
        + `<span class="mc-crumb-sep">▸</span><span class="mc-crumb">${building}</span>`
        + `<span class="mc-crumb-sep">▸</span><span class="mc-crumb mc-crumb-here">${target}</span>`;
    el.removeAttribute('hidden');
}

// One drill path for mouse + keyboard: navigate, then leave the
// trail. Building D additionally pre-selects its MV Rectifier so the
// Power view opens with the Phase 2 spec sheet in the asset panel.
function _drillTo(buildingId, route) {
    if (!route) return;
    _setStatus(`drilling: ${buildingId} → ${route}`, 'ok');
    if (buildingId === 'building_d') setState('selectedAsset', 'mv_rect_d');
    _navigateTo(route);
    _showBreadcrumb(buildingId, route);
}

// Cosmetic camera zoom ONLY. Navigation is decoupled — it already fired
// synchronously in _onClick before this is ever called. A skipped or
// interrupted animation therefore costs nothing functional.
function _animateDrillDown(targetMesh) {
    // Reentrancy guard so two zooms do not fight. NOT a correctness gate.
    if (_transitioning || !_camera) return;
    _transitioning = true;

    const DURATION = 600;

    // Fail-safe watchdog: _transitioning must NEVER stay stuck true. Even
    // if the rAF chain is interrupted (view torn down, tab backgrounded),
    // this force-clears it so click + hover can never deadlock again
    // (drill-down deadlock fix, DC-EPMS-MC-001).
    clearTimeout(_transitionWatchdog);
    _transitionWatchdog = setTimeout(() => { _transitioning = false; }, DURATION + 400);

    const startPos = _camera.position.clone();
    const startLook = new THREE.Vector3(0, 0, 0);
    const endLook = targetMesh.position.clone();
    const endPos = startPos.clone().lerp(endLook, 0.35);

    // CSS fade overlay
    if (_fadeEl) {
        _fadeEl.removeAttribute('hidden');
        requestAnimationFrame(() => { _fadeEl.style.opacity = '1'; });
    }

    const startTs = performance.now();
    const ease = (t) => t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;

    // Single exit path — clears the flag + watchdog, resets the camera.
    const _endTransition = () => {
        _transitioning = false;
        clearTimeout(_transitionWatchdog);
        if (_camera) {
            _camera.position.copy(_camera.userData._origPos);
            _camera.lookAt(_camera.userData._origLook);
        }
        if (_fadeEl) {
            _fadeEl.style.opacity = '0';
            setTimeout(() => _fadeEl.setAttribute('hidden', ''), 250);
        }
    };

    const step = (now) => {
        // Guard: the scene may have been torn down mid-animation.
        if (!_camera || !_renderer) { _endTransition(); return; }
        const elapsed = now - startTs;
        const k = Math.min(1, elapsed / DURATION);
        const e = ease(k);
        _camera.position.lerpVectors(startPos, endPos, e);
        _camera.lookAt(startLook.clone().lerp(endLook, e));
        if (k < 1) {
            requestAnimationFrame(step);
        } else {
            _endTransition();
        }
    };
    requestAnimationFrame(step);
}

function _onClick(e) {
    // No _transitioning gate — clicks must work even mid-animation
    // (drill-down deadlock fix, DC-EPMS-MC-001).
    if (!_renderer || !_camera || !_raycaster) return;
    const rect = _renderer.domElement.getBoundingClientRect();
    _pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    _pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
    _raycaster.setFromCamera(_pointer, _camera);
    const meshes = _buildings.map(b => b.mesh);
    const hits = _raycaster.intersectObjects(meshes, false);
    if (!hits.length) return;
    const hit = hits[0].object;
    const id = hit.userData?.id;
    const route = DRILL_TARGETS[id];
    console.log('[mission_control] click → %s → %s', id, route || '(no drill target)');
    if (!route) return;
    // Navigate FIRST — immediate, synchronous, unconditional. The drill-down
    // must succeed even if the zoom animation never runs or is interrupted.
    _drillTo(id, route);
    // Camera zoom is now pure fire-and-forget eye-candy, fully decoupled.
    _animateDrillDown(hit);
}

// ─── Resize ──────────────────────────────────────────────────────
function _resize() {
    if (!_renderer || !_camera) return;
    const wrap = document.getElementById('mc-canvas-wrap');
    if (!wrap) return;
    const w = wrap.clientWidth;
    // P3-B: size from the canvas box. On phones the wrap also holds the
    // building cards below the scene, so its height is not the scene's.
    const canvasEl = document.getElementById('mc-canvas');
    const h = (canvasEl && canvasEl.clientHeight) || wrap.clientHeight || 540;
    // The view is hidden (display:none -> clientWidth 0). Resizing now
    // would build a degenerate OrthographicCamera (left===right) and
    // poison the HUD projection with NaN. Skip until the view is shown.
    if (w === 0) return;
    _renderer.setSize(w, h, false);
    const aspect = w / h;
    // P4-B1: the campus is framed for the current aspect (fit both axes).
    if (_campus) _viewSize = fitViewSize(_campus.fit, aspect);
    const viewSize = _viewSize;
    _camera.left   = (-viewSize * aspect) / 2;
    _camera.right  = ( viewSize * aspect) / 2;
    _camera.top    =  viewSize / 2;
    _camera.bottom = -viewSize / 2;
    _camera.updateProjectionMatrix();
    if (_composer) _composer.setSize(w, h);
    _hudOnResize();   // B1 HUD MODE — re-clamp panels + redraw connectors
}

// ─── Boot ────────────────────────────────────────────────────────
async function _boot() {
    _hudFps   = document.getElementById('mc-fps-val');
    _hudDraw  = document.getElementById('mc-draw-val');
    _hudTris  = document.getElementById('mc-tris-val');
    _statusEl = document.getElementById('mc-status');
    _tooltipEl = document.getElementById('mc-tooltip');
    _fadeEl   = document.getElementById('mc-transition-fade');
    _overlayLayer = document.getElementById('mc-overlay-layer');

    const wrap = document.getElementById('mc-canvas-wrap');
    const canvas = document.getElementById('mc-canvas');
    if (!wrap || !canvas) return;

    try {
        _renderer = new THREE.WebGLRenderer({
            canvas, antialias: true, alpha: false,
            powerPreference: 'high-performance',
        });
        _renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
        _renderer.setClearColor(0x0B0D10, 1);
        const w = wrap.clientWidth;
        const h = canvas.clientHeight || wrap.clientHeight || 540;
        _renderer.setSize(w, h, false);

        // P4-B1: campus from the site plan; legacy scene if unavailable.
        _campus = await _fetchCampus();
        if (_campus) {
            _renderer.shadowMap.enabled = true;
            _renderer.shadowMap.type = THREE.PCFSoftShadowMap;
            _renderer.toneMapping = THREE.ACESFilmicToneMapping;
            _renderer.toneMappingExposure = 1.05;
        }
        const built = _buildScene(w, h);
        _scene = built.scene;
        _camera = built.camera;
        if (_campus) {
            _setupCampusFlow(_scene, _campus);
            // Static geometry: render the shadow map once, not every frame.
            _renderer.shadowMap.autoUpdate = false;
            _renderer.shadowMap.needsUpdate = true;
            await _setupCampusFx(wrap, w, h);
        } else {
            _setupPowerFlow(_scene);
        }

        _raycaster = new THREE.Raycaster();
        _pointer = new THREE.Vector2();

        canvas.addEventListener('pointermove', _onPointerMove);
        canvas.addEventListener('pointerleave', _onPointerLeave);
        canvas.addEventListener('click', _onClick);
        window.addEventListener('resize', _resize);

        _bindOverlayCards();
        _hudSetup();   // B1 HUD MODE — fixed/draggable panels + connectors
        try { subscribe('latestTelemetry', () => { /* future: real-time card refresh */ }); } catch {}

        // Initial live-data fetch, then event-driven from Hermes.
        await _fetchLiveData();

        // T3.1 cutover: no HTTP poll. The overlay cards / badges refresh
        // on the Hermes cmms_alerts + agent_consensus DOM events that
        // core/hermes_events.js dispatches — instant, zero interval.
        _hermesAlertHandler = () => { _fetchLiveData(); };
        document.addEventListener('hermes:cmms-alert', _hermesAlertHandler);
        document.addEventListener('hermes:agent-consensus', _hermesAlertHandler);

        _setStatus(_campus
            ? `ready · three.js r${THREE.REVISION} · site plan: ${_campus.counts.generators} gensets, ${_campus.counts.bess} BESS · heights illustrative`
            : `ready · three.js r${THREE.REVISION} · legacy scene (site plan unavailable)`, 'ok');

        _lastFrameTs = 0;
        _fpsBuffer = [];
        _rafId = requestAnimationFrame(_tick);
    } catch (e) {
        console.error('[mission_control] boot failed:', e);
        _setStatus(`boot failed: ${e.message}`, 'err');
    }
}

function _stop() {
    if (_rafId) { cancelAnimationFrame(_rafId); _rafId = null; }
    if (_hermesAlertHandler) {
        document.removeEventListener('hermes:cmms-alert', _hermesAlertHandler);
        document.removeEventListener('hermes:agent-consensus', _hermesAlertHandler);
        _hermesAlertHandler = null;
    }
    // Fail-safe: never leave a transition flag stuck across a stop.
    clearTimeout(_transitionWatchdog);
    _transitioning = false;
}

// ─── Routing (LOTO pattern) ─────────────────────────────────────
// P3-B: views/overview.js owns the home route and announces each
// activation with epms:home-activated; the campus boots on the first
// one and refreshes on the next ones. #mission-control stays valid
// through a router alias.
let _booted = false;
function _onHomeActivated() {
    if (!_booted) {
        _booted = true;
        _boot();
    } else {
        _resize();
        _fetchLiveData();
    }
}

function _wireRouting() {
    registerAlias(LEGACY_ROUTE, HOME_ROUTE);
    document.addEventListener('epms:home-activated', _onHomeActivated);
}

export function initMissionControlView() {
    if (_initialized) return;
    if (!document.getElementById('mc-canvas-wrap')) {
        console.warn('[mission_control] campus block not in DOM');
        return;
    }
    _wireRouting();
    // Batch 6: a MANUAL sidebar navigation breaks the drill-down trail
    // and dismisses the breadcrumb. _drillTo shows the crumb AFTER its
    // own programmatic nav-item click, so drills never self-dismiss.
    document.addEventListener('click', (e) => {
        if (e.target.closest('.nav-item')) _hideBreadcrumb();
    });
    _initialized = true;
    console.log('[mission_control] campus ready (home view, P3-B)');
}

export function stopMissionControl() { _stop(); }

// ════════════════════════════════════════════════════════════════
//  Test-only surface — ROADMAP V11 T2.4.
//
//  Exposed for the Vitest harness only; production (main.js) imports
//  just initMissionControlView, so this is an unused export there —
//  prod-inert (a few bytes in the un-bundled build). injectScene is
//  dependency injection: a test stands up a fake scene WITHOUT the
//  real _boot()/WebGLRenderer. Keep this surface minimal + explicit.
// ════════════════════════════════════════════════════════════════
export const __mc_test__ = {
    rackNoteText,
    // Drill-down state-machine handlers (post DC-EPMS-MC-001 fix)
    onClick:          _onClick,
    onPointerMove:    _onPointerMove,
    animateDrillDown: _animateDrillDown,
    navigateTo:       _navigateTo,
    drillTo:          _drillTo,
    showBreadcrumb:   _showBreadcrumb,
    hideBreadcrumb:   _hideBreadcrumb,
    stop:             _stop,
    DRILL_TARGETS,
    ROUTE_LABELS,
    HOME_ROUTE,
    HOME_LABEL,
    LEGACY_ROUTE,
    campusVisible:    _campusVisible,
    governTick:       _governTick,
    getQuality:       () => ({ ..._quality }),
    setComposerForTest: (c) => { _composer = c; },
    FX_ADDONS,
    getMode:          () => _mode,
    hudPointerDown:   _hudOnPointerDown,
    hudPointerUp:     _hudOnPointerUp,
    TAP_SLOP_PX,
    onHomeActivated:  _onHomeActivated,
    booted:           () => _booted,

    // _transitioning flag — read / force
    getTransitioning: () => _transitioning,
    setTransitioning: (v) => { _transitioning = !!v; },

    // Dependency injection — fake scene, no _boot() required
    injectScene({ buildings, renderer, camera, raycaster, pointer, statusEl, fadeEl } = {}) {
        if (buildings !== undefined) _buildings = buildings;
        if (renderer  !== undefined) _renderer = renderer;
        if (camera    !== undefined) _camera = camera;
        if (raycaster !== undefined) _raycaster = raycaster;
        if (pointer   !== undefined) _pointer = pointer;
        if (statusEl  !== undefined) _statusEl = statusEl;
        if (fadeEl    !== undefined) _fadeEl = fadeEl;
    },

    // Restore module state between tests
    reset() {
        _booted = false;
        _composer = null;
        _bloom = null;
        _quality = { level: 2, low: 0, manual: false };
        _qWin = { frames: 0, t0: 0 };
        clearTimeout(_transitionWatchdog);
        _transitionWatchdog = null;
        _transitioning = false;
        _buildings = [];
        _renderer = null;
        _camera = null;
        _raycaster = null;
        _pointer = null;
        _hovered = null;
        _statusEl = null;
        _fadeEl = null;
    },
};
