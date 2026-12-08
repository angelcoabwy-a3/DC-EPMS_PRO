# DC-EPMS PRO digital-twin containers (K1)

Rootless Podman packaging of the A3-Alpha twin. Decisions: ADR-028
(D24, D25, D26). Zones: ADR-027 and `config/design/network.yml`.

Status: running on the workstation since 2026-12-08: six containers
healthy, OT bridge shipping, Ollama with `gemma4:e2b` answering the
copilot, app reachable from the Windows browser at
`http://127.0.0.1:8080/`. That bring-up used manual equivalents of the
K1d fixes (DC-EPMS-099, DC-EPMS-100); the scripted path is verified
here with stub tests and confirmed on the workstation when K1d is
applied.

## Services

| Service | Image | Networks | Notes |
| --- | --- | --- | --- |
| tsdb | `timescale/timescaledb:2.31.0-pg16` | net-dmz | No published port. Capability exception for the entrypoint. |
| sim-engine | `localhost/dc-twin-sim-engine:0.21.1` | net-ot, net-dmz, net-ai | Real backend and simulator, root Dockerfile, no RAG. |
| ui-3d | `localhost/dc-twin-ui-3d:0.21.1` | net-dmz, net-ui | Nginx proxy, the only published port: 127.0.0.1:8080. |
| ai-copilot | `ollama/ollama:0.40.19` | net-ai | Model `gemma4:e2b`, CPU. Not started in the LM Studio profile. |
| modbus-sim | `localhost/dc-twin-modbus-sim:0.21.1` | net-ot | Bench field device, SIMULATED quality. |
| gateway | `localhost/dc-twin-gateway:0.21.1` | net-ot | `gateway-rs`: Modbus TCP poll, proto ingest to sim-engine. |

## Zones and conduits

| Network | Internal | IEC 62443 (network.yml) |
| --- | --- | --- |
| net-ot | yes | Z-OT-SCADA (bench collapse: one simulated device for several OT zones) |
| net-dmz | yes | Z-DMZ |
| net-ai | yes | Z-DMZ segment for the model runtime |
| net-ui | no | conduit C-06 toward the operator browser |
| net-host-llm | no | optional profile only: documented exception for host LM Studio |

`sim-engine` joining net-ot and net-dmz is conduit C-05; `ui-3d` joining
net-dmz and net-ui is conduit C-06. `tests/test_dc_twin_infra.py`
checks every id against the network model.

## Hardening

Every container: read-only root file system, all capabilities dropped,
`no-new-privileges`, pinned tags. Exceptions:

- `tsdb` adds CHOWN, DAC_OVERRIDE, FOWNER, SETGID, SETUID so the
  PostgreSQL entrypoint can initialise the volume and drop to `postgres`.
- `ai-copilot` runs as the image's root user; rootless Podman maps it to
  the unprivileged host user.
- `sim-engine` LM Studio profile joins `net-host-llm` (not internal).
- WSL2 Podman machine only (DC-EPMS-099): the `pids` cgroup controller is
  not delegated to the rootless user, so every container fails with exit
  126. `setup-host.sh` detects it with a probe container and writes
  `pids_limit = 0` to the user `containers.conf`; hosts that delegate the
  controller (K2) keep the default limit.

Writable paths: tmpfs for `/tmp`, logs and uploads; named volumes
`dc-twin-tsdb-data`, `dc-twin-agent-state` (agent audit log) and
`dc-twin-ollama` (model store). `sim-engine` runs as UID 10001, so its
mounts carry an owner (DC-EPMS-100): `:U` in the quadlets (owner `epms`,
mode 755); in compose, mode 1777 on the two tmpfs (compose has no portable
owner option) and an image directory owned by `epms` for the volume.

The database password is a file, never an environment value:
`secrets/pg_password` (compose, gitignored) or the Podman secret
`dc-twin-pg-password` (quadlets), mounted at `/run/secrets/pg_password`.

## Run on the workstation (Podman Desktop on WSL2, D26)

Use quadlets: the Podman machine has no compose provider inside it.

1. The old Docker stack (root `docker-compose.yml`, containers
   `epms-backend` and `epms-db`) was retired in K1e. If those containers
   still exist on a machine, stop them: they own ports 8080 and 5432.
   `docker stop epms-backend epms-db`
2. One machine for the twin (WSL2 gives it about half of the host RAM
   whatever `--memory` says):
   `podman machine init dc-twin --rootful=false`, then
   `podman machine start dc-twin` and
   `podman system connection default dc-twin`.
3. `podman machine ssh dc-twin`, then
   `cd /mnt/c/dev/DC-EPMS_PRO/deploy/dc-twin-infra`
4. `./scripts/setup-host.sh --mode quadlet` (builds four images, probes
   cgroups, creates the Podman secret, pulls `gemma4:e2b`, about 4.6 GB,
   installs the quadlets).
5. Run the `systemctl --user` lines it prints (`reset-failed`, then
   `restart`).
6. `./scripts/healthcheck.sh`
7. Windows browser: `http://127.0.0.1:8080/`

Rerun after a repository update: `./scripts/setup-host.sh --mode quadlet
--skip-model`, then the printed `systemctl` lines.

Compose (`podman compose up -d`) works where a compose provider exists,
for example on a Linux host with podman-compose.

LM Studio on the host instead of Ollama: `--ai lmstudio-host`, and
`podman compose -f compose.yaml -f compose.lmstudio-host.yaml up -d`.

Only one stack at a time: compose and quadlets share container,
network and volume names.

## Twin telemetry stream

`WS /ws/telemetry` (through ui-3d: `ws://127.0.0.1:8080/ws/telemetry`)
sends one JSON frame every 500 ms:

- `plant`: per-path state and compact device readings from the device
  controller, plus `events` not sent before on this connection.
- `channels`: Kalman channel payload, only when a new simulator tick
  landed (the simulator ticks every 5 s); `sim_tick_age_ms` says how old
  the tick is.
- `quality: "simulated"` on every frame. No hot-aisle field: the
  simulator does not model it.

## Not verified yet

- GPU passthrough of Podman on WSL2 (Ollama stays on CPU until then).
- Reaching Windows LM Studio from the Podman machine (optional profile).
- The compose path end to end (the workstation runs quadlets).
