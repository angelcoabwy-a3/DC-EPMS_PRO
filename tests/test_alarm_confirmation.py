"""DC-EPMS-043 / ADR-024: alarm confirmation layer.

Unit tests of backend/alarm_confirmation.py plus integration on the real
simulator + telemetry pipeline (healthy plant stays quiet, every simulated
fault kind is confirmed) and the calibration drift fence.
"""

from __future__ import annotations

import logging
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from backend.alarm_confirmation import (
    AlarmConfirmer,
    DetectorParams,
    InnovationCalibration,
    ShadowFilter,
    alpha_from_budget,
    chi2_threshold,
)
from backend.site_model import SiteModel
from backend.telemetry_pipeline import TelemetryPipeline
from backend.telemetry_simulator import ANOMALY_PROFILES, TelemetrySimulator

ROOT = Path(__file__).resolve().parents[1]


def _confirmer(**kw) -> AlarmConfirmer:
    return AlarmConfirmer(DetectorParams(**kw), InnovationCalibration({}))


def _quiet(c: AlarmConfirmer, ch: str, ticks: int, n: int = 5) -> None:
    for _ in range(ticks):
        c.decide(ch, n, float(n), 1.0)  # E[sum u^2] = n on a healthy channel


# ── budget and thresholds ───────────────────────────────────────────────
class TestBudget:
    def test_alpha_from_one_alarm_per_day(self):
        a = alpha_from_budget(1.0, 288, 5.0)
        assert a == pytest.approx(1.0 / (288 * 17280))

    def test_alpha_is_clamped(self):
        assert alpha_from_budget(1e9, 1, 5.0) == pytest.approx(1e-2)

    @pytest.mark.parametrize("args", [(0, 288, 5.0), (1.0, 0, 5.0), (1.0, 288, 0.0)])
    def test_alpha_rejects_non_positive(self, args):
        with pytest.raises(ValueError, match="must be positive"):
            alpha_from_budget(*args)

    def test_chi2_threshold_matches_scipy_and_grows_with_dof(self):
        from scipy.stats import chi2

        assert chi2_threshold(30, 1e-3) == pytest.approx(chi2.isf(1e-3, 30))
        assert chi2_threshold(30, 1e-6) > chi2_threshold(30, 1e-3)
        assert chi2_threshold(10, 1e-6) < chi2_threshold(30, 1e-6)
        assert chi2_threshold(0, 1e-6) == math.inf

    @pytest.mark.parametrize("kw", [{"window_ticks": 0}, {"off_delay_ticks": -1}, {"fast_z": 3.0}])
    def test_params_validation(self, kw):
        with pytest.raises(ValueError, match="must be"):
            DetectorParams(**kw)


# ── shadow filter ───────────────────────────────────────────────────────
class TestShadowFilter:
    def test_innovations_are_unit_variance_when_model_is_right(self):
        rng = np.random.default_rng(1)
        f = ShadowFilter.cold_start(10.0, F=1.0, Q=1e-4, R=0.04)
        y = 10.0 + rng.normal(0.0, 0.2, 20000)
        f.innovations(y[:500])  # converge
        n, s2, _ = f.innovations(y[500:])
        assert math.sqrt(s2 / n) == pytest.approx(1.0, abs=0.05)

    def test_step_gives_large_innovation_then_tracks(self):
        f = ShadowFilter.cold_start(0.0, F=1.0, Q=1e-3, R=0.01)
        f.innovations(np.zeros(200))
        _, _, mx = f.innovations(np.full(5, 2.0))
        assert mx > 10
        f.innovations(np.full(2000, 2.0))
        _, _, mx2 = f.innovations(np.full(5, 2.0))
        assert mx2 < 1.0

    def test_non_finite_sample_is_reported_as_infinite(self):
        f = ShadowFilter.cold_start(0.0, F=1.0, Q=1e-4, R=0.01)
        n, s2, mx = f.innovations(np.array([0.0, np.nan]))
        assert n >= 1
        assert math.isinf(s2)
        assert math.isinf(mx)


