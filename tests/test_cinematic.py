"""Polish P4-C (D6 = Blender): campus cinematic pipeline.

The Blender script runs inside Blender, so it is checked here by
parsing (ast), not by importing bpy. The published video, when present,
must fit the repo's 1024 KB file limit and carry the DESIGN CONCEPT label.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CINE = ROOT / "scripts" / "cinematic"
SCENE = CINE / "build_campus_scene.py"
ENCODE = CINE / "encode_web.py"
PS1 = CINE / "render_cinematic.ps1"
VIDEO = ROOT / "frontend" / "assets" / "video"
JS_MODEL = ROOT / "frontend" / "assets" / "js" / "core" / "campus_model.js"

sys.path.insert(0, str(CINE))
import encode_web  # noqa: E402


def _literal(path: Path, name: str):
    tree = ast.parse(path.read_text("utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            getattr(t, "id", None) == name for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise KeyError(name)


def _function(path: Path, name: str):
    tree = ast.parse(path.read_text("utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    mod = ast.Module(body=[fn], type_ignores=[])
    ns: dict = {}
    exec(compile(mod, str(path), "exec"), {"ENV_ARGS": _literal(path, "ENV_ARGS")}, ns)
    return ns[name]


# ── the scene script ────────────────────────────────────────────────
def test_heights_match_the_home_campus():
    js = JS_MODEL.read_text("utf-8")
    block = js[
        js.index("export const HEIGHTS_M") : js.index("});", js.index("export const HEIGHTS_M"))
    ]
    js_h = {k: float(v) for k, v in re.findall(r"(\w+):\s*([\d.]+)", block)}
    py_h = {k: float(v) for k, v in _literal(SCENE, "HEIGHTS_M").items()}
    assert py_h == js_h


def test_loop_length_matches_the_orchestrator():
    loop = _literal(SCENE, "LOOP_SECONDS")
    presets = _literal(SCENE, "PRESETS")
    ps = PS1.read_text("utf-8")
    final = loop * presets["final"]["fps"]
    preview = loop * presets["preview"]["fps"]
    assert re.search(rf"\$expected = {final}\b", ps)
    assert re.search(rf"\$expected = {preview}\b", ps)
    assert presets["final"]["w"] / presets["final"]["h"] == pytest.approx(16 / 9)


def test_arguments_come_from_the_environment_when_no_separator():
    argv_from = _function(SCENE, "argv_from")
    env = {"DC_EPMS_CINE_JSON": "a.json", "DC_EPMS_CINE_OUT": "f", "DC_EPMS_CINE_ENGINE": "eevee"}
    assert argv_from(["blender", "-b"], env) == [
        "--json",
        "a.json",
        "--out",
        "f",
        "--engine",
        "eevee",
    ]
    assert argv_from(["x", "--", "--json", "b.json"], env) == ["--json", "b.json"]


def test_render_paths_are_absolute():
    """DC-EPMS-088: a relative --out sent the G14 frames to C:\\build."""
    src = SCENE.read_text("utf-8")
    assert "args.out = args.out.resolve()" in src
    assert "args.json = args.json.resolve()" in src


def test_scene_script_downloads_nothing():
    src = SCENE.read_text("utf-8")
    for bad in ("urllib", "import requests", "http://", "https://", "import socket"):
        assert bad not in src, bad


def test_orchestrator_follows_the_powershell_rules():
    ps = PS1.read_text("utf-8")
    assert all(ord(c) < 128 for c in ps), "non-ASCII character in the .ps1"
    assert "python -c" not in ps
    assert "$LASTEXITCODE" in ps
    for line in ps.splitlines():
        for q in re.findall(r'"([^"]*)"', line):
            assert "<" not in q, line
            assert ">" not in q, line
    # Blender exits 0 on script errors: the frame count is the check.
    assert "Get-ChildItem $frames -Filter 'frame_*.png'" in ps


# ── the published video ─────────────────────────────────────────────
def test_manifest_is_valid_and_honest():
    m = json.loads((VIDEO / "manifest.json").read_text("utf-8"))
    assert isinstance(m["available"], bool)
    assert m["label"].startswith("DESIGN CONCEPT")
    if not m["available"]:
        assert not (VIDEO / encode_web.MP4).exists()
        return
    mp4 = ROOT / "frontend" / m["file"].lstrip("/")
    poster = ROOT / "frontend" / m["poster"].lstrip("/")
    assert mp4.exists()
    assert poster.exists()
    assert mp4.stat().st_size == m["bytes"]
    assert mp4.stat().st_size <= encode_web.BUDGET_KB * 1024
    assert m["seconds"] == pytest.approx(_literal(SCENE, "LOOP_SECONDS"), abs=0.5)


def test_budget_stays_under_the_precommit_limit():
    cfg = (ROOT / ".pre-commit-config.yaml").read_text("utf-8")
    limit = int(re.search(r"--maxkb=(\d+)", cfg).group(1))
    assert limit > encode_web.BUDGET_KB


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH")
def test_encode_publishes_mp4_poster_and_manifest(tmp_path):
    frames = tmp_path / "frames"
    frames.mkdir()
    subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x180:rate=10:duration=1",
            str(frames / "frame_%04d.png"),
        ],
        check=True,
    )
    out = tmp_path / "video"
    r = subprocess.run(
        [
            sys.executable,
            str(ENCODE),
            "--frames",
            str(frames),
            "--fps",
            "10",
            "--out-dir",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    m = json.loads((out / "manifest.json").read_text("utf-8"))
    assert m["available"] is True
    # DC-EPMS-089: LF only, whatever the platform.
    assert b"\r" not in (out / "manifest.json").read_bytes()
    assert (out / encode_web.MP4).stat().st_size == m["bytes"] <= encode_web.BUDGET_KB * 1024
    assert (out / encode_web.POSTER).exists()
    assert m["seconds"] == pytest.approx(1.0, abs=0.2)


def test_encode_refuses_an_empty_frame_dir(tmp_path):
    with pytest.raises(SystemExit):
        encode_web.frame_list(tmp_path)
