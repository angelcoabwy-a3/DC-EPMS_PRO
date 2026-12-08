# DC-EPMS PRO digital-twin containers (K1)

Rootless Podman packaging of the A3-Alpha twin. Decisions: ADR-028
(D24, D25, D26). Zones: ADR-027 and `config/design/network.yml`.

Status: built and checked statically (compose config, quadlet dry run,
Nginx syntax, shellcheck, pytest). Not yet started on the workstation.

## Services

| Service | Image | Networks | Notes |
| --- | --- | --- | --- |
| tsdb | `timescale/timescaledb:2.31.0-pg16` | net-dmz | No published port. Capability exception for the entrypoint. |
| sim-engine | `localhost/dc-twin-sim-engine:0.21.0` | net-ot, net-dmz, net-ai | Real backend and simulator, root Dockerfile, no RAG. |
| ui-3d | `localhost/dc-twin-ui-3d:0.21.0` | net-dmz, net-ui | Nginx proxy, the only published port: 127.0.0.1:8080. |
| ai-copilot | `ollama/ollama:0.40.19` | net-ai | Model `gemma4:e2b`, CPU. Not started in the LM Studio profile. |
| modbus-sim | `localhost/dc-twin-modbus-sim:0.21.0` | net-ot | Bench field device, SIMULATED quality. |
| gateway | `localhost/dc-twin-gateway:0.21.0` | net-ot | `gateway-rs`: Modbus TCP poll, proto ingest to sim-engine. |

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

Writable paths: tmpfs for `/tmp`, logs and uploads; named volumes
`dc-twin-tsdb-data`, `dc-twin-agent-state` (agent audit log) and
`dc-twin-ollama` (model store).

The database password is a file, never an environment value:
`secrets/pg_password` (compose, gitignored) or the Podman secret
`dc-twin-pg-password` (quadlets), mounted at `/run/secrets/pg_password`.

## Run on the workstation (Podman Desktop on WSL2, D26)

1. Stop the old Docker stack: it owns ports 8080 and 5432.
   `docker stop epms-backend epms-db`
2. Open a shell in the Podman machine: `podman machine ssh`.
3. `cd /mnt/c/dev/DC-EPMS_PRO/deploy/dc-twin-infra`
4. `./scripts/setup-host.sh` (builds four images, writes the password,
   pulls `gemma4:e2b` once; about 7 GB).
5. `podman compose up -d`
6. `./scripts/healthcheck.sh`
7. Browser: `http://127.0.0.1:8080/`

Quadlets instead of compose: `./scripts/setup-host.sh --mode quadlet`,
then the `systemctl --user start` line it prints.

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

- First start on the G14 (image pulls, build time, read-only paths at
  runtime).
- GPU passthrough of Podman on WSL2 (Ollama stays on CPU until then).
- Reaching Windows LM Studio from the Podman machine.
- Whether `podman compose` on the workstation uses the docker-compose or
  podman-compose provider; both read `compose.yaml`.