# ── decision rule ───────────────────────────────────────────────────────
class TestDecision:
    def test_warmup_never_confirms(self):
        c = _confirmer(window_ticks=6)
        for _ in range(6):
            d = c.decide("x:m", 5, 1e6, 100.0)
            assert d.reason == "warmup"
            assert not d.confirmed

    def test_quiet_channel_stays_clear(self):
        c = _confirmer()
        _quiet(c, "x:m", 200)
        assert not c.state("x:m").active

    def test_fast_path_confirms_on_one_sample(self):
        c = _confirmer()
        _quiet(c, "x:m", 10)
        d = c.decide("x:m", 5, 5.0 + 36.0, 6.0)
        assert d.confirmed
        assert d.raised
        assert d.reason == "fast"

    def test_isolated_moderate_spike_is_not_confirmed(self):
        """The old rule alarmed on any |z| >= 3; one 4.5-sigma sample does not."""
        c = _confirmer()
        _quiet(c, "x:m", 10)
        d = c.decide("x:m", 5, 4.0 + 4.5**2, 4.5)
        assert not d.confirmed

    def test_sustained_moderate_shift_is_confirmed_by_nis(self):
        c = _confirmer()
        _quiet(c, "x:m", 10)
        reasons = [c.decide("x:m", 5, 5 * 2.5**2, 2.6).reason for _ in range(6)]
        assert "nis" in reasons

    def test_off_delay_holds_then_clears(self):
        c = _confirmer(off_delay_ticks=12, window_ticks=6)
        _quiet(c, "x:m", 10)
        assert c.decide("x:m", 5, 100.0, 9.0).raised
        held = []
        for _ in range(40):
            d = c.decide("x:m", 5, 5.0, 1.0)
            held.append(d.reason)
            if d.reason == "clear":
                break
        # the fault stays in the 6-tick NIS window for a few ticks, then 12 clear ticks
        assert held[-1] == "clear"
        assert held.count("hold") == 12 - 1
        assert not c.state("x:m").active

    def test_non_finite_input_confirms(self):
        c = _confirmer()
        _quiet(c, "x:m", 10)
        assert c.decide("x:m", 5, math.nan, 1.0).confirmed

    def test_channel_scale_override_beats_metric_scale(self):
        cal = InnovationCalibration({"m": 1.0}, channel_scales={"a:m": 2.0})
        assert cal.scale("a:m") == 2.0
        assert cal.scale("b:m") == 1.0
        assert cal.scale("c:unknown") == 1.0

    def test_scale_divides_innovations(self):
        cal = InnovationCalibration({}, channel_scales={"a:m": 2.0})
        c = AlarmConfirmer(DetectorParams(), cal)
        for _ in range(10):
            c.decide("a:m", 5, 5.0, 1.0)
        assert not c.decide("a:m", 5, 5.0 + 49.0, 7.0).confirmed  # 7 / 2 = 3.5 < 6

    @pytest.mark.parametrize("bad", [None, "x", float("nan"), -5, 99])
    def test_scale_is_clamped(self, bad):
        s = InnovationCalibration({"m": bad}).scale("a:m")
        assert 0.5 <= s <= 3.0


class TestCalibrationLoad:
    def test_missing_file_falls_back_to_unit_scale(self, tmp_path, caplog):
        with caplog.at_level(logging.WARNING):
            cal = InnovationCalibration.load(tmp_path / "nope.yml")
        assert cal.scale("a:m") == 1.0
        assert "not found" in caplog.text

    def test_bad_schema_falls_back(self, tmp_path):
        p = tmp_path / "c.yml"
        p.write_text("scales: [1, 2]\n", encoding="utf-8")
        assert InnovationCalibration.load(p).scale("a:m") == 1.0

    def test_committed_file_loads_detector_params(self):
        cal = InnovationCalibration.load(ROOT / "config" / "innovation_calibration.yml")
        c = AlarmConfirmer.from_calibration(cal)
        assert c.params.window_ticks >= 1
        assert c.params.fast_z > 3.0
        assert c.params.channels >= 200
        assert cal.scale("utility_feed_d:utility_voltage_kv") != cal.scale(
            "utility_feed_a:utility_voltage_kv"
        )


# ── integration on the real simulator + pipeline ────────────────────────
@pytest.fixture(scope="module")
def legacy_site():
    s = SiteModel(ROOT / "config" / "site_model.yml")
    s.load()
    return s


def test_healthy_plant_one_hour_has_no_confirmed_alarm(legacy_site):
    """The 043 symptom: one hour of a healthy plant must not fill the counter."""
    sim = TelemetrySimulator(legacy_site, seed=4242)
    pipe = TelemetryPipeline(dt_seconds=1.0)
    raw = set()
    for _ in range(720):  # 60 min at the 5 s SSE period
        for ch, f in pipe.compute(sim.get_window(n_samples=5)).items():
            if f["raw_exceedance"]:
                raw.add(ch)
    assert pipe.count_anomalies_60min() == 0
    assert len(raw) > 100  # the old rule would have flagged these


def _target(sim: TelemetrySimulator, kind: str) -> tuple[str, list[str]]:
    chans = list(sim.get_window(n_samples=1).keys())
    first = next(c for c in chans if c.split(":", 1)[1] in ANOMALY_PROFILES[kind])
    comp = first.split(":", 1)[0]
    return comp, [
        c
        for c in chans
        if c.startswith(comp + ":") and c.split(":", 1)[1] in ANOMALY_PROFILES[kind]
    ]


