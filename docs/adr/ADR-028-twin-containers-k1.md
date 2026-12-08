# ADR-028: Digital-twin containers (K1): zones as networks, real simulator stream

- Status: accepted; running on the operator workstation since 2026-12-08 (addendum 1)
- Date: 2026-12-07
- Deciders: Wilmer Y. Angel Beltran (operator: decisions D24, D25, D26),
  Claude (proposal and implementation)

## Context and problem statement

DC-EPMS PRO ran as one process (Render, or uvicorn on the workstation)
plus an older Docker compose file with a database and the backend on
non-internal networks. The OpenUSD pillar (O2) needs the simulator to run
headless in a reproducible container, and the IEC 62443 zone model of
ADR-027 existed only on paper. K1 packages the twin as rootless Podman
containers whose networks are the zones.

## Decision

1. Code lives in `deploy/dc-twin-infra/`: `compose.yaml` for
   development (`podman compose`) and `quadlets/` for systemd user units
   (Podman Quadlets). The two describe the same images, networks,
   volumes and hardening; a pytest parity test keeps them in step.
2. Six containers: `tsdb` (TimescaleDB), `sim-engine` (the real backend
   built from the root Dockerfile with `EXTRAS=db,obs` and
   `INSTALL_TORCH=0`, no RAG), `ui-3d` (Nginx reverse proxy, the only
   published port, bound to 127.0.0.1:8080), `ai-copilot` (Ollama),
   `modbus-sim` and `gateway` (both from `edge/gateway-rs`).
3. Networks implement zones of `config/design/network.yml`: `net-ot`
   (internal, Z-OT-SCADA bench collapse), `net-dmz` (internal, Z-DMZ),
   `net-ai` (internal, a DMZ segment for the model runtime) and `net-ui`
   (conduit C-06 toward the operator browser). A service that joins two
   networks is a conduit: `sim-engine` (net-ot to net-dmz) is C-05 and
   `ui-3d` (net-dmz to net-ui) is C-06. The test checks each id against
   the network model.
4. **D24 (a):** the OT bridge is the existing `gateway-rs`, no MQTT
   broker. `modbus-sim` gained an optional bind-host argument (default
   stays 127.0.0.1) so it can listen on the internal network.
   **D24 (b)**, Mosquitto with read-only northbound MQTT (Unified
   Namespace style), is deferred to K2.
5. **D25 (a):** the backend reaches the model runtime through its
   existing `LM_STUDIO_URL` setting (OpenAI-compatible `/v1/models` and
   `/v1/chat/completions`), with no refactor of `main.py`. Default:
   Ollama container in `net-ai` (internal) with `gemma4:e2b`, the Gemma 4
   E2B model that the workstation already runs in LM Studio, CPU only on
   the G14. Optional profile: LM Studio on the host, reached through one
   extra non-internal network joined only by `sim-engine`; this is a
   documented isolation exception. ADR-006 is unchanged: the AI reads and
   drafts, never operates. **D25 (b)**, the copilot logic as its own
   service with read-only API access, is deferred to K1c.
6. **D26 (a):** development runtime on the workstation is Podman Desktop
   (Podman machine on WSL2) with Quadlets.
7. Hardening by default: `read_only`, `cap_drop: ALL`,
   `no-new-privileges`, pinned image tags (never `latest`). Exceptions,
   each written next to the service: `tsdb` adds CHOWN, DAC_OVERRIDE,
   FOWNER, SETGID and SETUID so the PostgreSQL entrypoint can initialise
   the volume; `ai-copilot` runs as the image's root user, which rootless
   Podman maps to the unprivileged host user. Writable paths are tmpfs
   (`/tmp`, logs, uploads) or named volumes (database, agent audit log,
   model store).
8. The database password never travels in the environment: compose
   reads `secrets/pg_password` (gitignored, created by `setup-host.sh`),
   quadlets use the Podman secret `dc-twin-pg-password`. Both mount it at
   `/run/secrets/pg_password`; the backend reads it through the new
   `PG_PASSWORD_FILE` variable.
