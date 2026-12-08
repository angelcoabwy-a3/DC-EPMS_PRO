"""K1b: WS /ws/telemetry and GET /api/v1/health (ADR-028).

The stream must relay only what the in-process simulator already holds
(project rule 8.3): plant reads from the device controller, Kalman
channels from the live Hermes tap, an honest tick age, and nothing at
all when the tap is down. The versioned health alias must answer the
same DC-EPMS-071 payload as /api/health.
"""

from __future__ import annotations

import json
import pathlib
import sys
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Same import path as tests/test_smoke.py ("import main"): a second
# import under the name backend.main would register the Prometheus
# collectors twice.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "backend"))

from backend import hermes, telemetry_ws
from backend.auth.session_gate import is_public_path

FAKE_CHANNELS = {"utility_feed_a:utility_voltage_kv": {"max_z": 0.0, "is_anomalous": False}}


def _live_payload() -> dict:
    return {
        "schema": "channel_innovations",
        "channels": dict(FAKE_CHANNELS),
        "anomaly_count_60min": 0,
        "ts": time.time(),
    }


class _FakeController:
    def __init__(self) -> None:
        self.reads = 0
        self.events: list[dict] = []

    def snapshot_all(self) -> dict:
        self.reads += 1
        return {
            "notice": "SIMULATION",
            "quality": "simulated",
            "paths": [
                {
                    "path": "a",
                    "source": "UTILITY",
                    "it_load_kw": 8380.0,
                    "ups_system": {"big": True},
                },
                {"path": "b", "source": "UTILITY", "it_load_kw": 8380.0},
            ],
            "devices": [
                {
                    "id": "ups_a_01",
                    "kind": "ups",
                    "path": "a",
                    "state": "DOUBLE_CONVERSION",
                    "status": "normal",
                    "fault": None,
                    "authority": "AUTO",
                    "quality": "simulated",
                    "readings": [{"label": "Output load", "value": 1048.0, "unit": "kW"}],
                    "commands": [{"command": "TRANSFER_TO_BYPASS"}],
                    "vendor": "Vertiv",
                }
            ],
            "building_d": None,
            "events": list(reversed(self.events)),
        }


@pytest.fixture(autouse=True)
def _clean_tap():
    hermes.reset_live_tap()
    telemetry_ws._tick_locks.clear()
    yield
    hermes.reset_live_tap()


@pytest.fixture
def fast(monkeypatch) -> float:
    """Shrink the frame period so a test reads several frames quickly."""
    monkeypatch.setattr(telemetry_ws, "FRAME_PERIOD_S", 0.02)
    return 0.02


def _app(controller: _FakeController | None) -> FastAPI:
    app = FastAPI()
    app.include_router(telemetry_ws.router)
    app.state.device_controller_getter = (lambda: controller) if controller else None
    return app


def _frames(app: FastAPI, n: int) -> list[dict]:
    with TestClient(app) as client, client.websocket_connect("/ws/telemetry") as ws:
        return [ws.receive_json() for _ in range(n)]


# ── tap ─────────────────────────────────────────────────────────────────
class TestLiveTap:
    def test_records_only_live_payloads(self):
        with pytest.raises(ValueError, match="only live channel_innovations"):
            hermes.record_live_tick({"schema": "legacy_kpi", "latest": {}})
        assert hermes.live_tick() == (0, None, None)
        seq = hermes.record_live_tick(_live_payload())
        got_seq, mono, payload = hermes.live_tick()
        assert seq == got_seq == 1
        assert mono is not None
        assert payload["channels"] == FAKE_CHANNELS

    async def test_hermes_broadcast_loop_feeds_the_tap(self, monkeypatch):
        import asyncio

        monkeypatch.setattr(hermes, "_real_telemetry_frame", _live_payload)
        monkeypatch.setattr(hermes, "HERMES_TICK_SECONDS", 0.01)

        async def _noop(_channels):
            return None

        monkeypatch.setattr(hermes, "_process_telemetry_channels", _noop)
        task = asyncio.create_task(hermes._broadcast_loop())
        await asyncio.sleep(0.05)
        task.cancel()
        seq, _mono, payload = hermes.live_tick()
        assert seq >= 1
        assert payload["schema"] == "channel_innovations"

    async def test_fallback_frame_never_enters_the_tap(self, monkeypatch):
        import asyncio

        def _boom():
            raise RuntimeError("simulator down")

        monkeypatch.setattr(hermes, "_real_telemetry_frame", _boom)
        monkeypatch.setattr(hermes, "HERMES_TICK_SECONDS", 0.01)
        task = asyncio.create_task(hermes._broadcast_loop())
        await asyncio.sleep(0.05)
        task.cancel()
        assert hermes.live_tick() == (0, None, None)


