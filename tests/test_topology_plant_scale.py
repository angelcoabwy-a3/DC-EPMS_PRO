"""DC-EPMS-101: HLD UPS and utility nodes read the plant model.

Before the fix the topology endpoint (and the copilot tool
query_unified_graph on top of it) labelled the unit-scale physics value
(one Galaxy VX block, 300 kW) as "UPS Bank A (8 x Trinergy 2500)",
contradicting the SLD, which reads config/power_plant.yml (about 8.4 MW
per path in normal 2N). These tests pin the HLD UPS and utility nodes to
the same plant object as GET /api/devices, and require every other
electrical HLD node to say it is still on the legacy unit model
(DC-EPMS-103) instead of passing as plant data.
"""

from __future__ import annotations

import asyncio
import pathlib
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "backend"))

import main


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("DC_EPMS_REQUIRE_AUTH", raising=False)
    monkeypatch.setenv("DC_EPMS_SKIP_WARMUP", "1")
    with TestClient(main.app) as c:
        yield c


def _paths(client) -> dict:
    return {p["path"]: p for p in client.get("/api/devices").json()["paths"]}


class _FakePlant:
    def __init__(self, a: dict, b: dict) -> None:
        self._paths = [a, b]

    def snapshot_all(self) -> dict:
        return {"paths": self._paths, "devices": [], "events": []}


def _summary(path: str, **over) -> dict:
    base = {
        "path": path,
        "source": "UTILITY",
        "utility_ok": True,
        "bus_energized": True,
        "load_lost": False,
        "on_battery": False,
        "it_load_kw": 8380,
        "ups_losses_kw": 259,
        "battery_soc_pct": 100.0,
        "battery_runtime_min": 23.87,
        "ups_in_service": 8,
        "ups_total": 8,
        "ups_capacity_kw": 20000,
        "demand_kw": 10734,
    }
    base.update(over)
    return base


class TestPlantScale:
    def test_ups_nodes_match_the_plant_behind_the_sld(self, client):
        nodes = client.get("/api/topology/state").json()["hld_nodes"]
        plant = _paths(client)
        for path in ("a", "b"):
            node = nodes[f"ups_{path}"]
            summary = plant[path]
            assert node["model_scale"] == "plant"
            assert "config/power_plant.yml" in node["source"]
            assert node["metrics"]["load_kw"] == pytest.approx(summary["it_load_kw"])
            expected_eff = summary["it_load_kw"] / (
                summary["it_load_kw"] + summary["ups_losses_kw"]
            )
            assert node["metrics"]["eff"] == pytest.approx(expected_eff, abs=1e-4)
            assert node["metrics"]["ups_in_service"] == summary["ups_in_service"]
            assert node["metrics"]["ups_total"] == summary["ups_total"]
            assert node["label"] == f"UPS Bank {path.upper()} (8 x Trinergy 2500)"

    def test_unit_value_no_longer_passes_as_the_group(self, client):
        load = client.get("/api/topology/state").json()["hld_nodes"]["ups_a"]["metrics"]["load_kw"]
        assert load != 300.0
        assert load > 1000.0, "a group of eight 2.5 MW UPS blocks carrying the path"

    def test_utility_feeds_are_the_plant_demand(self, client):
        nodes = client.get("/api/topology/state").json()["hld_nodes"]
        plant = _paths(client)
        assert nodes["utility_north"]["metrics"]["kw"] == pytest.approx(plant["a"]["demand_kw"])
        assert nodes["utility_south"]["metrics"]["kw"] == pytest.approx(plant["b"]["demand_kw"])
        assert nodes["utility_north"]["model_scale"] == "plant"

    def test_legacy_nodes_declare_their_scale(self, client):
        nodes = client.get("/api/topology/state").json()["hld_nodes"]
        for key in (
            "xfmr_a",
            "xfmr_b",
            "rpp_a1",
            "rpp_a2",
            "rpp_b1",
            "rpp_b2",
            "busway_a",
            "busway_b",
        ):
            assert nodes[key]["model_scale"] == "legacy_unit", key
            assert "DC-EPMS-103" in nodes[key]["source"], key

    def test_copilot_tool_reports_plant_values_and_scale(self, client):
        import agent_copilot

        result = asyncio.run(agent_copilot.tool_query_unified_graph({"device_id": "ups_a"}))
        plant = _paths(client)
        assert result["model_scale"] == "plant"
        assert "config/power_plant.yml" in result["source"]
        assert result["metrics"]["load_kw"] == pytest.approx(plant["a"]["it_load_kw"])


class TestPlantStates:
    def _nodes(self, client, a: dict, b: dict) -> dict:
        main.app.state.device_controller_getter = lambda: _FakePlant(a, b)
        return client.get("/api/topology/state").json()["hld_nodes"]

    @pytest.fixture(autouse=True)
    def _restore_getter(self, client):
        original = main.app.state.device_controller_getter
        yield
        main.app.state.device_controller_getter = original

    def test_on_battery_is_a_warning(self, client):
        nodes = self._nodes(client, _summary("a", on_battery=True, utility_ok=False), _summary("b"))
        assert nodes["ups_a"]["severity"] == "warning"
        assert nodes["ups_a"]["metrics"]["on_battery"] is True
        assert nodes["utility_north"]["severity"] == "critical"
        assert nodes["utility_north"]["metrics"]["kw"] == 0.0
        assert nodes["ups_b"]["severity"] == "ok"

    def test_load_lost_is_critical(self, client):
        nodes = self._nodes(
            client, _summary("a", load_lost=True, bus_energized=False), _summary("b")
        )
        assert nodes["ups_a"]["severity"] == "critical"
        assert nodes["ups_a"]["metrics"]["active"] is False

    def test_plant_unavailable_falls_back_and_says_so(self, client):
        main.app.state.device_controller_getter = None
        nodes = client.get("/api/topology/state").json()["hld_nodes"]
        assert nodes["ups_a"]["model_scale"] == "legacy_unit"
        assert "DC-EPMS-103" in nodes["ups_a"]["source"]
