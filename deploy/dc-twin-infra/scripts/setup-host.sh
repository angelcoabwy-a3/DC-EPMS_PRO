#!/usr/bin/env bash
# DC-EPMS PRO - K1 host setup for the digital-twin containers (Podman rootless).
#
#   ./scripts/setup-host.sh [--mode compose|quadlet] [--ai ollama|lmstudio-host]
#                           [--model TAG] [--skip-build] [--skip-model] [--dry-run]
#
#   --mode compose   (default) build images, write secrets/pg_password, pull the
#                    model; then start with: podman compose up -d
#   --mode quadlet   same, but the password becomes the Podman secret
#                    dc-twin-pg-password and the quadlets are installed in
#                    ~/.config/containers/systemd (systemctl --user)
#   --ai ollama      (default) Ollama container in the internal net-ai
#   --ai lmstudio-host  LM Studio on the host (documented isolation exception)
#   --model TAG      Ollama model to pull (default gemma4:e2b)
#   --dry-run        print every command instead of running it
#
# Run it where podman runs: on the G14 inside the Podman machine
# ("podman machine ssh", the repo is under /mnt/c/...), or on any Linux
# host with rootless Podman. The Ollama model pull is the only step that
# needs internet; net-ai itself has no route out.
#
# On the G14 use --mode quadlet: the Podman machine has no compose
# provider inside it (K1 bring-up, 2026-12-08).
#
# cgroups probe (DC-EPMS-099): a rootless Podman machine on WSL2 does not
# delegate the "pids" cgroup controller, and every container then fails
# with exit 126 because Podman sets a default pids limit. The script runs
# one probe container; only when it fails with that exact error does it
# write "pids_limit = 0" to the user containers.conf. An existing
# containers.conf without that line is never edited: the script stops
# and says what to add. Hosts that delegate the controller keep the limit.

set -euo pipefail

IMAGE_TAG="0.21.1"
OLLAMA_IMAGE="docker.io/ollama/ollama:0.40.19"
SECRET_NAME="dc-twin-pg-password"
OLLAMA_VOLUME="dc-twin-ollama"
PROBE_IMAGE="localhost/dc-twin-modbus-sim:$IMAGE_TAG"
# The backticks are part of the crun message, not a command substitution.
# shellcheck disable=SC2016
PIDS_ERROR='controller `pids` is not available'

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INFRA_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$INFRA_DIR/../.." && pwd)"

MODE="compose"
AI="ollama"
MODEL="gemma4:e2b"
SKIP_BUILD=0
SKIP_MODEL=0
DRY_RUN=0

usage() {
    sed -n '2,22p' "$0"
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --mode)
            MODE="${2:-}"
            shift
            ;;
        --ai)
            AI="${2:-}"
            shift
            ;;
        --model)
            MODEL="${2:-}"
            shift
            ;;
        --skip-build) SKIP_BUILD=1 ;;
        --skip-model) SKIP_MODEL=1 ;;
        --dry-run) DRY_RUN=1 ;;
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

case "$MODE" in compose | quadlet) ;; *)
    printf 'invalid --mode: %s\n' "$MODE" >&2
    exit 2
    ;;
esac
case "$AI" in ollama | lmstudio-host) ;; *)
    printf 'invalid --ai: %s\n' "$AI" >&2
    exit 2
    ;;
esac
if [ -z "$MODEL" ]; then
    printf -- '--model needs a value\n' >&2
    exit 2
fi

step() { printf '\n== %s\n' "$*"; }

run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '+ %s\n' "$*"
    else
        "$@"
    fi
}

new_password() {
    # 32 alphanumeric characters from the kernel CSPRNG.
    local pw=""
    while [ "${#pw}" -lt 32 ]; do
        pw="$pw$(head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9')"
    done
    printf '%s' "${pw:0:32}"
}

check_podman() {
    step "podman"
    if ! command -v podman >/dev/null 2>&1; then
        if [ "$DRY_RUN" -eq 1 ]; then
            printf 'podman not found (dry run continues)\n'
            return
        fi
        printf '[FAIL] podman not found. Install Podman Desktop (D26) first.\n' >&2
        exit 1
    fi
    if [ "$DRY_RUN" -eq 0 ]; then
        local rootless
        rootless="$(podman info --format '{{.Host.Security.Rootless}}')"
        if [ "$rootless" != "true" ]; then
            printf '[FAIL] podman is not rootless. K1 runs rootless only.\n' >&2
            exit 1
        fi
    fi
    printf '[OK] podman rootless\n'
}

