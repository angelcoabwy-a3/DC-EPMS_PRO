#!/usr/bin/env bash
# DC-EPMS PRO - K1 twin health check (Podman rootless).
#
#   ./scripts/healthcheck.sh              full check of a running stack
#   ./scripts/healthcheck.sh --preflight  port check only (before "up")
#
# Exit code 0 when every check passes, 1 when any check fails. Warnings
# never fail the run. Each line starts with [OK], [WARN] or [FAIL].
#
# Port conflict (section 13 of the project instructions): the old Docker
# stack publishes epms-backend on 8080 and epms-db on 5432. K1 publishes
# only ui-3d on 127.0.0.1:8080 and no database port. Docker Desktop and
# the Podman machine live in different WSL distributions, so this script
# cannot always list Docker containers. It therefore probes the port:
# if 8080 answers but not with the ui-3d liveness reply, something else
# owns it.
#
# DC-EPMS-098 (K1 bring-up 2026-12-08): a container that disappears in the
# middle of the run (crash loop) is a [FAIL], never an abort; checks that
# need a container report [FAIL] when it is missing instead of a false
# [OK]; a missing ai-copilot is a [FAIL] unless the lmstudio-host profile
# is installed; systemd restart counters expose crash loops.

set -euo pipefail

UI_URL="${DC_TWIN_UI_URL:-http://127.0.0.1:8080}"
CONTAINERS=(dc-twin-tsdb dc-twin-sim-engine dc-twin-ui-3d dc-twin-ai-copilot dc-twin-modbus-sim dc-twin-gateway)
INTERNAL_NETWORKS=(dc-twin-net-ot dc-twin-net-dmz dc-twin-net-ai)
FAILURES=0
PREFLIGHT=0

usage() {
    sed -n '2,8p' "$0"
}

ok() { printf '[OK]   %s\n' "$*"; }
warn() { printf '[WARN] %s\n' "$*"; }
fail() {
    printf '[FAIL] %s\n' "$*"
    FAILURES=$((FAILURES + 1))
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --preflight) PREFLIGHT=1 ;;
        -h | --help)
            usage
            exit 0
            ;;
        *)
            printf 'unknown option: %s\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
    shift
done

have() { command -v "$1" >/dev/null 2>&1; }

# podman inspect, quiet: Podman warns on stderr about tmpfs mounts, and a
# container can vanish between two calls. Prints "missing" in that case.
inspect() {
    podman inspect --format "$1" "$2" 2>/dev/null || printf 'missing'
}

exists() {
    podman container exists "$1" 2>/dev/null
}

lmstudio_profile() {
    podman network exists dc-twin-net-host-llm 2>/dev/null
}

http_body() {
    # Prints the body, or nothing when the port does not answer.
    curl --silent --max-time 4 "$1" 2>/dev/null || true
}

http_code() {
    curl --silent --output /dev/null --write-out '%{http_code}' --max-time 6 "$1" 2>/dev/null || true
}

check_ports() {
    if have docker; then
        local running
        running="$(docker ps --format '{{.Names}}' 2>/dev/null || true)"
        for name in epms-backend epms-db; do
            if printf '%s\n' "$running" | grep -qx "$name"; then
                fail "Docker container $name is running (ports 8080 / 5432). Stop it first: docker stop epms-backend epms-db"
            fi
        done
    else
        warn "docker CLI not visible here; probing port 8080 instead"
    fi
    local ui_running=0
    if have podman && exists dc-twin-ui-3d; then
        if [ "$(inspect '{{.State.Running}}' dc-twin-ui-3d)" = "true" ]; then
            ui_running=1
        fi
    fi
    local body
    body="$(http_body "$UI_URL/nginx-health")"
    if [ -z "$body" ] && [ "$(http_code "$UI_URL/")" = "000" ]; then
        if [ "$ui_running" -eq 1 ]; then
            fail "ui-3d is running but $UI_URL does not answer"
        else
            ok "port 8080 is free"
        fi
    elif [ "$body" = "ok" ]; then
        ok "port 8080 belongs to ui-3d"
    else
        fail "port 8080 answers but not as ui-3d (old epms-backend?). Stop the Docker stack: docker stop epms-backend epms-db"
    fi
}