@pytest.mark.parametrize("kind", sorted(ANOMALY_PROFILES))
def test_every_simulated_fault_kind_is_confirmed_within_two_ticks(legacy_site, kind):
    sim = TelemetrySimulator(legacy_site, seed=31)
    pipe = TelemetryPipeline(dt_seconds=1.0)
    comp, affected = _target(sim, kind)
    for _ in range(30):
        pipe.compute(sim.get_window(n_samples=5))
    sim.inject_anomaly(comp, kind, magnitude=1.0, duration_samples=300)
    hits = []
    for _ in range(2):
        out = pipe.compute(sim.get_window(n_samples=5))
        hits += [c for c in affected if out[c]["is_anomalous"]]
    assert hits, f"{kind} on {comp} not confirmed within 2 ticks"


def test_confirmed_alarm_feeds_counter_and_escalation(legacy_site):
    sim = TelemetrySimulator(legacy_site, seed=5)
    pipe = TelemetryPipeline(dt_seconds=1.0)
    comp, _ = _target(sim, "cdu_flow_starvation")
    for _ in range(30):
        pipe.compute(sim.get_window(n_samples=5))
    sim.inject_anomaly(comp, "cdu_flow_starvation", magnitude=1.0, duration_samples=300)
    out = pipe.compute(sim.get_window(n_samples=5))
    ch = f"{comp}:cdu_flow_lpm"
    assert out[ch]["is_anomalous"]
    assert out[ch]["escalation_required"]
    assert pipe.count_anomalies_60min() >= 1
    assert pipe.count_escalations_60min() >= 1


def test_reset_clears_confirmer_state(legacy_site):
    sim = TelemetrySimulator(legacy_site, seed=6)
    pipe = TelemetryPipeline(dt_seconds=1.0)
    pipe.compute(sim.get_window(n_samples=5))
    assert pipe._confirmer.state(next(iter(sim.get_window(n_samples=1)))) is not None
    pipe.reset()
    assert pipe._confirmer.state(next(iter(sim.get_window(n_samples=1)))) is None


def test_calibration_file_is_not_stale():
    """Drift fence: like build_site_model_v2.py --check."""
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "calibrate_innovation_scale.py"), "--check"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=300,
    )
    assert r.returncode == 0, r.stdout + r.stderr


# ── source re-acquisition (live finding: Building D BESS SOC at boot) ───
@pytest.fixture
def overlay_reset():
    import backend.telemetry_simulator as ts

    yield ts
    ts.set_state_overlay(None)


def test_window_reports_channels_whose_source_changed(legacy_site, overlay_reset):
    ts = overlay_reset
    sim = TelemetrySimulator(legacy_site, seed=8)
    ch = next(c for c in sim.get_window(n_samples=1) if c.endswith(":bess_soc_pct"))
    assert sim.get_window(n_samples=5).reacquired == frozenset()
    ts.set_state_overlay(lambda: {ch: 100.0})
    assert sim.get_window(n_samples=5).reacquired == frozenset({ch})
    assert sim.get_window(n_samples=5).reacquired == frozenset()
    ts.set_state_overlay(None)
    assert sim.get_window(n_samples=5).reacquired == frozenset({ch})


def test_overlay_switch_after_boot_is_not_an_alarm(legacy_site, overlay_reset):
    """Reproduces the live run: simulator baseline 85 % SOC, plant overlay
    pins 100 % a few ticks after boot. The jump is a source change."""
    ts = overlay_reset
    sim = TelemetrySimulator(legacy_site, seed=9)
    pipe = TelemetryPipeline(dt_seconds=1.0)
    soc = [c for c in sim.get_window(n_samples=1) if c.endswith(":bess_soc_pct")]
    assert soc
    for _ in range(3):
        pipe.compute(sim.get_window(n_samples=5))
    ts.set_state_overlay(lambda: {c: 100.0 for c in soc})
    for _ in range(60):
        out = pipe.compute(sim.get_window(n_samples=5))
        assert not any(out[c]["is_anomalous"] for c in soc)
    assert pipe.count_anomalies_60min() == 0


def test_plant_change_after_reacquisition_is_still_detected(legacy_site, overlay_reset):
    """A real plant step on an overlay-driven channel still raises."""
    ts = overlay_reset
    sim = TelemetrySimulator(legacy_site, seed=10)
    pipe = TelemetryPipeline(dt_seconds=1.0)
    soc = next(c for c in sim.get_window(n_samples=1) if c.endswith(":bess_soc_pct"))
    level = {"v": 100.0}
    ts.set_state_overlay(lambda: {soc: level["v"]})
    for _ in range(30):
        pipe.compute(sim.get_window(n_samples=5))
    level["v"] = 80.0  # BESS discharge step seen by the plant
    out = pipe.compute(sim.get_window(n_samples=5))
    assert out[soc]["is_anomalous"]