build_images() {
    step "build images (tag $IMAGE_TAG)"
    run podman build -f "$REPO_ROOT/Dockerfile" --target runtime \
        --build-arg EXTRAS=db,obs --build-arg INSTALL_TORCH=0 \
        -t "localhost/dc-twin-sim-engine:$IMAGE_TAG" "$REPO_ROOT"
    run podman build -f "$INFRA_DIR/containers/ui-3d/Containerfile" \
        -t "localhost/dc-twin-ui-3d:$IMAGE_TAG" "$INFRA_DIR/containers/ui-3d"
    run podman build -f "$INFRA_DIR/containers/gateway/Containerfile" --target gateway \
        -t "localhost/dc-twin-gateway:$IMAGE_TAG" "$REPO_ROOT"
    run podman build -f "$INFRA_DIR/containers/gateway/Containerfile" --target modbus-sim \
        -t "localhost/dc-twin-modbus-sim:$IMAGE_TAG" "$REPO_ROOT"
}

containers_conf() {
    printf '%s/containers/containers.conf' "${XDG_CONFIG_HOME:-$HOME/.config}"
}

probe_runtime() {
    # Prints the probe's stderr; returns its exit code.
    { podman run --rm --entrypoint /bin/true "$PROBE_IMAGE" >/dev/null; } 2>&1
}

ensure_cgroups() {
    step "cgroups probe (DC-EPMS-099)"
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '+ podman run --rm --entrypoint /bin/true %s (probe)\n' "$PROBE_IMAGE"
        printf '+ only if it fails with "%s": write pids_limit = 0 to %s\n' "$PIDS_ERROR" "$(containers_conf)"
        return
    fi
    if ! podman image exists "$PROBE_IMAGE" 2>/dev/null; then
        printf '[WARN] %s not built yet; cgroups probe skipped\n' "$PROBE_IMAGE"
        return
    fi
    local err conf
    conf="$(containers_conf)"
    if err="$(probe_runtime)"; then
        if [ -f "$conf" ] && grep -Eq '^[[:space:]]*pids_limit[[:space:]]*=[[:space:]]*0[[:space:]]*$' "$conf"; then
            printf '[OK] containers start (pids_limit = 0 already set in %s)\n' "$conf"
        else
            printf '[OK] containers start with the default pids limit\n'
        fi
        return
    fi
    case "$err" in
        *"$PIDS_ERROR"*) ;;
        *)
            printf '[FAIL] probe container failed:\n%s\n' "$err" >&2
            exit 1
            ;;
    esac
    if [ -f "$conf" ]; then
        if grep -Eq '^[[:space:]]*pids_limit[[:space:]]*=[[:space:]]*0[[:space:]]*$' "$conf"; then
            printf '[FAIL] %s already sets pids_limit = 0 but the probe still fails:\n%s\n' "$conf" "$err" >&2
        else
            printf '[FAIL] the pids cgroup controller is not delegated (WSL2 Podman machine).\n' >&2
            printf '       %s exists, so it is not edited automatically.\n' "$conf" >&2
            printf '       Add these two lines under [containers] (or merge with that section) and rerun:\n' >&2
            printf '         [containers]\n         pids_limit = 0\n' >&2
        fi
        exit 1
    fi
    mkdir -p "$(dirname "$conf")"
    {
        printf '# Written by DC-EPMS PRO setup-host.sh (DC-EPMS-099).\n'
        printf '# This host does not delegate the pids cgroup controller to the\n'
        printf '# rootless user (Podman machine on WSL2), so the default pids limit\n'
        printf '# makes every container fail with exit 126. Remove this file on a\n'
        printf '# host that delegates the controller.\n'
        printf '[containers]\n'
        printf 'pids_limit = 0\n'
    } >"$conf"
    printf '[WARN] wrote %s (pids_limit = 0): pids cgroup controller not delegated here\n' "$conf"
    if err="$(probe_runtime)"; then
        printf '[OK] probe container starts with pids_limit = 0\n'
    else
        printf '[FAIL] probe still fails after pids_limit = 0:\n%s\n' "$err" >&2
        exit 1
    fi
}

ensure_secret() {
    step "database password"
    if [ "$MODE" = "compose" ]; then
        local file="$INFRA_DIR/secrets/pg_password"
        if [ -s "$file" ]; then
            printf '[OK] %s exists (kept)\n' "$file"
            return
        fi
        if [ "$DRY_RUN" -eq 1 ]; then
            printf '+ write a new 32-character password to %s (mode 600)\n' "$file"
            return
        fi
        (
            umask 077
            mkdir -p "$INFRA_DIR/secrets"
            new_password >"$file"
        )
        printf '[OK] wrote %s (gitignored)\n' "$file"
    else
        if [ "$DRY_RUN" -eq 0 ] && podman secret exists "$SECRET_NAME" 2>/dev/null; then
            printf '[OK] podman secret %s exists (kept)\n' "$SECRET_NAME"
            return
        fi
        if [ "$DRY_RUN" -eq 1 ]; then
            printf '+ podman secret create %s - (new 32-character password on stdin)\n' "$SECRET_NAME"
            return
        fi
        new_password | podman secret create "$SECRET_NAME" - >/dev/null
        printf '[OK] created podman secret %s\n' "$SECRET_NAME"
    fi
    if [ "$DRY_RUN" -eq 0 ] && podman volume exists dc-twin-tsdb-data 2>/dev/null; then
        printf '[WARN] dc-twin-tsdb-data already exists and was created with the old password.\n'
        printf '       Remove it (podman volume rm dc-twin-tsdb-data) or restore the old secret.\n'
    fi
}

