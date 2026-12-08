"""
telemetry_ws.py - K1b: WS /ws/telemetry, the 500 ms twin telemetry stream.

The container ``sim-engine`` (deploy/dc-twin-infra) exposes this stream
to the 3D presentation layer and, in O2, to the USD recorder. Every
frame carries values that already exist in the in-process simulator.
Nothing here generates numbers (project rule 8.3).

Sources
-------
  plant     ``DeviceController.snapshot_all()`` (the same object behind
            GET /api/devices). The plant model advances lazily to the
            current clock on every read, so each 500 ms frame is a real
            read of the plant, not an interpolation.
  channels  the newest LIVE Kalman tick from the Hermes tap
            (``hermes.live_tick``). The Kalman pipeline runs on a 5 s
            cadence (``hermes.HERMES_TICK_SECONDS``). When Hermes is not
            running, this module computes the tick itself on that same
            cadence, never faster, so the simulator is not advanced twice.

Freshness
---------
  ``sim_tick_age_ms`` is the age of the Kalman tick the frame refers to.
  The simulator advances more slowly (5 s) than this stream (500 ms), so
  the age grows between ticks and resets when a new tick lands. A frame
  re-sends ``channels`` only when the tick changed (``channels`` is null
  otherwise); the plant block and new plant events travel every frame.

What is deliberately absent
---------------------------
  * No hot-aisle field: the simulator does not model the hot aisle.
  * No representative fallback: when the live tap is unavailable the
    frame says ``channels_status: "unavailable"`` and carries null.

Authentication: the route is not on the session-gate allow-list, so a
public (gated) deployment requires a session, like /api/hermes.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend import hermes

log = logging.getLogger(__name__)

router = APIRouter()

ROUTE = "/ws/telemetry"
SCHEMA = "dc_twin_telemetry"
SCHEMA_VERSION = 1

# Frame period. Module-level so tests can shrink it.
FRAME_PERIOD_S = 0.5

# A tap older than this many Kalman periods means nobody is ticking the
# pipeline (no Hermes client), so this module ticks it itself.
STALE_TICK_FACTOR = 1.5

# Plant events already sent on one connection (dedupe window).
_EVENT_MEMORY = 256

PATH_KEYS = (
    "path",
    "source",
    "utility_ok",
    "incomer_live",
    "bus_energized",
    "on_battery",
    "load_feed",
    "load_lost",
    "battery_soc_pct",
    "battery_runtime_min",
    "it_load_kw",
    "it_design_kw",
    "demand_kw",
    "ups_in_service",
    "ups_total",
    "ups_n_plus_1_ok",
    "gen_available",
    "gen_total",
    "gen_on_bus_kw",
    "gen_n_plus_1_ok",
)

DEVICE_KEYS = (
    "id",
    "kind",
    "path",
    "state",
    "status",
    "fault",
    "authority",
    "quality",
    "readings",
)

# One lock per event loop: TestClient and uvicorn reloads create new
# loops, and an asyncio.Lock must not be shared across loops.
_tick_locks: dict[int, asyncio.Lock] = {}


def _tick_lock() -> asyncio.Lock:
    key = id(asyncio.get_running_loop())
    lock = _tick_locks.get(key)
    if lock is None:
        if len(_tick_locks) > 8:
            _tick_locks.clear()
        lock = _tick_locks[key] = asyncio.Lock()
    return lock


def compact_path(summary: dict[str, Any]) -> dict[str, Any]:
    """Keep the scalar per-path facts a 3D client draws from."""
    return {k: summary[k] for k in PATH_KEYS if k in summary}


def compact_device(dev: dict[str, Any]) -> dict[str, Any]:
    """Device state and readings, without commands or vendor text."""
    return {k: dev[k] for k in DEVICE_KEYS if k in dev}


def _event_key(event: dict[str, Any]) -> tuple:
    return (
        event.get("ts"),
        event.get("event"),
        event.get("device_id"),
        event.get("actor"),
    )


async def ensure_fresh_tick() -> None:
    """Tick the Kalman pipeline only when nobody else did recently.

    Serialized by a lock so concurrent connections do not double-tick.
    A failure leaves the tap as it was; the frame then reports the age
    (or ``unavailable``), never a substitute value.
    """
    async with _tick_lock():
        _seq, mono, _payload = hermes.live_tick()
        limit = hermes.HERMES_TICK_SECONDS * STALE_TICK_FACTOR
        if mono is not None and time.monotonic() - mono < limit:
            return
        try:
            payload = hermes._real_telemetry_frame()
        except Exception as exc:
            log.debug("[ws/telemetry] live tap unavailable: %s", exc)
            return
        hermes.record_live_tick(payload)


def plant_block(getter: Callable[[], Any] | None) -> tuple[str, dict[str, Any] | None, list]:
    """(status, compact plant, events newest-last) from the device controller."""
    if getter is None:
        return "unavailable", None, []
    try:
        ctl = getter()
        if ctl is None:
            return "unavailable", None, []
        snap = ctl.snapshot_all()
    except Exception as exc:
        log.debug("[ws/telemetry] plant unavailable: %s", exc)
        return "unavailable", None, []
    plant = {
        "notice": snap.get("notice"),
        "paths": [compact_path(p) for p in snap.get("paths", [])],
        "devices": [compact_device(d) for d in snap.get("devices", [])],
        "building_d": snap.get("building_d"),
    }
    # snapshot_all lists events newest-first; the stream sends oldest-first.
    events = list(reversed(snap.get("events", [])))
    return "live", plant, events


class FrameBuilder:
    """Per-connection frame state: sequence, last tick sent, events sent."""

    def __init__(self, getter: Callable[[], Any] | None) -> None:
        self.getter = getter
        self.seq = 0
        self.last_tick_sent: int | None = None
        self._seen: deque = deque(maxlen=_EVENT_MEMORY)
        self._seen_set: set = set()

    def _new_events(self, events: list) -> list:
        fresh = []
        for ev in events:
            key = _event_key(ev)
            if key in self._seen_set:
                continue
            if len(self._seen) == self._seen.maxlen:
                self._seen_set.discard(self._seen[0])
            self._seen.append(key)
            self._seen_set.add(key)
            fresh.append(ev)
        return fresh

    def build(self) -> dict[str, Any]:
        self.seq += 1
        tick_seq, tick_mono, payload = hermes.live_tick()
        live = payload is not None and tick_mono is not None
        age_ms = (
            int((time.monotonic() - tick_mono) * 1000) if tick_mono is not None and live else None
        )
        send_channels = live and tick_seq != self.last_tick_sent
        if send_channels:
            self.last_tick_sent = tick_seq
        plant_status, plant, events = plant_block(self.getter)
        return {
            "schema": SCHEMA,
            "schema_version": SCHEMA_VERSION,
            "seq": self.seq,
            "ts": time.time(),
            "period_ms": int(FRAME_PERIOD_S * 1000),
            "quality": "simulated",
            "source": "in_process_simulator",
            "sim_tick_seq": tick_seq if live else None,
            "sim_tick_period_ms": int(hermes.HERMES_TICK_SECONDS * 1000),
            "sim_tick_age_ms": age_ms,
            "channels_status": "live" if live else "unavailable",
            "channels": payload["channels"] if send_channels and payload else None,
            "anomaly_count_60min": payload.get("anomaly_count_60min") if live and payload else None,
            "plant_status": plant_status,
            "plant": plant,
            "events": self._new_events(events),
        }


@router.websocket(ROUTE)
async def telemetry_stream(websocket: WebSocket) -> None:
    """Push one frame every FRAME_PERIOD_S until the client leaves."""
    await websocket.accept()
    getter = getattr(websocket.app.state, "device_controller_getter", None)
    builder = FrameBuilder(getter)

    async def _sender() -> None:
        while True:
            await ensure_fresh_tick()
            await websocket.send_json(builder.build())
            await asyncio.sleep(FRAME_PERIOD_S)

    sender = asyncio.create_task(_sender())
    try:
        # No inbound data is expected; receive() is the disconnect probe.
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        log.debug("[ws/telemetry] stream ended: %s", exc)
    finally:
        sender.cancel()
        with contextlib.suppress(BaseException):
            await sender