# ── stream ──────────────────────────────────────────────────────────────
class TestStream:
    def test_frame_shape(self, fast, monkeypatch):
        monkeypatch.setattr(hermes, "_real_telemetry_frame", _live_payload)
        ctl = _FakeController()
        frame = _frames(_app(ctl), 1)[0]
        assert frame["schema"] == "dc_twin_telemetry"
        assert frame["schema_version"] == 1
        assert frame["quality"] == "simulated"
        assert frame["period_ms"] == 20
        assert frame["sim_tick_period_ms"] == int(hermes.HERMES_TICK_SECONDS * 1000)
        assert frame["channels_status"] == "live"
        assert frame["channels"] == FAKE_CHANNELS
        assert isinstance(frame["sim_tick_age_ms"], int)
        assert frame["sim_tick_age_ms"] >= 0
        assert frame["plant_status"] == "live"
        dev = frame["plant"]["devices"][0]
        assert dev["readings"][0]["value"] == 1048.0
        assert "commands" not in dev
        assert "vendor" not in dev
        assert "ups_system" not in frame["plant"]["paths"][0]
        assert [p["path"] for p in frame["plant"]["paths"]] == ["a", "b"]

    def test_period_is_500_ms_by_default(self):
        assert telemetry_ws.FRAME_PERIOD_S == 0.5

    def test_plant_is_read_every_frame(self, fast, monkeypatch):
        monkeypatch.setattr(hermes, "_real_telemetry_frame", _live_payload)
        ctl = _FakeController()
        frames = _frames(_app(ctl), 4)
        assert [f["seq"] for f in frames] == [1, 2, 3, 4]
        assert ctl.reads >= 4

    def test_channels_sent_once_per_tick_and_age_grows(self, fast, monkeypatch):
        calls = {"n": 0}

        def _counted():
            calls["n"] += 1
            return _live_payload()

        monkeypatch.setattr(hermes, "_real_telemetry_frame", _counted)
        frames = _frames(_app(_FakeController()), 5)
        assert calls["n"] == 1, "the 5 s Kalman cadence must not follow the 20 ms frame period"
        assert frames[0]["channels"] == FAKE_CHANNELS
        assert all(f["channels"] is None for f in frames[1:])
        assert len({f["sim_tick_seq"] for f in frames}) == 1
        ages = [f["sim_tick_age_ms"] for f in frames]
        assert ages == sorted(ages)

    def test_fresh_hermes_tick_is_reused_not_recomputed(self, fast, monkeypatch):
        hermes.record_live_tick(_live_payload())

        def _must_not_run():
            raise AssertionError("stream recomputed a fresh tick")

        monkeypatch.setattr(hermes, "_real_telemetry_frame", _must_not_run)
        frame = _frames(_app(_FakeController()), 1)[0]
        assert frame["sim_tick_seq"] == 1
        assert frame["channels"] == FAKE_CHANNELS

    def test_stale_tick_is_refreshed(self, fast, monkeypatch):
        hermes.record_live_tick(_live_payload())
        hermes._live_tap["mono"] = time.monotonic() - 3600
        monkeypatch.setattr(hermes, "_real_telemetry_frame", _live_payload)
        frame = _frames(_app(_FakeController()), 1)[0]
        assert frame["sim_tick_seq"] == 2
        assert frame["sim_tick_age_ms"] < 60_000

    def test_no_substitute_values_when_the_tap_is_down(self, fast, monkeypatch):
        def _boom():
            raise RuntimeError("simulator down")

        def _forbidden(_seq):
            raise AssertionError("representative fallback must never feed /ws/telemetry")

        monkeypatch.setattr(hermes, "_real_telemetry_frame", _boom)
        monkeypatch.setattr(hermes, "_telemetry_snapshot", _forbidden)
        frame = _frames(_app(_FakeController()), 2)[1]
        assert frame["channels_status"] == "unavailable"
        assert frame["channels"] is None
        assert frame["sim_tick_seq"] is None
        assert frame["sim_tick_age_ms"] is None
        assert frame["anomaly_count_60min"] is None
        assert frame["plant_status"] == "live"

    def test_plant_unavailable_is_reported(self, fast, monkeypatch):
        monkeypatch.setattr(hermes, "_real_telemetry_frame", _live_payload)
        frame = _frames(_app(None), 1)[0]
        assert frame["plant_status"] == "unavailable"
        assert frame["plant"] is None

    def test_events_are_sent_once_oldest_first(self, fast, monkeypatch):
        monkeypatch.setattr(hermes, "_real_telemetry_frame", _live_payload)
        ctl = _FakeController()
        ctl.events = [
            {"ts": 1.0, "event": "UTILITY_LOST", "device_id": "mvtc_a", "actor": "sim"},
            {"ts": 2.0, "event": "GEN_START", "device_id": "genset_a_01", "actor": "sim"},
        ]
        frames = _frames(_app(ctl), 3)
        assert [e["event"] for e in frames[0]["events"]] == ["UTILITY_LOST", "GEN_START"]
        assert frames[1]["events"] == []
        assert frames[2]["events"] == []

    def test_no_hot_aisle_field(self, fast, monkeypatch):
        monkeypatch.setattr(hermes, "_real_telemetry_frame", _live_payload)
        frame = _frames(_app(_FakeController()), 1)[0]
        assert "hot_aisle" not in json.dumps(frame).lower()


