"""K1a: digital-twin containers (deploy/dc-twin-infra, ADR-028).

Static checks only: they read compose, quadlets, Containerfiles, the
Nginx config and the scripts. Nothing here starts a container. The
guards:

* zones: every network maps to a zone or conduit of
  config/design/network.yml, internal where the zone demands it, and
  every service that bridges two networks is a declared conduit;
* hardening: read-only, all capabilities dropped, no-new-privileges,
  pinned tags, one published port on loopback, documented exceptions;
* parity: compose and quadlets describe the same stack;
* AI profiles (D25 a): Ollama by default, LM Studio host as the only
  documented egress exception;
* the OT bridge config keeps the bench register map (D24 a).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
INFRA = ROOT / "deploy" / "dc-twin-infra"
QUADLETS = INFRA / "quadlets"
LMSTUDIO_PROFILE = QUADLETS / "profiles" / "lmstudio-host"

SERVICES = {"tsdb", "sim-engine", "ui-3d", "ai-copilot", "modbus-sim", "gateway"}
EXPECTED_NETWORKS = {
    "tsdb": {"net-dmz"},
    "sim-engine": {"net-ot", "net-dmz", "net-ai"},
    "ui-3d": {"net-dmz", "net-ui"},
    "ai-copilot": {"net-ai"},
    "modbus-sim": {"net-ot"},
    "gateway": {"net-ot"},
}
INTERNAL = {"net-ot", "net-dmz", "net-ai"}
TSDB_CAPS = {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"}
PINNED_EXTERNAL = re.compile(r"^docker\.io/[a-z0-9./-]+:[0-9][A-Za-z0-9.-]*$")
LOCAL_IMAGE = re.compile(r"^localhost/dc-twin-[a-z0-9-]+:(\d+\.\d+\.\d+)$")


def _version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load((INFRA / "compose.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def override() -> dict:
    return yaml.safe_load((INFRA / "compose.lmstudio-host.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def network_model() -> dict:
    return yaml.safe_load((ROOT / "config" / "design" / "network.yml").read_text(encoding="utf-8"))


def parse_unit(path: Path) -> dict[str, dict[str, list[str]]]:
    """Minimal systemd/quadlet parser: repeated keys become lists."""
    sections: dict[str, dict[str, list[str]]] = {}
    current = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1], {})
            continue
        assert current is not None, f"{path.name}: key outside a section: {line}"
        key, _, value = line.partition("=")
        current.setdefault(key.strip(), []).append(value.strip())
    return sections


def _one(unit: dict, section: str, key: str) -> str:
    values = unit[section][key]
    assert len(values) == 1, f"{key} set {len(values)} times"
    return values[0]


def _quadlet_networks(unit: dict) -> set[str]:
    out = set()
    for ref in unit["Container"].get("Network", []):
        assert ref.startswith("dc-twin-"), ref
        assert ref.endswith(".network"), ref
        out.add(ref[len("dc-twin-") : -len(".network")])
    return out


def _mount_path(entry: str) -> str:
    """'/app/logs:mode=1777' or '/app/logs:U' -> '/app/logs'."""
    return entry.split(":", 1)[0]


def _quadlet_for(service: str, profile_dir: Path | None = None) -> dict:
    name = f"dc-twin-{service}.container"
    path = (
        (profile_dir / name) if profile_dir and (profile_dir / name).exists() else QUADLETS / name
    )
    return parse_unit(path)


# ── zones ───────────────────────────────────────────────────────────────
class TestZones:
    def test_services(self, compose):
        assert set(compose["services"]) == SERVICES

    def test_service_networks(self, compose):
        for name, svc in compose["services"].items():
            assert set(svc["networks"]) == EXPECTED_NETWORKS[name], name

    def test_internal_flags(self, compose):
        for name, net in compose["networks"].items():
            assert bool(net.get("internal", False)) == (name in INTERNAL), name

    def test_network_names_are_prefixed(self, compose):
        for name, net in compose["networks"].items():
            assert net["name"] == f"dc-twin-{name}"

    def test_zone_and_conduit_ids_exist_in_network_model(self, compose, network_model):
        zones = {z["id"]: z for z in network_model["zones"]}
        conduits = {c["id"] for c in network_model["conduits"]}
        for name, net in compose["networks"].items():
            tag = net["x-iec62443"]
            if "zone" in tag:
                assert tag["zone"] in zones, name
            else:
                assert tag["conduit"] in conduits, name

    def test_target_security_levels(self, compose, network_model):
        zones = {z["id"]: z for z in network_model["zones"]}
        assert zones[compose["networks"]["net-ot"]["x-iec62443"]["zone"]]["sl_t"] == 2
        assert zones[compose["networks"]["net-dmz"]["x-iec62443"]["zone"]]["sl_t"] == 3

    def test_bridging_services_are_declared_conduits(self, compose, network_model):
        """A service on two networks of different zones must be a conduit."""
        nets = compose["networks"]
        zone_of = {n: v["x-iec62443"].get("zone") for n, v in nets.items()}
        pairs = {frozenset((c["a"], c["b"])) for c in network_model["conduits"]}
        conduit_nets = {n for n, v in nets.items() if "conduit" in v["x-iec62443"]}
        for name, svc in compose["services"].items():
            zoned = {zone_of[n] for n in svc["networks"] if zone_of[n]}
            if len(zoned) > 1:
                assert len(zoned) == 2, (name, zoned)
                assert frozenset(zoned) in pairs, (name, zoned)
            on_conduit = conduit_nets & set(svc["networks"])
            if on_conduit:
                assert name == "ui-3d", f"{name} must not touch {on_conduit}"

    def test_forbidden_pairs_never_share_a_network(self, compose, network_model):
        zone_of = {n: v["x-iec62443"].get("zone") for n, v in compose["networks"].items()}
        forbidden = [
            frozenset((f["a"], f["b"])) for f in network_model["forbidden"] if "a" in f and "b" in f
        ]
        for svc in compose["services"].values():
            zoned = {zone_of[n] for n in svc["networks"] if zone_of[n]}
            for pair in forbidden:
                assert not pair <= zoned


# ── hardening ───────────────────────────────────────────────────────────
class TestHardening:
    def test_every_service_is_hardened(self, compose):
        for name, svc in compose["services"].items():
            assert svc["read_only"] is True, name
            assert svc["cap_drop"] == ["ALL"], name
            assert "no-new-privileges:true" in svc["security_opt"], name

    def test_only_tsdb_adds_capabilities(self, compose):
        for name, svc in compose["services"].items():
            if name == "tsdb":
                assert set(svc["cap_add"]) == TSDB_CAPS
            else:
                assert "cap_add" not in svc, name

    def test_images_are_pinned(self, compose):
        version = _version()
        for name, svc in compose["services"].items():
            image = svc["image"]
            assert ":latest" not in image, name
            local = LOCAL_IMAGE.match(image)
            if local:
                assert local.group(1) == version, f"{name} tag {local.group(1)} != {version}"
            else:
                assert PINNED_EXTERNAL.match(image), f"{name}: {image} is not a pinned tag"

    def test_single_published_port_on_loopback(self, compose):
        published = {n: s["ports"] for n, s in compose["services"].items() if "ports" in s}
        assert published == {"ui-3d": ["127.0.0.1:8080:8080"]}

    def test_no_inline_password(self, compose):
        text = (INFRA / "compose.yaml").read_text(encoding="utf-8")
        assert "POSTGRES_PASSWORD:" not in text
        assert "PG_PASSWORD:" not in text
        for name in ("tsdb", "sim-engine"):
            assert compose["services"][name]["secrets"] == ["pg_password"]
        assert compose["secrets"]["pg_password"]["file"] == "./secrets/pg_password"

    def test_secrets_folder_is_gitignored(self):
        if shutil.which("git") is None:
            pytest.skip("git not available")
        res = subprocess.run(
            ["git", "check-ignore", "-q", "deploy/dc-twin-infra/secrets/pg_password"],
            cwd=ROOT,
            check=False,
        )
        assert res.returncode == 0

    def test_writable_paths_are_declared(self, compose):
        sim = compose["services"]["sim-engine"]
        assert {"/tmp", "/app/logs", "/app/data/tech_assist_uploads"} <= {
            _mount_path(t) for t in sim["tmpfs"]
        }
        assert "dc-twin-agent-state:/app/data/agent_state" in sim["volumes"]

    def test_non_root_writable_mounts_have_an_owner(self, compose):
        """DC-EPMS-100: sim-engine runs as UID 10001; a bare tmpfs is root 755."""
        sim = compose["services"]["sim-engine"]
        for entry in sim["tmpfs"]:
            if _mount_path(entry) != "/tmp":
                assert entry.endswith(":mode=1777"), entry
        for unit in (_quadlet_for("sim-engine"), _quadlet_for("sim-engine", LMSTUDIO_PROFILE)):
            c = unit["Container"]
            for entry in c["Tmpfs"]:
                if entry != "/tmp":
                    assert entry.endswith(":U"), entry
            for entry in c["Volume"]:
                assert entry.endswith(":U"), entry

    def test_image_creates_the_writable_paths_for_epms(self):
        df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        line = next(
            ln for ln in df.splitlines() if ln.startswith("RUN mkdir -p /app/data /app/logs")
        )
        for path in ("/app/data/agent_state", "/app/data/tech_assist_uploads"):
            assert path in line
        assert "chown -R epms:epms /app" in df

    def test_sim_engine_has_no_rag(self):
        setup = (INFRA / "scripts" / "setup-host.sh").read_text(encoding="utf-8")
        assert "--build-arg EXTRAS=db,obs --build-arg INSTALL_TORCH=0" in setup
        assert "rag" not in re.search(r"EXTRAS=([a-z,]+)", setup).group(1)


# ── AI runtime profiles (D25 a) ─────────────────────────────────────────
class TestAiProfiles:
    def test_default_is_ollama_in_net_ai(self, compose):
        ai = compose["services"]["ai-copilot"]
        assert ai["image"].startswith("docker.io/ollama/ollama:")
        assert ai["networks"] == ["net-ai"]
        env = compose["services"]["sim-engine"]["environment"]
        assert env["LM_STUDIO_URL"] == "http://dc-twin-ai-copilot:11434"

    def test_lmstudio_profile_is_the_only_exception(self, override):
        assert set(override["services"]) == {"sim-engine", "ai-copilot"}
        assert override["services"]["ai-copilot"]["profiles"] == ["disabled"]
        sim = override["services"]["sim-engine"]
        assert set(sim["networks"]) == {"net-ot", "net-dmz", "net-ai", "net-host-llm"}
        assert sim["environment"]["LM_STUDIO_URL"] == "http://host.containers.internal:1234"
        net = override["networks"]["net-host-llm"]
        assert not net.get("internal", False)
        assert "exception" in net["x-iec62443"]

    def test_quadlet_profiles_match_compose(self, override):
        default = _quadlet_for("sim-engine")
        lm = _quadlet_for("sim-engine", LMSTUDIO_PROFILE)
        assert _quadlet_networks(default) == {"net-ot", "net-dmz", "net-ai"}
        assert _quadlet_networks(lm) == {"net-ot", "net-dmz", "net-ai", "net-host-llm"}
        env_default = dict(e.split("=", 1) for e in default["Container"]["Environment"])
        env_lm = dict(e.split("=", 1) for e in lm["Container"]["Environment"])
        assert env_default["LM_STUDIO_URL"] == "http://dc-twin-ai-copilot:11434"
        assert (
            env_lm["LM_STUDIO_URL"]
            == override["services"]["sim-engine"]["environment"]["LM_STUDIO_URL"]
        )
        env_default.pop("LM_STUDIO_URL")
        env_lm.pop("LM_STUDIO_URL")
        assert env_default == env_lm
        hostnet = parse_unit(LMSTUDIO_PROFILE / "dc-twin-net-host-llm.network")
        assert "Internal" not in hostnet["Network"]

    def test_model_is_gemma4_e2b(self):
        setup = (INFRA / "scripts" / "setup-host.sh").read_text(encoding="utf-8")
        assert 'MODEL="gemma4:e2b"' in setup


# ── compose / quadlet parity ────────────────────────────────────────────
class TestQuadletParity:
    def test_one_container_file_per_service(self):
        names = {p.name for p in QUADLETS.glob("*.container")}
        assert names == {f"dc-twin-{s}.container" for s in SERVICES}

    def test_networks(self, compose):
        for name in compose["networks"]:
            unit = parse_unit(QUADLETS / f"dc-twin-{name}.network")
            assert _one(unit, "Network", "NetworkName") == f"dc-twin-{name}"
            internal = unit["Network"].get("Internal", ["false"])[0] == "true"
            assert internal == (name in INTERNAL), name

    def test_volumes(self, compose):
        for name in compose["volumes"]:
            unit = parse_unit(QUADLETS / f"{name}.volume")
            assert _one(unit, "Volume", "VolumeName") == name

    def test_containers(self, compose):
        for name, svc in compose["services"].items():
            unit = _quadlet_for(name)
            c = unit["Container"]
            assert _one(unit, "Container", "ContainerName") == svc["container_name"]
            assert _one(unit, "Container", "Image") == svc["image"], name
            assert _quadlet_networks(unit) == set(svc["networks"]), name
            assert _one(unit, "Container", "ReadOnly") == "true", name
            assert _one(unit, "Container", "DropCapability") == "all", name
            assert _one(unit, "Container", "NoNewPrivileges") == "true", name
            caps = set(" ".join(c.get("AddCapability", [])).split())
            assert caps == set(svc.get("cap_add", [])), name
            assert {_mount_path(t) for t in c.get("Tmpfs", [])} == {
                _mount_path(t) for t in svc.get("tmpfs", [])
            }, name
            ports = c.get("PublishPort", [])
            assert ports == svc.get("ports", []), name
            env = dict(e.split("=", 1) for e in c.get("Environment", []))
            assert env == {k: str(v) for k, v in svc.get("environment", {}).items()}, name
            vols = {v.replace(".volume:", ":").removesuffix(":U") for v in c.get("Volume", [])}
            assert vols == set(svc.get("volumes", [])), name
            if svc.get("secrets"):
                assert c["Secret"] == ["dc-twin-pg-password,type=mount,target=pg_password"]

    def test_quadlet_dry_run(self, tmp_path):
        quadlet = Path("/usr/libexec/podman/quadlet")
        if not quadlet.exists():
            pytest.skip("podman quadlet generator not installed here")
        for profile in ("ollama", "lmstudio-host"):
            target = tmp_path / profile
            target.mkdir()
            for f in [
                *QUADLETS.glob("*.network"),
                *QUADLETS.glob("*.volume"),
                *QUADLETS.glob("*.container"),
            ]:
                if profile == "lmstudio-host" and f.name in (
                    "dc-twin-ai-copilot.container",
                    "dc-twin-sim-engine.container",
                ):
                    continue
                shutil.copy(f, target / f.name)
            if profile == "lmstudio-host":
                for f in LMSTUDIO_PROFILE.iterdir():
                    shutil.copy(f, target / f.name)
            res = subprocess.run(
                [str(quadlet), "-dryrun", "-user"],
                env={"QUADLET_UNIT_DIRS": str(target), "PATH": "/usr/bin:/bin"},
                capture_output=True,
                text=True,
                check=False,
            )
            assert res.returncode == 0, res.stderr
            assert res.stdout.count("ExecStart=") == len(list(target.glob("*")))


# ── OT bridge (D24 a) ───────────────────────────────────────────────────
class TestOtBridge:
    def test_container_config_keeps_bench_register_map(self):
        bench = tomllib.loads(
            (ROOT / "edge" / "gateway-rs" / "gateway.toml").read_text(encoding="utf-8")
        )
        box = tomllib.loads(
            (INFRA / "containers" / "gateway" / "gateway.container.toml").read_text(
                encoding="utf-8"
            )
        )
        assert box["channels"] == bench["channels"]
        assert box["site_id"] == bench["site_id"]
        assert box["poll_period_ms"] == bench["poll_period_ms"]
        assert box["device"]["host"] == "dc-twin-modbus-sim"
        assert box["device"]["port"] == bench["device"]["port"]
        assert (
            box["backend_ingest_url"] == "http://dc-twin-sim-engine:8080/api/telemetry/ingest/proto"
        )

    def test_simulated_channels_stay_simulated(self):
        box = tomllib.loads(
            (INFRA / "containers" / "gateway" / "gateway.container.toml").read_text(
                encoding="utf-8"
            )
        )
        assert all(ch.get("quality") == "simulated" for ch in box["channels"])

    def test_modbus_sim_binds_on_the_internal_network(self):
        cf = (INFRA / "containers" / "gateway" / "Containerfile").read_text(encoding="utf-8")
        assert 'ENTRYPOINT ["/usr/local/bin/modbus-sim", "1502", "0.0.0.0"]' in cf
        src = (ROOT / "edge" / "gateway-rs" / "src" / "bin" / "modbus_sim.rs").read_text(
            encoding="utf-8"
        )
        assert 'unwrap_or_else(|| "127.0.0.1".to_string())' in src

    def test_no_mqtt_broker_in_k1(self, compose):
        for name, svc in compose["services"].items():
            assert "mosquitto" not in name
            assert "mosquitto" not in svc["image"]
            assert "mqtt" not in name


# ── Containerfiles, Nginx, scripts ──────────────────────────────────────
class TestBuildFiles:
    def test_external_base_images_are_pinned(self):
        for cf in INFRA.glob("containers/*/Containerfile"):
            for image in re.findall(
                r"^ARG [A-Z_]+_IMAGE=(\S+)$", cf.read_text(encoding="utf-8"), re.M
            ):
                assert PINNED_EXTERNAL.match(image) or re.match(
                    r"^docker\.io/[a-z0-9./-]+:bookworm-\d{8}-slim$", image
                ), image

    def test_root_dockerfile_switches(self):
        df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        assert "ARG INSTALL_TORCH=1" in df
        assert 'if [ "${INSTALL_TORCH}" = "1" ]; then' in df
        assert "COPY --chown=epms:epms data/ ./data/" in df

    def test_dockerignore_keeps_tracked_runtime_data(self):
        lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        assert "data/*" in lines
        assert "data/" not in lines
        for keep in ("!data/corpus/", "!data/mop_ups_bypass.json", "!data/panel_training.json"):
            assert keep in lines
        for drop in ("node_modules/", "edge/gateway-rs/target/", "deploy/dc-twin-infra/secrets/"):
            assert drop in lines

    def test_nginx_proxies_websockets_and_hides_version(self):
        conf = (INFRA / "containers" / "ui-3d" / "default.conf").read_text(encoding="utf-8")
        assert "server dc-twin-sim-engine:8080;" in conf
        assert "server_tokens off;" in conf
        for loc in ("location /ws/ {", "location = /api/hermes {"):
            block = conf.split(loc, 1)[1].split("}", 1)[0]
            assert "proxy_set_header Upgrade $http_upgrade;" in block
            assert "proxy_set_header Connection $connection_upgrade;" in block
        sse = conf.split("location /api/telemetry/stream {", 1)[1].split("}", 1)[0]
        assert "proxy_buffering off;" in sse

    @pytest.mark.parametrize("script", ["setup-host.sh", "healthcheck.sh"])
    def test_script_header(self, script):
        text = (INFRA / "scripts" / script).read_text(encoding="utf-8")
        assert text.startswith("#!/usr/bin/env bash\n")
        assert "\nset -euo pipefail\n" in text
        assert "\r" not in text

    @pytest.mark.parametrize("script", ["setup-host.sh", "healthcheck.sh"])
    def test_shellcheck(self, script):
        if shutil.which("shellcheck") is None:
            pytest.skip("shellcheck not installed here")
        res = subprocess.run(
            ["shellcheck", str(INFRA / "scripts" / script)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, res.stdout

    def test_deploy_files_stay_lf_on_windows_checkouts(self):
        if shutil.which("git") is None:
            pytest.skip("git not available")
        for rel in (
            "deploy/dc-twin-infra/scripts/setup-host.sh",
            "deploy/dc-twin-infra/quadlets/dc-twin-sim-engine.container",
            "deploy/dc-twin-infra/compose.yaml",
        ):
            res = subprocess.run(
                ["git", "check-attr", "eol", "--", rel],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            assert res.stdout.strip().endswith("eol: lf"), res.stdout

    def test_setup_dry_run(self):
        bash = shutil.which("bash")
        if bash is None or sys.platform == "win32":
            pytest.skip("bash dry run needs a POSIX shell")
        res = subprocess.run(
            [bash, str(INFRA / "scripts" / "setup-host.sh"), "--dry-run", "--mode", "quadlet"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, res.stderr
        out = res.stdout
        version = _version()
        for image in ("sim-engine", "ui-3d", "gateway", "modbus-sim"):
            assert f"localhost/dc-twin-{image}:{version}" in out
        assert "ollama pull gemma4:e2b" in out
        assert "podman secret create dc-twin-pg-password" in out
        assert "systemctl --user daemon-reload" in out
        assert "cgroups probe (DC-EPMS-099)" in out
        assert "systemctl --user reset-failed" in out
        assert "systemctl --user restart dc-twin-tsdb.service dc-twin-sim-engine.service" in out

    def test_image_tag_in_setup_matches_version(self):
        setup = (INFRA / "scripts" / "setup-host.sh").read_text(encoding="utf-8")
        assert f'IMAGE_TAG="{_version()}"' in setup
        compose_text = (INFRA / "compose.yaml").read_text(encoding="utf-8")
        assert re.search(r'OLLAMA_IMAGE="([^"]+)"', setup).group(1) in compose_text

    def test_ascii_only(self):
        for path in INFRA.rglob("*"):
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                bad = {ch for ch in text if ord(ch) > 127}
                assert not bad, f"{path.relative_to(ROOT)}: {sorted(bad)}"


# ── behaviour of the scripts against a stub podman (K1d) ────────────────
STUB_PODMAN = r"""#!/usr/bin/env bash
# Stub podman for tests. State comes from environment variables.
#   STUB_MISSING   space separated container names that do not exist
#   STUB_VANISH    container that exists but fails every inspect
#   STUB_NETS      space separated network names that exist
#   STUB_PIDS      "fail" makes the probe fail with the crun pids error
#                  unless $XDG_CONFIG_HOME/containers/containers.conf exists
#   STUB_PROBE_ERR other probe error text (probe fails with it)
in_list() { case " $2 " in *" $1 "*) return 0 ;; esac; return 1; }
case "$1" in
  container)
    [ "$2" = exists ] || exit 0
    in_list "$3" "${STUB_MISSING:-}" && exit 1
    exit 0 ;;
  inspect)
    name="${*: -1}"
    [ "$name" = "${STUB_VANISH:-}" ] && { echo 'Error: no such object' >&2; exit 125; }
    case "$3" in
      *ReadonlyRootfs*) echo true ;;
      *Health*) echo healthy ;;
      *Running*) echo true ;;
      *) echo running ;;
    esac ;;
  network)
    if [ "$2" = exists ]; then in_list "$3" "${STUB_NETS:-}" && exit 0; exit 1; fi
    echo true ;;
  port) exit 0 ;;
  info) echo true ;;
  image) exit 0 ;;
  secret) exit 0 ;;
  run)
    if [ -n "${STUB_PROBE_ERR:-}" ]; then echo "$STUB_PROBE_ERR" >&2; exit 126; fi
    if [ "${STUB_PIDS:-}" = fail ] && [ ! -f "$XDG_CONFIG_HOME/containers/containers.conf" ]; then
      echo 'Error: OCI runtime error: crun: controller `pids` is not available under /sys/fs/cgroup/x' >&2
      exit 126
    fi
    exit 0 ;;
