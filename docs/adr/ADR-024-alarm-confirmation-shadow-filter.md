# ADR-024: Alarm confirmation with a full-rate shadow filter (DC-EPMS-043)

- Status: accepted
- Date: 2026-12-06
- Deciders: Wilmer Y. Angel Beltran (operator: GO on polish lot P1-A,
  "the most innovative practices"), Claude (implementation)

## Context and problem statement

The ANOMALIES (60M) counter in the header strip of every view counts the
unique channels with `is_anomalous` true in the last hour. On a healthy
simulated plant it saturated: measured 254 of 288 channels after 300
ticks of 5 s, with no injected fault and a Site Health Index of 1.00.
A counter that is always red teaches the operator to ignore it, the
failure that ANSI/ISA-18.2 alarm management exists to prevent.

`is_anomalous` came from `cyber_physical_tools.get_telemetry_payload`:
true when any Send-on-Delta (SoD) emission of the tick had |z| >= 3.
Measurements on the healthy plant (seed 7, 300 ticks):

- about 2.4 emissions per channel per tick, so a per-tick false
  positive rate around 1 percent per channel on noise alone;
- the normalized innovation of the SoD filter is over-dispersed: RMS of z
  1.2 to 2.0 on rack inlet, DLC supply / return, CDU, chiller and NPSH
  channels. SoD (fixed 0.5 threshold, DC-EPMS-038) emits only samples
  that moved more than 0.5 from the last emission. On low-noise channels
  the filter sees a selected sample, its estimate stays wherever the last
  outlier left it, and after a step the new level produces no further
  emissions: a 2.5 m NPSH loss (about 16 sigma) is seen once;
- a k-of-n persistence rule on the same flag does not fix this: on a
  channel with RMS z of 1.95 the per-tick exceedance probability is
  about 0.27 and 3-of-5 still fires about 10 percent of ticks.

## Decision

A confirmation layer, `backend/alarm_confirmation.py`, between the raw
test and `is_anomalous` (wired in `backend/telemetry_pipeline.py`).

1. **Full-rate shadow filter per channel.** A scalar Kalman filter with
   the same F, Q, R as the main filter (`config/telemetry_channels.yml`)
   runs on every raw sample of the window at the edge. Its normalized
   innovations are white N(0, 1) when the model is right: the
   innovations approach to fault detection (Mehra and Peschon,
   Automatica 7, 1971). The SoD filter is untouched and still produces
   the agent payload (`max_z`, `mean_z`, `n_emissions`).
2. **Offline consistency calibration.** `scripts/calibrate_innovation_scale.py`
   runs the healthy plant (seed 20261206, 720 ticks, legacy model) and
   writes `config/innovation_calibration.yml`: the RMS of the shadow
   innovations per metric, plus per-channel overrides when a component
   departs from its metric by more than 0.04 (the 27.5 kV and 35 kV
   intakes share one R: 0.84 vs 1.07). Innovations are divided by this
   scale (clamped 0.5 to 3.0). This is the normalized-innovation
   consistency check of Bar-Shalom, Li and Kirubarajan (2001), section
   5.4, done once and committed. `--check` fails on drift, like
   `build_site_model_v2.py --check`.
3. **Windowed NIS test.** Over the last 6 ticks, the sum of squared scaled
   innovations is compared with the chi-square quantile for the number of
   samples in the window.
4. **False alarm budget, not a sigma rule.** The per-test probability is
   derived from a site-level budget: 1 false confirmed alarm per day over
   288 channels at one tick per 5 s, alpha = 1 / (288 x 17,280), about
   2.0e-7. Consecutive windows overlap, so the real rate is lower.
5. **Fast path.** One scaled innovation >= 6 confirms at once (a breaker
   trip or a pump loss is not delayed by the window).
6. **Off-delay.** A confirmed alarm clears after 12 consecutive ticks
   (60 s) without a raise condition: the off-delay timer of ISA-18.2
   against chattering.
