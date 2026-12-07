# render_cinematic.ps1
# Polish P4-C (D6 = Blender): renders the A3-Alpha campus loop on this
# machine's GPU and publishes it for the landing page.
#
#   1. exports the site plan (refuses a plan that fails its checks)
#   2. renders 1080 PNG frames with Blender Eevee (36 s at 30 fps, 1280 x 720)
#   3. encodes an H.264 MP4 under 1000 KB plus a poster, writes the manifest
#
# Run from the repo root with the venv active. Does not commit or push.
#
#   .\.venv\Scripts\Activate.ps1
#   & .\scripts\cinematic\render_cinematic.ps1
#   & .\scripts\cinematic\render_cinematic.ps1 -Blender "D:\Blender\blender.exe"
#   & .\scripts\cinematic\render_cinematic.ps1 -Preset preview      # quick check, not published

param(
    [string]$Blender = '',
    [ValidateSet('final', 'preview')][string]$Preset = 'final'
)

$ErrorActionPreference = 'Stop'
function Write-Ok($m)   { Write-Host "[OK] $m" -ForegroundColor Green }
function Write-Fail($m) { Write-Host "[FAIL] $m" -ForegroundColor Red }
function Invoke-Strict {
    param([string]$What, [scriptblock]$Cmd)
    $ErrorActionPreference = 'Continue'
    & $Cmd
    $exit = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($exit -ne 0) { Write-Fail "$What (exit $exit)"; exit $exit }
    Write-Ok $What
}

if (-not (Test-Path 'scripts\cinematic\build_campus_scene.py')) { Write-Fail 'run this from the repo root'; exit 1 }

# --- Blender ---
if (-not $Blender) {
    $cmd = Get-Command blender -ErrorAction SilentlyContinue
    if ($cmd) { $Blender = $cmd.Source }
}
if (-not $Blender) {
    $found = Get-ChildItem 'C:\Program Files\Blender Foundation' -Recurse -Filter 'blender.exe' -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1
    if ($found) { $Blender = $found.FullName }
}
if (-not $Blender -or -not (Test-Path $Blender)) {
    Write-Fail 'Blender not found. Install Blender 4.2 LTS or later, or pass -Blender with the path to blender.exe'
    exit 1
}
$ErrorActionPreference = 'Continue'
$ver = (& $Blender --version 2>$null | Select-Object -First 1)
$ErrorActionPreference = 'Stop'
Write-Ok "Blender: $ver"

# --- encoder dependency ---
$ErrorActionPreference = 'Continue'
python -m pip show imageio-ffmpeg 1>$null 2>$null
$hasFfmpeg = $LASTEXITCODE
$ErrorActionPreference = 'Stop'
if ($hasFfmpeg -ne 0) { Invoke-Strict 'install imageio-ffmpeg' { python -m pip install imageio-ffmpeg } }

# --- 1. site plan ---
Invoke-Strict 'export site plan' { python scripts/cinematic/export_site_plan_json.py }

# --- 2. frames ---
$frames = 'build\cinematic\frames'
if (Test-Path $frames) { Remove-Item $frames -Recurse -Force }
New-Item -ItemType Directory -Path $frames | Out-Null
$env:DC_EPMS_CINE_JSON = 'build\cinematic\site_plan.json'
$env:DC_EPMS_CINE_OUT = $frames
$env:DC_EPMS_CINE_PRESET = $Preset
$env:DC_EPMS_CINE_ENGINE = 'eevee'
$t0 = Get-Date
Write-Host "Rendering ($Preset, Eevee). The final loop is 1080 frames; this can take a while."
$ErrorActionPreference = 'Continue'
& $Blender -b --factory-startup -P scripts/cinematic/build_campus_scene.py 2>&1 |
    Where-Object { $_ -match 'cinematic|Saved|Error|Traceback|OK' } | Select-Object -Last 15
$ErrorActionPreference = 'Stop'
Remove-Item Env:DC_EPMS_CINE_JSON, Env:DC_EPMS_CINE_OUT, Env:DC_EPMS_CINE_PRESET, Env:DC_EPMS_CINE_ENGINE

# Blender returns 0 even when the script fails: count the frames instead.
$fps = 30
$expected = 1080
if ($Preset -eq 'preview') { $fps = 15; $expected = 540 }
$n = (Get-ChildItem $frames -Filter 'frame_*.png').Count
$mins = [math]::Round(((Get-Date) - $t0).TotalMinutes, 1)
if ($n -ne $expected) { Write-Fail "rendered $n frames, expected $expected (see the Blender output above)"; exit 1 }
Write-Ok "rendered $n frames in $mins min"

# --- 3. encode and publish ---
if ($Preset -eq 'preview') {
    Invoke-Strict 'encode (dry run, preview not published)' {
        python scripts/cinematic/encode_web.py --frames $frames --fps $fps --engine eevee --blender "$ver" --dry-run
    }
    exit 0
}
Invoke-Strict 'encode and publish' {
    python scripts/cinematic/encode_web.py --frames $frames --fps $fps --engine eevee --blender "$ver"
}
Invoke-Strict 'video budget and manifest tests' { python -m pytest -q tests/test_cinematic.py }

Get-ChildItem 'frontend\assets\video' | Select-Object Name, Length | Format-Table -AutoSize
git status --short frontend/assets/video
Write-Host ''
Write-Host 'Done. Open frontend\assets\video\campus_loop.mp4 to review it, then commit (see the reply).'
