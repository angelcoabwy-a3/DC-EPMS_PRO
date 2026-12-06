"""
alarm_confirmation.py - DC-EPMS-043, ADR-024.

Confirmation layer between the raw Kalman innovation test and the
operator-facing anomaly flag.

Why a second layer
------------------
`cyber_physical_tools.get_telemetry_payload` flags a channel when ANY
Send-on-Delta emission in the tick has |z| >= 3. On the healthy simulated
plant that rule saturates the ANOMALIES (60M) counter: 254 of 288 channels
after 300 ticks (measured, ADR-024). Two causes:

1. Multiplicity. A single-sample 3-sigma test, about 2.4 emissions per
   tick, 288 channels, one tick every 5 s: hundreds of exceedances per
   hour on noise alone.
2. Selection. Send-on-Delta emits only samples that moved more than 0.5
   units from the last emission. On low-noise channels the filter sees a
   biased selection (RMS of z up to about 2.0 instead of 1.0), its state
   stays wherever the last outlier left it, and after a step the new
   level stops producing emissions, so a sustained fault is seen once.
   See DC-EPMS-038.

What this layer does (per channel, once per compute() call = one tick)
---------------------------------------------------------------------
- Shadow filter: an edge-side scalar Kalman filter per channel, with the
  same F, Q, R as the main filter (config/telemetry_channels.yml), fed
  with EVERY raw sample of the window. Its innovations are white and
  N(0, 1) when the model is right: the innovations approach to fault
  detection (Mehra and Peschon, Automatica 7, 1971). The main
  Send-on-Delta filter is untouched and still feeds the agent payload.
- Scale: u = nu / s, with s measured on a healthy calibration run
  (config/innovation_calibration.yml, scripts/calibrate_innovation_scale.py):
  the normalized-innovation consistency check of Bar-Shalom, Li and
  Kirubarajan (2001), section 5.4, applied offline. Per-metric value,
  with per-channel overrides where a component departs from its metric.
- Windowed NIS test: over the last `window_ticks` ticks, S = sum(u^2) is
  compared with the chi-square quantile for dof = samples in the window.
  The per-test false alarm probability comes from a site-level budget
  (default one false confirmed alarm per day across all channels).
- Fast path: any single |u| >= `fast_z` confirms at once, so a step
  fault (breaker trip, pump loss) is not delayed by the window.
- Off-delay: a confirmed alarm clears only after `off_delay_ticks`
  consecutive ticks without a raise condition (anti-chattering, the
  off-delay timer of ANSI/ISA-18.2).
- Warm-up: no confirmation during the first `window_ticks` ticks of a
  channel while the shadow filter converges.
- Re-acquisition: when a channel's source changes (the simulator's plant
  state overlay starts or stops driving it, TelemetryWindow.reacquired),
  its state is dropped and it re-enters warm-up, as after a sensor
  reconnect. Otherwise the jump between two sources reads as a fault.

What it detects: CHANGES. The shadow filter follows a new level within a
few ticks, so a step raises the alarm, the off-delay holds it, and it
clears once the plant is steady at the new level. A level that is wrong
but steady is the job of limit alarms, not of this layer.

Pure Python + numpy + scipy, no I/O at decision time, deterministic.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import yaml

log = logging.getLogger(__name__)

# Defaults; overridable from config/innovation_calibration.yml `detector:`.
DEFAULT_WINDOW_TICKS = 6
DEFAULT_FAST_Z = 6.0
DEFAULT_OFF_DELAY_TICKS = 12
DEFAULT_FALSE_ALARMS_PER_DAY = 1.0
DEFAULT_TICK_SECONDS = 5.0
DEFAULT_CHANNELS = 288
SCALE_MIN = 0.5
SCALE_MAX = 3.0
ALPHA_MIN = 1e-12
ALPHA_MAX = 1e-2


@lru_cache(maxsize=4096)
def chi2_threshold(dof: int, alpha: float) -> float:
    """Upper chi-square quantile: P(X > t) = alpha for X ~ chi2(dof)."""
    if dof <= 0:
        return math.inf
    from scipy.stats import chi2

    return float(chi2.isf(alpha, dof))


def alpha_from_budget(false_alarms_per_day: float, channels: int, tick_seconds: float) -> float:
    """Per-channel, per-tick false alarm probability for a site budget.

    Treats every tick test as independent. Consecutive windows overlap,
    so the real false alarm rate is lower than the budget (conservative).
    """
    if channels <= 0 or tick_seconds <= 0 or false_alarms_per_day <= 0:
        raise ValueError("budget, channels and tick_seconds must be positive")
    ticks_per_day = 86400.0 / tick_seconds
    a = false_alarms_per_day / (channels * ticks_per_day)
    return min(max(a, ALPHA_MIN), ALPHA_MAX)


@dataclass
class ShadowFilter:
    """Full-rate scalar Kalman filter (random walk or AR(1) via F)."""

    x: float
    P: float
    F: float
    Q: float
    R: float

    @classmethod
    def cold_start(cls, first: float, F: float, Q: float, R: float) -> ShadowFilter:
        return cls(x=float(first), P=10.0 * R, F=F, Q=Q, R=R)

    def innovations(self, samples: np.ndarray) -> tuple[int, float, float]:
        """Run every sample; return (n, sum nu^2, max |nu|), nu normalized."""
        n = 0
        s2 = 0.0
        mx = 0.0
        for y in samples:
            y = float(y)
            if not math.isfinite(y):
                return max(n, 1), math.inf, math.inf
            x_pred = self.F * self.x
            p_pred = self.F * self.F * self.P + self.Q
            s = p_pred + self.R
            nu = (y - x_pred) / math.sqrt(s)
            k = p_pred / s
            self.x = x_pred + k * (y - x_pred)
            self.P = (1.0 - k) * p_pred
            n += 1
            s2 += nu * nu
            a = abs(nu)
            if a > mx:
                mx = a
        return n, s2, mx


@dataclass
class DetectorParams:
    window_ticks: int = DEFAULT_WINDOW_TICKS
    fast_z: float = DEFAULT_FAST_Z
    off_delay_ticks: int = DEFAULT_OFF_DELAY_TICKS
    false_alarms_per_day: float = DEFAULT_FALSE_ALARMS_PER_DAY
    tick_seconds: float = DEFAULT_TICK_SECONDS
    channels: int = DEFAULT_CHANNELS
    alpha: float = field(init=False)

    def __post_init__(self) -> None:
        if self.window_ticks < 1:
            raise ValueError("window_ticks must be >= 1")
        if self.off_delay_ticks < 0:
            raise ValueError("off_delay_ticks must be >= 0")
        if not self.fast_z > 3.0:
            raise ValueError("fast_z must be above the raw 3-sigma threshold")
        self.alpha = alpha_from_budget(self.false_alarms_per_day, self.channels, self.tick_seconds)


@dataclass
class ChannelAlarm:
    """Per-channel detector state."""

    shadow: ShadowFilter | None = None
    window: deque = field(default_factory=deque)  # (n_samples, sum_u2)
    ticks_seen: int = 0
    active: bool = False
    clear_streak: int = 0


@dataclass
class Decision:
    confirmed: bool  # alarm active after this tick
    raised: bool  # transitioned to active on this tick
    reason: str  # "fast", "nis", "hold", "clear", "warmup", "none"
    nis: float
    dof: int


class InnovationCalibration:
    """Innovation scale per metric, with per-channel overrides."""

    def __init__(
        self,
        scales: dict[str, Any],
        detector: dict[str, Any] | None = None,
        channel_scales: dict[str, Any] | None = None,
    ):
        self._scales = {str(k): self._clamp(v) for k, v in scales.items()}
        self._channel = {str(k): self._clamp(v) for k, v in (channel_scales or {}).items()}
        self.detector = detector or {}

    @staticmethod
    def _clamp(v: Any) -> float:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return 1.0
        if not math.isfinite(f):
            return 1.0
        return min(max(f, SCALE_MIN), SCALE_MAX)

    def scale(self, channel_id: str) -> float:
        if channel_id in self._channel:
            return self._channel[channel_id]
        return self._scales.get(channel_id.split(":", 1)[-1], 1.0)

    @classmethod
    def load(cls, path: Path) -> InnovationCalibration:
        """Load the YAML; any problem falls back to scale 1.0 (logged)."""
        if not path.exists():
            log.warning(
                "[alarm_confirmation] %s not found; innovation scale 1.0 for all channels", path
            )
            return cls({})
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as e:
            log.error("[alarm_confirmation] cannot read %s: %s; scale 1.0", path, e)
            return cls({})
        scales = data.get("scales") or {}
        detector = data.get("detector") or {}
        channel_scales = data.get("channel_scales") or {}
        if not all(isinstance(x, dict) for x in (scales, detector, channel_scales)):
            log.error("[alarm_confirmation] %s schema invalid; scale 1.0", path)
            return cls({})
        return cls(scales, detector, channel_scales)


class AlarmConfirmer:
    """Applies the confirmation rule to one tick of one channel."""

    def __init__(self, params: DetectorParams, calibration: InnovationCalibration):
        self.params = params
        self.calibration = calibration
        self._state: dict[str, ChannelAlarm] = {}

    @classmethod
    def from_calibration(cls, calibration: InnovationCalibration) -> AlarmConfirmer:
        allowed = {
            "window_ticks",
            "fast_z",
            "off_delay_ticks",
            "false_alarms_per_day",
            "tick_seconds",
            "channels",
        }
        params = DetectorParams(**{k: v for k, v in calibration.detector.items() if k in allowed})
        return cls(params, calibration)

    def reset(self) -> None:
        self._state.clear()

    def reacquire(self, channel_id: str) -> None:
        """Forget a channel whose source changed; it re-enters warm-up."""
        self._state.pop(channel_id, None)

    def state(self, channel_id: str) -> ChannelAlarm | None:
        return self._state.get(channel_id)

    def shadow_stats(
        self, channel_id: str, samples: Any, F: float, Q: float, R: float
    ) -> tuple[int, float, float]:
        """Advance the channel's shadow filter; return raw (n, sum nu^2, max |nu|)."""
        y = np.asarray(samples, dtype=np.float64).ravel()
        st = self._state.setdefault(channel_id, ChannelAlarm())
        if y.size == 0:
            return 0, 0.0, 0.0
        if st.shadow is None:
            if not (R > 0 and Q >= 0 and math.isfinite(F)):
                log.warning(
                    "[alarm_confirmation] %s: invalid F/Q/R (%s, %s, %s); channel not monitored",
                    channel_id,
                    F,
                    Q,
                    R,
                )
                return 0, 0.0, 0.0
            st.shadow = ShadowFilter.cold_start(y[0], F, Q, R)
            y = y[1:]
            if y.size == 0:
                return 0, 0.0, 0.0
        return st.shadow.innovations(y)

    def step(self, channel_id: str, samples: Any, F: float, Q: float, R: float) -> Decision:
        n, s2, mx = self.shadow_stats(channel_id, samples, F, Q, R)
        return self.decide(channel_id, n, s2, mx)

    def decide(
        self, channel_id: str, n_samples: int, sum_nu2: float, max_abs_nu: float
    ) -> Decision:
        """Confirmation rule on one tick's normalized innovations."""
        p = self.params
        s = self.calibration.scale(channel_id)
        st = self._state.setdefault(channel_id, ChannelAlarm())
        st.ticks_seen += 1

        n = max(int(n_samples), 0)
        sum_u2 = float(sum_nu2) / (s * s) if n else 0.0
        max_u = float(max_abs_nu) / s if n else 0.0
        if not (math.isfinite(sum_u2) and math.isfinite(max_u)):
            # Corrupt sample: an immediate fault, never silence.
            sum_u2 = max_u = math.inf

        st.window.append((n, sum_u2))
        while len(st.window) > p.window_ticks:
            st.window.popleft()
        dof = sum(w[0] for w in st.window)
        nis = sum(w[1] for w in st.window)

        if st.ticks_seen <= p.window_ticks and not st.active:
            return Decision(False, False, "warmup", nis, dof)

        fast = max_u >= p.fast_z
        nis_hit = dof > 0 and nis > chi2_threshold(dof, p.alpha)

        if fast or nis_hit:
            raised = not st.active
            st.active = True
            st.clear_streak = 0
            return Decision(True, raised, "fast" if fast else "nis", nis, dof)

        if st.active:
            st.clear_streak += 1
            if st.clear_streak >= p.off_delay_ticks:
                st.active = False
                st.clear_streak = 0
                return Decision(False, False, "clear", nis, dof)
            return Decision(True, False, "hold", nis, dof)

        return Decision(False, False, "none", nis, dof)