7. **Warm-up.** No confirmation in the first 6 ticks of a channel.
8. **Re-acquisition.** When the plant state overlay starts or stops
   driving a channel, the simulator reports it (`TelemetryWindow.reacquired`)
   and the channel restarts its shadow filter and warm-up, as after a
   sensor reconnect. Found on the live server: the simulator emits
   Building D BESS SOC around 85 percent, the Building D plant pins 100
   percent once its overlay registers a few ticks after boot, and the
   15-point source jump raised two confirmed alarms within 4 minutes.
   A plant change on an overlay-driven channel after re-acquisition is
   still detected.
9. **Contract.** `is_anomalous` is now the confirmed state. The former
   flag is kept as `raw_exceedance`. The 60-minute counter, the
   escalation log and the predictive work-order trigger read the
   confirmed state.

## Validation (Linux, Python 3.13)

| Check | Old rule | New rule |
|---|---|---|
| Healthy, legacy, 1 simulated day (seed 7, 17,280 ticks) | 270 of 288 channels flagged | 0 confirmed alarms |
| Healthy, v2, 8 simulated hours (seed 99, 428 channels) | 368 channels flagged | 0 confirmed alarms |
| 8 fault kinds at magnitude 1.0 | flagged | all confirmed on the first tick |
| 8 fault kinds at magnitude 0.5 | - | 7 confirmed within 1 tick; phase imbalance missed |
| 8 fault kinds at magnitude 0.25 | - | 6 confirmed within 3 ticks; phase imbalance and DC bus sag missed |
| Live server, browser on Overview, 4 min (after re-acquisition) | counter 207 to 224 in the P0 sweep | counter 0 |
| compute() cost per tick | about 2.7 ms | about 5.8 ms (legacy), 5.3 ms (v2) |

Seeds of the validation runs differ from the calibration seed. Fault
latency is measured with `ANOMALY_PROFILES` injections on one component
per kind. Values are from this simulator, not from field equipment.

## Consequences

- The header counter shows confirmed changes, not noise. On the healthy
  simulated plant it reads 0.
- What is detected are CHANGES. The shadow filter follows a new level
  within a few ticks; a step raises the alarm, the off-delay holds it,
  and it clears once the plant is steady at the new level. A level that
  is wrong but steady is the job of limit alarms (the Power Controls
  alarm list), not of this layer.
- Small faults are missed: phase imbalance at 0.5 of its profile
  (+4 V on a 2.4 V noise floor) and the DC bus sag profile at 0.25 as seen
  on the MV rectifier (+1.25 MW on a 1.2 MW noise floor). A CUSUM
  stage on the same innovations would raise sensitivity to small
  sustained shifts; not done.
- The budget assumes one compute() call per 5 s. Each open SSE or proto
  stream calls compute() on the shared pipeline, so several viewers
  advance the filters faster than real time; the measured false alarm
  rate has margin (0 against a budget of 1 per day) but the assumption
  is recorded.
- `config/innovation_calibration.yml` must be regenerated when the
  simulator, `config/telemetry_channels.yml` or the filter code change.
  The pytest drift fence enforces it.
- The root cause in the SoD path (DC-EPMS-038, fixed 0.5 threshold for
  every unit) is not fixed; the agent payload still carries the biased
  `max_z`. The frontend diagram kit still paints |max_z| >= 2 as warning
  (registered as DC-EPMS-081).

## Alternatives considered

- **k-of-n on the raw flag.** Rejected: does not survive the measured
  over-dispersion (see context).
- **Per-channel adaptive scale learned at run time.** Rejected: absorbs
  slow faults, and boot would start uncalibrated.
- **Residuals of raw samples against the SoD filter estimate.** Tried:
  removed most of the bias but produced false alarms when the SoD
  estimate stayed stuck after an outlier (`phase_sequence_match` held at
  1.04 for a 1.00 mean). The independent full-rate filter removes that.