pull_model() {
    step "Ollama model $MODEL (needs internet once; net-ai has no route out)"
    local tmp="dc-twin-ollama-pull"
    if [ "$DRY_RUN" -eq 0 ] && ! podman volume exists "$OLLAMA_VOLUME" 2>/dev/null; then
        podman volume create "$OLLAMA_VOLUME" >/dev/null
    elif [ "$DRY_RUN" -eq 1 ]; then
        printf '+ podman volume create %s (if missing)\n' "$OLLAMA_VOLUME"
    fi
    run podman run -d --replace --name "$tmp" -v "$OLLAMA_VOLUME:/root/.ollama" "$OLLAMA_IMAGE"
    if [ "$DRY_RUN" -eq 0 ]; then
        local tries=0
        until podman exec "$tmp" ollama list >/dev/null 2>&1; do
            tries=$((tries + 1))
            if [ "$tries" -ge 30 ]; then
                podman rm -f "$tmp" >/dev/null
                printf '[FAIL] the temporary Ollama server did not start\n' >&2
                exit 1
            fi
            sleep 1
        done
    fi
    if ! run podman exec "$tmp" ollama pull "$MODEL"; then
        podman rm -f "$tmp" >/dev/null
        printf '[FAIL] ollama pull %s failed\n' "$MODEL" >&2
        exit 1
    fi
    run podman rm -f "$tmp"
}

install_quadlets() {
    step "install quadlets (profile: $AI)"
    local dest="${XDG_CONFIG_HOME:-$HOME/.config}/containers/systemd"
    run mkdir -p "$dest"
    local f base
    for f in "$INFRA_DIR"/quadlets/*.network "$INFRA_DIR"/quadlets/*.volume "$INFRA_DIR"/quadlets/*.container; do
        base="$(basename "$f")"
        if [ "$AI" = "lmstudio-host" ]; then
            case "$base" in dc-twin-ai-copilot.container | dc-twin-sim-engine.container) continue ;; esac
        fi
        run cp "$f" "$dest/$base"
    done
    if [ "$AI" = "lmstudio-host" ]; then
        run rm -f "$dest/dc-twin-ai-copilot.container"
        for f in "$INFRA_DIR"/quadlets/profiles/lmstudio-host/*; do
            run cp "$f" "$dest/$(basename "$f")"
        done
    else
        run rm -f "$dest/dc-twin-net-host-llm.network"
    fi
    run systemctl --user daemon-reload
}

next_steps() {
    step "next"
    if [ "$MODE" = "compose" ]; then
        if [ "$AI" = "lmstudio-host" ]; then
            printf 'cd %s && podman compose -f compose.yaml -f compose.lmstudio-host.yaml up -d\n' "$INFRA_DIR"
        else
            printf 'cd %s && podman compose up -d\n' "$INFRA_DIR"
        fi
    else
        # restart (not start) so a rerun applies changed quadlets to a
        # running stack; reset-failed clears systemd's start-rate limit.
        printf 'systemctl --user reset-failed\n'
        printf 'systemctl --user restart dc-twin-tsdb.service dc-twin-sim-engine.service dc-twin-modbus-sim.service dc-twin-ui-3d.service dc-twin-gateway.service'
        if [ "$AI" = "ollama" ]; then
            printf ' dc-twin-ai-copilot.service'
        fi
        printf '\n'
    fi
    printf '%s/scripts/healthcheck.sh\n' "$INFRA_DIR"
}

printf 'DC-EPMS PRO K1 setup: mode=%s ai=%s model=%s dry_run=%s\n' "$MODE" "$AI" "$MODEL" "$DRY_RUN"
check_podman
step "port preflight"
if [ "$DRY_RUN" -eq 1 ]; then
    printf '+ %s/scripts/healthcheck.sh --preflight\n' "$INFRA_DIR"
else
    "$INFRA_DIR/scripts/healthcheck.sh" --preflight
fi
if [ "$SKIP_BUILD" -eq 0 ]; then
    build_images
fi
ensure_cgroups
ensure_secret
if [ "$AI" = "ollama" ] && [ "$SKIP_MODEL" -eq 0 ]; then
    pull_model
fi
if [ "$MODE" = "quadlet" ]; then
    install_quadlets
fi
next_steps