esac
exit 0
"""

STUB_SYSTEMCTL = """#!/usr/bin/env bash
case "$*" in *NRestarts*) echo "${STUB_RESTARTS:-0}" ;; esac
exit 0
"""


@pytest.fixture
def stub_env(tmp_path):
    if sys.platform == "win32" or shutil.which("bash") is None:
        pytest.skip("script behaviour tests need a POSIX shell")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, body in (("podman", STUB_PODMAN), ("systemctl", STUB_SYSTEMCTL)):
        f = bindir / name
        f.write_text(body, encoding="utf-8", newline="\n")
        f.chmod(0o755)
    home = tmp_path / "home"
    (home / ".config").mkdir(parents=True)
    env = {
        "PATH": f"{bindir}:/usr/bin:/bin",
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        # A port nothing listens on: the HTTP probes answer "nothing".
        "DC_TWIN_UI_URL": "http://127.0.0.1:9",
        "STUB_NETS": "dc-twin-net-ot dc-twin-net-dmz dc-twin-net-ai",
    }
    return env


def _run(script: str, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(INFRA / "scripts" / script), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


class TestHealthcheckBehaviour:
    def test_missing_tsdb_is_never_an_ok(self, stub_env):
        res = _run("healthcheck.sh", {**stub_env, "STUB_MISSING": "dc-twin-tsdb"})
        assert res.returncode == 1
        assert "[OK]   tsdb publishes no ports" not in res.stdout
        assert "[FAIL] tsdb port check skipped: dc-twin-tsdb does not exist" in res.stdout

    def test_missing_ai_copilot_fails_in_the_ollama_profile(self, stub_env):
        res = _run("healthcheck.sh", {**stub_env, "STUB_MISSING": "dc-twin-ai-copilot"})
        assert "[FAIL] dc-twin-ai-copilot does not exist" in res.stdout

    def test_missing_ai_copilot_warns_in_the_lmstudio_profile(self, stub_env):
        env = {
            **stub_env,
            "STUB_MISSING": "dc-twin-ai-copilot",
            "STUB_NETS": stub_env["STUB_NETS"] + " dc-twin-net-host-llm",
        }
        res = _run("healthcheck.sh", env)
        assert (
            "[WARN] dc-twin-ai-copilot not present (lmstudio-host profile installed)" in res.stdout
        )

    def test_vanishing_container_is_a_fail_not_an_abort(self, stub_env):
        res = _run("healthcheck.sh", {**stub_env, "STUB_VANISH": "dc-twin-ui-3d"})
        assert "[FAIL] dc-twin-ui-3d disappeared during the check (crash loop?)" in res.stdout
        assert "check(s) failed" in res.stdout, "the run must reach its summary"
        assert "no such object" not in res.stdout + res.stderr

    def test_restart_counter_is_reported(self, stub_env):
        res = _run("healthcheck.sh", {**stub_env, "STUB_RESTARTS": "72"})
        assert "[WARN] dc-twin-sim-engine.service restarted 72 time(s)" in res.stdout


class TestSetupCgroupsProbe:
    ARGS = ("--mode", "quadlet", "--skip-build", "--skip-model")

    @pytest.fixture(autouse=True)
    def _fresh_host(self, stub_env):
        # First install: no twin container exists yet, so the port
        # preflight sees a free 8080.
        stub_env["STUB_MISSING"] = "dc-twin-ui-3d"

    def _conf(self, env: dict) -> Path:
        return Path(env["XDG_CONFIG_HOME"]) / "containers" / "containers.conf"

    def test_delegating_host_keeps_the_pids_limit(self, stub_env):
        res = _run("setup-host.sh", stub_env, *self.ARGS)
        assert res.returncode == 0, res.stderr
        assert "[OK] containers start with the default pids limit" in res.stdout
        assert not self._conf(stub_env).exists()

    def test_wsl_host_gets_pids_limit_zero(self, stub_env):
        env = {**stub_env, "STUB_PIDS": "fail"}
        res = _run("setup-host.sh", env, *self.ARGS)
        assert res.returncode == 0, res.stderr
        text = self._conf(env).read_text(encoding="utf-8")
        assert "[containers]\npids_limit = 0\n" in text
        assert "DC-EPMS-099" in text
        assert "[OK] probe container starts with pids_limit = 0" in res.stdout

    def test_rerun_reports_the_existing_setting(self, stub_env):
        env = {**stub_env, "STUB_PIDS": "fail"}
        assert _run("setup-host.sh", env, *self.ARGS).returncode == 0
        res = _run("setup-host.sh", env, *self.ARGS)
        assert res.returncode == 0, res.stderr
        assert "[OK] containers start (pids_limit = 0 already set in" in res.stdout

    def test_existing_containers_conf_is_not_edited(self, stub_env):
        env = {**stub_env, "STUB_PIDS": "fail"}
        conf = self._conf(env)
        conf.parent.mkdir(parents=True)
        conf.write_text('[engine]\nevents_logger = "file"\n', encoding="utf-8")
        # The stub probe passes once the file exists, so force the pids error.
        env["STUB_PROBE_ERR"] = (
            "Error: OCI runtime error: crun: controller `pids` is not available under x"
        )
        res = _run("setup-host.sh", env, *self.ARGS)
        assert res.returncode == 1
        assert conf.read_text(encoding="utf-8") == '[engine]\nevents_logger = "file"\n'
        assert "is not edited automatically" in res.stderr

    def test_other_probe_errors_stop_the_setup(self, stub_env):
        env = {**stub_env, "STUB_PROBE_ERR": "Error: something else broke"}
        res = _run("setup-host.sh", env, *self.ARGS)
        assert res.returncode == 1
        assert "probe container failed" in res.stderr
        assert not self._conf(env).exists()

    def test_quadlets_install_the_owner_fix(self, stub_env):
        res = _run("setup-host.sh", stub_env, *self.ARGS)
        assert res.returncode == 0, res.stderr
        dest = (
            Path(stub_env["XDG_CONFIG_HOME"])
            / "containers"
            / "systemd"
            / "dc-twin-sim-engine.container"
        )
        assert "Tmpfs=/app/logs:U" in dest.read_text(encoding="utf-8")