# ── against the real application ────────────────────────────────────────
@pytest.fixture
def real_client(monkeypatch):
    import main as main_mod

    monkeypatch.delenv("DC_EPMS_REQUIRE_AUTH", raising=False)
    monkeypatch.setenv("DC_EPMS_SKIP_WARMUP", "1")
    monkeypatch.setattr(telemetry_ws, "FRAME_PERIOD_S", 0.05)
    with TestClient(main_mod.app) as client:
        yield client


class TestRealApplication:
    def test_stream_reads_the_real_plant_and_simulator(self, real_client):
        with real_client.websocket_connect("/ws/telemetry") as ws:
            frames = [ws.receive_json() for _ in range(2)]
        first = frames[0]
        assert first["plant_status"] == "live"
        paths = {p["path"] for p in first["plant"]["paths"]}
        assert {"a", "b"} <= paths
        ids = {d["id"] for d in first["plant"]["devices"]}
        assert "mvtc_a" in ids
        assert "ups_a_01" in ids
        assert first["channels_status"] == "live"
        assert len(first["channels"]) > 0
        assert frames[1]["channels"] is None
        devices = real_client.get("/api/devices").json()["devices"]
        assert {d["id"] for d in devices} == ids

    def test_v1_health_matches_health(self, real_client):
        a = real_client.get("/api/health")
        b = real_client.get("/api/v1/health")
        assert a.status_code == b.status_code == 200
        assert set(a.json()) == set(b.json())
        assert b.json()["service"] == "dc-epms-pro"


class TestGate:
    def test_v1_health_is_public(self):
        assert is_public_path("/api/v1/health")

    def test_stream_is_not_public(self):
        assert not is_public_path("/ws/telemetry")

    def test_public_v1_health_hides_internals(self, monkeypatch):
        import main as main_mod

        monkeypatch.setenv("DC_EPMS_REQUIRE_AUTH", "1")
        monkeypatch.setenv("DC_EPMS_JWT_SECRET", "t" * 48)
        monkeypatch.setenv("DC_EPMS_SKIP_WARMUP", "1")
        monkeypatch.setattr(main_mod, "LM_STUDIO_URL", "http://127.0.0.1:1234")
        with TestClient(main_mod.app) as client:
            body = client.get("/api/v1/health").json()
        assert body["mode"] == "public"
        assert "url" not in body["gemma"]

    def test_stream_refused_without_session(self, monkeypatch):
        import main as main_mod
        from starlette.websockets import WebSocketDisconnect

        monkeypatch.setenv("DC_EPMS_REQUIRE_AUTH", "1")
        monkeypatch.setenv("DC_EPMS_JWT_SECRET", "t" * 48)
        monkeypatch.setenv("DC_EPMS_SKIP_WARMUP", "1")
        with (
            TestClient(main_mod.app) as client,
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect("/ws/telemetry") as ws,
        ):
            ws.receive_json()


class TestPasswordFile:
    def test_reads_the_secret_file(self, tmp_path, monkeypatch):
        import main as main_mod

        secret = tmp_path / "pg_password"
        secret.write_text("s3cret-from-file\n", encoding="utf-8")
        monkeypatch.setenv("PG_PASSWORD_FILE", str(secret))
        assert main_mod._read_secret_file("PG_PASSWORD_FILE") == "s3cret-from-file"

    def test_missing_or_empty_file_falls_through(self, tmp_path, monkeypatch):
        import main as main_mod

        monkeypatch.setenv("PG_PASSWORD_FILE", str(tmp_path / "absent"))
        assert main_mod._read_secret_file("PG_PASSWORD_FILE") is None
        empty = tmp_path / "empty"
        empty.write_text("", encoding="utf-8")
        monkeypatch.setenv("PG_PASSWORD_FILE", str(empty))
        assert main_mod._read_secret_file("PG_PASSWORD_FILE") is None
        monkeypatch.delenv("PG_PASSWORD_FILE")
        assert main_mod._read_secret_file("PG_PASSWORD_FILE") is None