9. **K1b stream:** `WS /ws/telemetry` sends one frame every 500 ms. The
   plant block is a real read of the device controller (the same object
   as `GET /api/devices`, which advances lazily to the current clock).
   Kalman channels come from the newest live Hermes tick; the simulator
   ticks every 5 s, so the frame carries `sim_tick_age_ms` and re-sends
   `channels` only when the tick changes. When no Hermes client is
   connected the stream ticks the pipeline itself on the same 5 s
   cadence, never faster. No hot-aisle field (not modelled) and no
   representative fallback: when the live tap is unavailable the frame
   says so. `GET /api/v1/health` is a versioned alias of `/api/health`
   with the same DC-EPMS-071 public payload.

## Consequences

- Positive: the zone model is now enforced by the container runtime,
  not only drawn; O2 can record the drill from a reproducible headless
  simulator; the root image finally carries the tracked runtime data
  (DC-EPMS-096).
- Negative: two descriptions (compose and quadlets) must stay equal; the
  parity test is the guard. The Ollama model is about 7 GB and runs on
  CPU on the G14, so answers are slow.
- Not verified in this ADR: the stack has not been started on the
  workstation; GPU passthrough of Podman on WSL2; reaching Windows LM
  Studio from the Podman machine; image pulls (the build sandbox has no
  registry access). The first run on the G14 closes these.

## References (checked for this ADR, 2026-12-07)

- Docker Hub tag listings: `timescale/timescaledb` (2.31.0-pg16),
  `ollama/ollama` (0.40.19), `nginxinc/nginx-unprivileged`
  (1.30.6-alpine3.24), `rust` (1.99.1-slim-bookworm), `debian`
  (bookworm-20261123-slim).
- Ollama documentation: OpenAI compatibility (`/v1/models`,
  `/v1/chat/completions` with tools) and FAQ (`OLLAMA_HOST`).
- Ollama library: `gemma4` (tools capability, e2b tag); `gemma3` shows no
  tools capability, which is why it was not chosen.

## Addendum 1 (2026-12-08): first run on the workstation, K1d

The first start on the G14 (Podman 6.0.2 machine on WSL2, quadlet mode)
found three defects and one environment limit. Fixed in K1d:

1. **DC-EPMS-099, environment limit:** the WSL2 Podman machine does not
   delegate the `pids` cgroup controller to the rootless user. Every
   container, even `/bin/true` with no options, failed with exit 126
   (`crun: controller pids is not available`). Decision: `setup-host.sh`
   runs one probe container and, only on that exact error, writes
   `pids_limit = 0` to the user `containers.conf`. An existing file is
   never edited. Hosts that delegate the controller keep the limit, so
   the edge node of K2 is not affected.
2. **DC-EPMS-100, defect:** the `sim-engine` tmpfs mounts were root 755
   while the backend runs as UID 10001; it died on its log file and
   systemd restarted it 72 times. Quadlets now mount `:U` (tested on the
   workstation: owner `epms`, mode 755; `uid=` is rejected by this
   Podman). Compose uses mode 1777 on the two tmpfs, and the image
   creates the volume path as `epms` so an empty volume is copied up
   with that owner.
3. **DC-EPMS-098, defect:** `healthcheck.sh` printed a false `[OK]` for
   the tsdb ports of a container that did not exist, accepted a missing
   `ai-copilot` in the Ollama profile, and aborted when a container
   vanished during the run. Fixed, with behaviour tests against a stub
   `podman`; it also reports systemd restart counters.
4. The workstation runs quadlets: the Podman machine has no compose
   provider inside it.

Measured on the workstation: before the model loaded, the stack used about 0.9 GiB of the 7.5 GiB
the machine sees; `gemma4:e2b` is 4.6 GB on disk; the copilot answered
through Ollama with a `query_unified_graph` tool call.

## Addendum 2 (2026-12-08): the old Docker stack is retired (K1e)

With the twin running on the workstation, the root `docker-compose.yml`
(TimescaleDB `latest-pg16` published on 5432 and the backend on 8080,
both on non-internal networks) is removed from the repository. The
containers `epms-backend` and `epms-db` are retired on the workstation
with a separate operator script that dumps the database first and keeps
the Docker volumes unless told otherwise. The native loop
(`python backend\main.py`, `scripts/start.ps1`) now runs in no-database
mode; the full stack with TimescaleDB is the twin. `CLAUDE.md` follows,
including the commit rule (hooks always, never `--no-verify`).
