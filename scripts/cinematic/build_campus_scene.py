"""Blender scene for the A3-Alpha campus cinematic loop (polish P4-C, D6 = Blender).

Runs inside Blender (tested with the bpy 5.0 module; written for
Blender 4.2 LTS and later). Builds the campus from the site-plan JSON
exported by ``export_site_plan_json.py`` (same geometry as the API and the
home campus, ADR-026), animates a seamless camera loop and renders PNG
frames. No asset is downloaded: every material and the sky are procedural.

    blender -b --factory-startup -P scripts/cinematic/build_campus_scene.py -- \\
        --json build/cinematic/site_plan.json --out build/cinematic/frames \\
        --preset final --engine eevee

Presets:  preview  640 x 360, 15 fps, every frame (composition check)
          final    1280 x 720, 30 fps (web delivery)
Engines:  eevee    GPU, minutes for the whole loop on an RTX 3060 (final)
          cycles   CPU or GPU, slower; used for preview frames headless

The footage is a DESIGN CONCEPT of a simulated facility. Footprints and
positions come from the site plan (assumptions, decision D5); heights
are presentation values and must match HEIGHTS_M in
frontend/assets/js/core/campus_model.js (fenced by a test).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import sys
from pathlib import Path

import bpy  # type: ignore[import-not-found]
from mathutils import Vector  # type: ignore[import-not-found]

# Presentation heights in metres; same values as core/campus_model.js.
HEIGHTS_M = {
    "building": 12,
    "building_d": 16,
    "building_c": 7,
    "generator": 4,
    "bess": 3,
    "pad": 0.4,
    "substation": 0.6,
}

LOOP_SECONDS = 36
PRESETS = {
    "preview": {"w": 640, "h": 360, "fps": 15, "samples": 12},
    "final": {"w": 1280, "h": 720, "fps": 30, "samples": 64},
}

# Linear RGB.
COL = {
    "ground": (0.006, 0.008, 0.01),
    "lot": (0.085, 0.095, 0.11),
    "pad": (0.07, 0.075, 0.08),
    "substation": (0.05, 0.055, 0.06),
    "cladding": (0.02, 0.028, 0.034),
    "building_c": (0.06, 0.065, 0.07),
    "design": (0.12, 0.14, 0.16),
    "cyan": (0.0, 0.48, 0.66),
    "violet": (0.39, 0.27, 0.95),
    "amber": (0.45, 0.25, 0.04),
    "teal": (0.04, 0.26, 0.15),
    "setback": (0.25, 0.3, 0.35),
    "warm": (1.0, 0.62, 0.32),
}


# ── args ────────────────────────────────────────────────────────────
def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="A3-Alpha campus cinematic")
    ap.add_argument("--json", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path, help="frames directory")
    ap.add_argument("--preset", choices=sorted(PRESETS), default="preview")
    ap.add_argument("--engine", choices=("eevee", "cycles"), default="eevee")
    ap.add_argument("--frames", default="", help="comma list of frames to render (default: all)")
    ap.add_argument("--save-blend", type=Path, default=None)
    ap.add_argument("--no-render", action="store_true", help="build and save only")
    return ap.parse_args(argv)


# ── helpers ─────────────────────────────────────────────────────────
def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _mat(name: str, base, rough=0.6, metal=0.0, emit=None, emit_strength=0.0, alpha=1.0):
    m = bpy.data.materials.new(name)
    with contextlib.suppress(AttributeError):
        m.use_nodes = True  # always on in Blender 5; required before
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*base, 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if emit is not None:
        bsdf.inputs["Emission Color"].default_value = (*emit, 1.0)
        bsdf.inputs["Emission Strength"].default_value = emit_strength
    if alpha < 1.0:
        bsdf.inputs["Alpha"].default_value = alpha
        for attr, val in (("surface_render_method", "BLENDED"), ("blend_method", "BLEND")):
            if hasattr(m, attr):
                try:
                    setattr(m, attr, val)
                    break
                except (TypeError, ValueError):
                    continue
    return m


def _box(name, x0, y0, w, d, h, mat, z0=0.0):
    """Axis-aligned box from a plan rectangle (metres)."""
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x0 + w / 2, y0 + d / 2, z0 + h / 2))
    ob = bpy.context.active_object
    ob.name = name
    ob.scale = (w, d, h)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    ob.data.materials.append(mat)
    return ob


def _edges(ob, mat, thickness):
    """Glowing edge frame: a duplicate with a wireframe modifier."""
    dup = ob.copy()
    dup.data = ob.data.copy()
    dup.name = ob.name + "_edges"
    bpy.context.collection.objects.link(dup)
    dup.data.materials.clear()
    dup.data.materials.append(mat)
    mod = dup.modifiers.new("frame", "WIREFRAME")
    mod.thickness = thickness
    mod.use_replace = True
    return dup


def _height(kind: str, oid: str) -> float:
    if kind == "building":
        if oid == "building_d":
            return HEIGHTS_M["building_d"]
        if oid == "building_c":
            return HEIGHTS_M["building_c"]
        return HEIGHTS_M["building"]
    if kind in ("generator", "bess"):
        return HEIGHTS_M[kind]
    return HEIGHTS_M["substation"] if "sub" in oid else HEIGHTS_M["pad"]


# ── scene ───────────────────────────────────────────────────────────
def build(plan: dict) -> dict:
    lot = plan["lot"]
    lw, ld = float(lot["w"]), float(lot["d"])
    M = {
        "ground": _mat("ground", COL["ground"], rough=0.95),
        "lot": _mat("lot", COL["lot"], rough=0.85),
        "pad": _mat("pad", COL["pad"], rough=0.8),
        "sub": _mat("substation", COL["substation"], rough=0.6, metal=0.3),
        "clad": _mat("cladding", COL["cladding"], rough=0.35, metal=0.7),
        "bc": _mat("building_c", COL["building_c"], rough=0.6, metal=0.2),
        "design": _mat("design_glass", COL["design"], rough=0.2, metal=0.1, alpha=0.12),
        "edge_cyan": _mat("edge_cyan", (0, 0, 0), emit=COL["cyan"], emit_strength=6.0),
        "edge_design": _mat("edge_design", (0, 0, 0), emit=(0.5, 0.58, 0.66), emit_strength=2.5),
        "edge_dim": _mat("edge_dim", (0, 0, 0), emit=COL["setback"], emit_strength=1.6),
        "gen": _mat("generator", COL["amber"], rough=0.45, metal=0.4),
        "bess": _mat("bess", COL["teal"], rough=0.5, metal=0.3),
        "rim_a": _mat("rim_a", (0, 0, 0), emit=COL["cyan"], emit_strength=4.0),
        "rim_b": _mat("rim_b", (0, 0, 0), emit=COL["violet"], emit_strength=4.0),
        "flow": _mat("flow", (0, 0, 0), emit=(0.0, 0.55, 0.75), emit_strength=5.0),
        "window": _mat("window", (0, 0, 0), emit=COL["warm"], emit_strength=1.4),
    }

    # Ground and lot.
    # Ground far past the camera paths, so its edge never shows.
    # Layers 0.5 m apart: Eevee's depth buffer cannot separate 5 cm at
    # a 400 m camera distance (the lot vanished into the ground).
    _box("ground", -4000, -4000, 8000 + lw, 8000 + ld, 0.5, M["ground"], z0=-1.5)
    _box("lot", 0, 0, lw, ld, 0.5, M["lot"], z0=-0.5)
    b = plan["buildable"]
    for i, (x, y, w, d) in enumerate(
        [
            (b["x"], b["y"], b["w"], 0.4),
            (b["x"], b["y"] + b["d"] - 0.4, b["w"], 0.4),
            (b["x"], b["y"], 0.4, b["d"]),
            (b["x"] + b["w"] - 0.4, b["y"], 0.4, b["d"]),
        ]
    ):
        _box(f"setback_{i}", x, y, w, d, 0.2, M["edge_dim"], z0=0.0)

    centres = {}
    for a in plan["areas"]:
        r = a["rect"]
        sub = "sub" in a["id"]
        ob = _box(
            a["id"],
            r["x"],
            r["y"],
            r["w"],
            r["d"],
            _height("area", a["id"]),
            M["sub"] if sub else M["pad"],
        )
        _edges(ob, M["edge_dim"], 0.12)
        centres[a["id"]] = Vector(
            (r["x"] + r["w"] / 2, r["y"] + r["d"] / 2, _height("area", a["id"]))
        )

    for bl in plan["buildings"]:
        r = bl["rect"]
        h = _height("building", bl["id"])
        if bl["id"] == "building_d":
            ob = _box(bl["id"], r["x"], r["y"], r["w"], r["d"], h, M["design"])
            _edges(ob, M["edge_design"], 0.25)
        elif bl["id"] == "building_c":
            ob = _box(bl["id"], r["x"], r["y"], r["w"], r["d"], h, M["bc"])
            _edges(ob, M["edge_dim"], 0.15)
            _box(
                bl["id"] + "_win",
                r["x"] + 2,
                r["y"] - 0.05,
                r["w"] - 4,
                0.1,
                1.2,
                M["window"],
                z0=h * 0.45,
            )
        else:
            ob = _box(bl["id"], r["x"], r["y"], r["w"], r["d"], h, M["clad"])
            _edges(ob, M["edge_cyan"], 0.3)
            # A lit band on the south facade, like a corridor at night.
            _box(
                bl["id"] + "_band",
                r["x"] + 3,
                r["y"] - 0.05,
                r["w"] - 6,
                0.1,
                0.8,
                M["window"],
                z0=h * 0.55,
            )
        centres[bl["id"]] = Vector((r["x"] + r["w"] / 2, r["y"] + r["d"] / 2, h))

    for u in plan["units"]:
        r = u["rect"]
        h = _height(u["kind"], u["id"])
        _box(
            u["id"],
            r["x"],
            r["y"],
            r["w"],
            r["d"],
            h,
            M["gen"] if u["kind"] == "generator" else M["bess"],
        )
        rim = M["rim_a"] if u.get("path") == "a" else M["rim_b"]
        _box(u["id"] + "_rim", r["x"] + 0.2, r["y"] + 0.4, r["w"] - 0.4, 0.25, 0.08, rim, z0=h)

    flows = []
    src = centres.get("utility_sub_p1")
    for dst_id in ("building_a", "building_b"):
        dst = centres.get(dst_id)
        if src is not None and dst is not None:
            flows.append(_flow_curve(f"flow_{dst_id}", src, dst, M["flow"]))
    return {"centres": centres, "flows": flows, "lot": (lw, ld), "materials": M}


def _flow_curve(name, a: Vector, b: Vector, mat):
    """Glowing feeder arc from the Phase 1 substation to a building roof."""
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = 0.15
    curve.bevel_resolution = 3
    sp = curve.splines.new("BEZIER")
    sp.bezier_points.add(2)
    mid = (a + b) / 2 + Vector((0, 0, 14))
    pts = [a + Vector((0, 0, 1)), mid, b + Vector((0, 0, 1))]
    for p, co in zip(sp.bezier_points, pts, strict=True):
        p.co = co
        p.handle_left_type = "AUTO"
        p.handle_right_type = "AUTO"
    ob = bpy.data.objects.new(name, curve)
    bpy.context.collection.objects.link(ob)
    ob.data.materials.append(mat)
    return ob


# ── world, lights, camera ───────────────────────────────────────────
def world_and_lights() -> None:
    w = bpy.data.worlds.new("dusk")
    bpy.context.scene.world = w
    with contextlib.suppress(AttributeError):
        w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    coord = nt.nodes.new("ShaderNodeTexCoord")
    # Blue hour: warm low horizon, deep blue zenith.
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.07, 0.045, 0.04, 1)
    ramp.color_ramp.elements[1].position = 0.3
    ramp.color_ramp.elements[1].color = (0.006, 0.012, 0.03, 1)
    # View direction: Z = 0 at the horizon, 1 at the zenith.
    nt.links.new(coord.outputs["Normal"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 0.7
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy = 2.6
    sun.color = (1.0, 0.72, 0.5)
    sun.angle = math.radians(2.5)
    sob = bpy.data.objects.new("sun", sun)
    bpy.context.collection.objects.link(sob)
    sob.rotation_euler = (math.radians(70), 0, math.radians(-35))  # low sun from the south-west

    fill = bpy.data.lights.new("sky_fill", "SUN")
    fill.energy = 0.25
    fill.color = (0.5, 0.65, 1.0)
    fob = bpy.data.objects.new("sky_fill", fill)
    bpy.context.collection.objects.link(fob)
    fob.rotation_euler = (math.radians(20), 0, math.radians(150))


def camera_loop(lot: tuple[float, float], centres: dict, fps: int) -> None:
    """Seamless loop: keyframes for the camera and its look-at target, first
    pose = last pose, cyclic extrapolation. Storyboard (seconds):
      0  wide establishing view from the south-west
      9  Phase 1 close: Buildings A and B, the feeders and the generator rows
     18  over the yard, heading east
     27  Building D, its generator rows north and south, BESS, 35 kV substation
     36  back to the establishing view
    """
    lw, ld = lot
    c = dict(centres)
    mid = Vector((lw / 2, ld / 2, 0))
    a_b = (c["building_a"] + c["building_b"]) / 2
    d = c["building_d"]
    poses = [
        (Vector((-170, -280, 270)), mid + Vector((0, 20, 0))),
        (a_b + Vector((-90, -150, 85)), a_b + Vector((0, 30, 0))),
        (Vector((lw * 0.48, -60, 85)), Vector((lw * 0.6, ld * 0.5, 0))),
        (d + Vector((90, -170, 95)), d + Vector((-25, 15, 0))),
        (Vector((-170, -280, 270)), mid + Vector((0, 20, 0))),
    ]
    cam_data = bpy.data.cameras.new("cam")
    cam_data.lens = 35
    cam_data.clip_start = 2.0
    cam_data.clip_end = 3000
    cam = bpy.data.objects.new("cam", cam_data)
    bpy.context.collection.objects.link(cam)
    tgt = bpy.data.objects.new("cam_target", None)
    bpy.context.collection.objects.link(tgt)
    con = cam.constraints.new("TRACK_TO")
    con.target = tgt
    con.track_axis = "TRACK_NEGATIVE_Z"
    con.up_axis = "UP_Y"
    bpy.context.scene.camera = cam
    step = LOOP_SECONDS * fps // (len(poses) - 1)
    for i, (pos, look) in enumerate(poses):
        f = 1 + i * step
        cam.location = pos
        tgt.location = look
        cam.keyframe_insert("location", frame=f)
        tgt.keyframe_insert("location", frame=f)
    for ob in (cam, tgt):
        _smooth_cyclic(ob)


def _smooth_cyclic(ob) -> None:
    ad = ob.animation_data
    if not ad or not ad.action:
        return
    curves = []
    action = ad.action
    if hasattr(action, "fcurves") and len(getattr(action, "fcurves", [])):
        curves = list(action.fcurves)
    else:  # Blender 5 layered actions
        for layer in getattr(action, "layers", []):
            for strip in layer.strips:
                for bag in strip.channelbags:
                    curves.extend(bag.fcurves)
    for fc in curves:
        for kp in fc.keyframe_points:
            kp.interpolation = "BEZIER"
            kp.handle_left_type = "AUTO_CLAMPED"
            kp.handle_right_type = "AUTO_CLAMPED"
        if not any(m.type == "CYCLES" for m in fc.modifiers):
            fc.modifiers.new("CYCLES")


# ── render settings ─────────────────────────────────────────────────
def render_settings(preset: str, engine: str, out_dir: Path) -> None:
    sc = bpy.context.scene
    p = PRESETS[preset]
    sc.render.resolution_x = p["w"]
    sc.render.resolution_y = p["h"]
    sc.render.resolution_percentage = 100
    sc.render.fps = p["fps"]
    sc.frame_start = 1
    sc.frame_end = LOOP_SECONDS * p["fps"]
    sc.render.image_settings.file_format = "PNG"
    sc.render.filepath = str(out_dir / "frame_")
    try:
        sc.view_settings.view_transform = "AgX"
    except TypeError:
        sc.view_settings.view_transform = "Filmic"
    sc.view_settings.look = "None"
    sc.view_settings.exposure = 0.3
    if engine == "cycles":
        sc.render.engine = "CYCLES"
        sc.cycles.samples = p["samples"]
        sc.cycles.use_denoising = True
        sc.cycles.max_bounces = 4
    else:
        for name in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
            try:
                sc.render.engine = name
                break
            except TypeError:
                continue
        ee = sc.eevee
        for attr, val in (
            ("taa_render_samples", 32),
            ("use_shadows", True),
            ("use_raytracing", True),
        ):
            if hasattr(ee, attr):
                setattr(ee, attr, val)


def compositor_glare() -> bool:
    """Bloom-like glare in the compositor. Returns False when this Blender
    exposes a compositor API the script does not know (frames still render)."""
    sc = bpy.context.scene
    try:
        if hasattr(sc, "compositing_node_group"):  # Blender 5
            ng = bpy.data.node_groups.new("glare", "CompositorNodeTree")
            sc.compositing_node_group = ng
            gin = ng.interface.new_socket("Image", in_out="INPUT", socket_type="NodeSocketColor")
            del gin
            ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
            rl = ng.nodes.new("CompositorNodeRLayers")
            gl = ng.nodes.new("CompositorNodeGlare")
            out = ng.nodes.new("NodeGroupOutput")
            _glare_setup(gl)
            ng.links.new(rl.outputs["Image"], gl.inputs["Image"])
            ng.links.new(gl.outputs["Image"], out.inputs[0])
            return True
        sc.use_nodes = True
        nt = sc.node_tree
        rl = nt.nodes.get("Render Layers") or nt.nodes.new("CompositorNodeRLayers")
        comp = nt.nodes.get("Composite") or nt.nodes.new("CompositorNodeComposite")
        gl = nt.nodes.new("CompositorNodeGlare")
        _glare_setup(gl)
        nt.links.new(rl.outputs["Image"], gl.inputs["Image"])
        nt.links.new(gl.outputs["Image"], comp.inputs["Image"])
        return True
    except (AttributeError, KeyError, RuntimeError, TypeError) as e:
        print(f"[cinematic] compositor glare skipped: {e}")
        return False


def _glare_setup(gl) -> None:
    for attr, val in (
        ("glare_type", "FOG_GLOW"),
        ("quality", "HIGH"),
        ("threshold", 0.8),
        ("size", 7),
    ):
        if hasattr(gl, attr):
            with contextlib.suppress(TypeError, ValueError):
                setattr(gl, attr, val)
    # Blender 5 moved the settings to node inputs.
    for name, val in (("Threshold", 0.8), ("Strength", 0.6), ("Size", 0.6)):
        if name in getattr(gl, "inputs", {}):
            with contextlib.suppress(TypeError, AttributeError):
                gl.inputs[name].default_value = val
    if "Type" in getattr(gl, "inputs", {}):
        with contextlib.suppress(TypeError, AttributeError):
            gl.inputs["Type"].default_value = "Fog Glow"


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    # DC-EPMS-088: Blender resolves a relative render path on its own terms
    # (on Windows "build\\..." landed in C:\\build). Hand it absolute paths.
    args.json = args.json.resolve()
    args.out = args.out.resolve()
    if args.save_blend:
        args.save_blend = args.save_blend.resolve()
    plan = json.loads(args.json.read_text(encoding="utf-8"))
    if not plan.get("passed"):
        print("[FAIL] the site plan does not pass its checks; export refused upstream")
        return 1
    _clear_scene()
    built = build(plan)
    world_and_lights()
    fps = PRESETS[args.preset]["fps"]
    camera_loop(built["lot"], built["centres"], fps)
    args.out.mkdir(parents=True, exist_ok=True)
    render_settings(args.preset, args.engine, args.out)
    glare = compositor_glare()
    sc = bpy.context.scene
    print(
        f"[cinematic] scene ready: {len(plan['units'])} units, frames {sc.frame_start}-{sc.frame_end} "
        f"@ {sc.render.fps} fps, {sc.render.resolution_x}x{sc.render.resolution_y}, "
        f"engine {sc.render.engine}, glare {'on' if glare else 'off'}"
    )
    if args.save_blend:
        args.save_blend.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(args.save_blend.resolve()))
    if args.no_render:
        return 0
    if args.frames:
        for f in [int(x) for x in args.frames.split(",") if x.strip()]:
            sc.frame_set(f)
            sc.render.filepath = str(args.out / f"frame_{f:04d}.png")
            bpy.ops.render.render(write_still=True)
    else:
        bpy.ops.render.render(animation=True)
    print(f"[OK] frames in {args.out}")
    return 0


ENV_ARGS = (
    ("DC_EPMS_CINE_JSON", "--json"),
    ("DC_EPMS_CINE_OUT", "--out"),
    ("DC_EPMS_CINE_PRESET", "--preset"),
    ("DC_EPMS_CINE_ENGINE", "--engine"),
    ("DC_EPMS_CINE_FRAMES", "--frames"),
)


def argv_from(sys_argv: list[str], env: dict[str, str]) -> list[str]:
    """Arguments after "--" if present; otherwise from DC_EPMS_CINE_*
    environment variables. Windows PowerShell 5.1 may drop a bare "--"
    when it calls a native program, so render_cinematic.ps1 uses the
    environment."""
    if "--" in sys_argv:
        return sys_argv[sys_argv.index("--") + 1 :]
    out: list[str] = []
    for var, flag in ENV_ARGS:
        if env.get(var):
            out += [flag, env[var]]
    return out


if __name__ == "__main__":
    import os

    raise SystemExit(main(argv_from(sys.argv, dict(os.environ))))