check_containers() {
    local name state health
    for name in "${CONTAINERS[@]}"; do
        if ! exists "$name"; then
            if [ "$name" = "dc-twin-ai-copilot" ] && lmstudio_profile; then
                warn "$name not present (lmstudio-host profile installed)"
            else
                fail "$name does not exist"
            fi
            continue
        fi
        state="$(inspect '{{.State.Status}}' "$name")"
        health="$(inspect '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$name")"
        if [ "$state" = "missing" ] || [ "$health" = "missing" ]; then
            fail "$name disappeared during the check (crash loop?)"
        elif [ "$state" != "running" ]; then
            fail "$name is $state"
        elif [ "$health" = "healthy" ] || [ "$health" = "none" ]; then
            ok "$name running (health: $health)"
        elif [ "$health" = "starting" ]; then
            warn "$name running, health check still starting"
        else
            fail "$name running but health is $health"
        fi
    done
}

check_hardening() {
    local name ro
    for name in "${CONTAINERS[@]}"; do
        exists "$name" || continue
        ro="$(inspect '{{.HostConfig.ReadonlyRootfs}}' "$name")"
        if [ "$ro" = "true" ]; then
            ok "$name root file system is read-only"
        elif [ "$ro" = "missing" ]; then
            fail "$name disappeared during the check (crash loop?)"
        else
            fail "$name root file system is writable"
        fi
    done
}

check_restarts() {
    have systemctl || return 0
    local name count
    for name in "${CONTAINERS[@]}"; do
        count="$(systemctl --user show "$name.service" -p NRestarts --value 2>/dev/null || true)"
        case "$count" in
            '' | 0) ;;
            *[!0-9]*) ;;
            *) warn "$name.service restarted $count time(s); check: journalctl --user -u $name.service" ;;
        esac
    done
}

check_networks() {
    local net internal
    for net in "${INTERNAL_NETWORKS[@]}"; do
        if ! podman network exists "$net" 2>/dev/null; then
            fail "network $net does not exist"
            continue
        fi
        internal="$(podman network inspect --format '{{.Internal}}' "$net")"
        if [ "$internal" = "true" ]; then
            ok "network $net is internal"
        else
            fail "network $net is NOT internal"
        fi
    done
    local ports
    if ! exists dc-twin-tsdb; then
        fail "tsdb port check skipped: dc-twin-tsdb does not exist"
        return
    fi
    ports="$(podman port dc-twin-tsdb 2>/dev/null || true)"
    if [ -z "$ports" ]; then
        ok "tsdb publishes no ports"
    else
        fail "tsdb publishes ports: $ports"
    fi
}

check_http() {
    local code body
    code="$(http_code "$UI_URL/api/v1/health")"
    if [ "$code" = "200" ]; then
        ok "GET /api/v1/health through ui-3d answers 200"
    else
        fail "GET /api/v1/health through ui-3d answers ${code:-nothing}"
    fi
    body="$(http_body "$UI_URL/api/v1/health")"
    case "$body" in
        *'"gemma":{"status":"up"'*)
            ok "AI runtime reachable (gemma probe up)"
            ;;
        *)
            warn "AI runtime probe is not up (model not pulled yet, or LM Studio not reachable)"
            ;;
    esac
}

if ! have curl; then
    printf '[FAIL] curl is required\n'
    exit 1
fi

check_ports
if [ "$PREFLIGHT" -eq 0 ]; then
    if ! have podman; then
        printf '[FAIL] podman is required\n'
        exit 1
    fi
    check_containers
    check_restarts
    check_hardening
    check_networks
    check_http
fi

if [ "$FAILURES" -gt 0 ]; then
    printf '%s check(s) failed\n' "$FAILURES"
    exit 1
fi
printf 'all checks passed\n'
