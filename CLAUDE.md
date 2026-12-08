# DC-EPMS PRO - Claude Code Project Memory

**Project**: DC-EPMS PRO (Edge Operations Platform for Tier IV AI factories)
**Repository**: `C:\dev\DC-EPMS_PRO`
**Maintainer**: Wilmer Y. Angel Beltran (a3semi - A-Cubed Semiconductor Systems Inc.)
**Purpose**: founder-built reference platform for data center critical operations. All facility data is simulated.

## 🎯 What this project is

DC-EPMS PRO simulates **A3-Alpha Toronto Area** under **Path C2** (sealed 2026-05-05): a 67 MW Tier IV AI factory with 368 racks total.

- Phase 1 (Buildings A/B, simulated): **118 NVIDIA GB200 NVL72 racks @ 142 kW provisioned**, 480 VAC trifásico 2N, MV transfer at 13.8 kV, 8 x Vertiv Trinergy 2500 UPS and 9 x 2.75 MW generators per path (config/power_plant.yml, ADR-013), chillers York YZ N+1.
- Phase 2 (Building D, design): **250 NVIDIA GB300 NVL72 racks @ 200 kW provisioned**, upstream 3-phase AC at 35 kVAC trifásico into MV Rectifier, 800 VDC unipolar TN-S downstream, SSCB 1-100 µs clearing per IEC 60947-2, BESS 30 MWh total in 2.5 MWh blocks and 52 generators (config/design/building_d.yml, ADR-021), full DLC to 12 VDC at GPU.
- Rubin Ultra excluded from V9 scope.

**🚨 Vocabulary discipline (CRITICAL — panel-grade fence)**: "trifásico" applies ONLY to AC upstream of MV Rectifier. The 800 VDC bus is **unipolar TN-S** (no phases). Saying "800 VDC trifásico" is a credibility-destroying error in a design review. Schema names MUST encode polarity: `voltage_v_phase_ab/bc/ca` for AC, `voltage_v_dc_bus` for DC. The v1 proto schema (`backend/telemetry_proto/v1/telemetry.proto`) enforces this structurally via `oneof topology { ac_three_phase | dc_unipolar }` — see `tests/test_telemetry_proto_schema.py::TestVocabularyFence`.

## 📊 CURRENT STATE (synced 2026-11-13 — RELEASE R1 delivered; blocks below this one are history)

```
RELEASE R1 — public full-app deployment (2026-11-13), branch
release/public-full-app, NOT pushed / NOT tagged at sync time:
  26f0318 Batch A  PyJWT declared (DC-EPMS-050) + session gate
                   (backend/auth/session_gate.py, DC_EPMS_REQUIRE_AUTH,
                   httpOnly cookie, DC_EPMS_PWD_<USER> overrides)
  e564246 Batch B  no-database mode: CMMS in-memory fallback +
                   /api/telemetry/latest simulator source
                   (backend/kpi_fallback.py)
  e0c8621 Batch C  Optimizer + Procedure Architect CSS (both had zero
                   rules), core/auth_gate.js (hash bypass), post-login
                   landing, labels, planned tags
  b2bab87 Batch D  demo_mode false (?demo=1 keeps the hackathon view),
                   requirements-minimal complete, honest stub texts,
                   docs/DEPLOY_PUBLIC.md, README 67 MW
Floors measured on Linux / Python 3.13 / no PostgreSQL (NOT yet
re-run on the Windows / 3.12 workstation):
  pytest 1645 passed (+76), 0 failed; 3 errors pre-existing in that
         environment (test_optimizer AST fixtures, pytest/py3.13) —
         re-check locally.
  vitest 651 passed / 34 files (+29).
Runtime additions: DC_EPMS_REQUIRE_AUTH, DC_EPMS_JWT_SECRET (existing),
  DC_EPMS_PWD_<USER>, DC_EPMS_CMMS_FALLBACK. See docs/DEPLOY_PUBLIC.md.
OPEN (operator decisions): DC-EPMS-043 anomaly counter saturates on a
  healthy plant; DC-EPMS-051 PUE advisory thresholds; -052..-055.
  Full list: CHANGELOG "Release R1".
RELEASE R2-A (same day, same branch): OT Security view replaces the
  Morpheus stub. backend/ot_security.py + GET /api/ot-security/posture
  (12 deterministic checks, read-only, no secrets in the payload) +
  views/ot_security.js. NO traffic inspection: reported as finding
  OT-NET-01. Floors after R2-A: pytest 1667 / vitest 680 (35 files).
  DC-EPMS-056: DEPLOY_PUBLIC.md gave a non-hex ledger key recipe (fixed).
RELEASE R2-C (same day, same branch): USD export replaces the
  Omniverse stub. backend/usd_export.py + GET /api/site/usd (+/summary)
  + views/usd_export.js. Static SCHEMATIC .usda (no coordinates in the
  site model, no live-link, no telemetry). Validated with usd-core;
  NOT opened in Omniverse. Floors: pytest 1705 / vitest 694 (36 files).
UPS + MV AUDIT (operator question): NOT complete. DC-EPMS-057 Phase 1
  sizing short ~6.7x per path (UPS 2.5 MW vs 16.76 MW); DC-EPMS-058 ATS
  and 480 V gensets upstream of the 27.5 kV transformer; -059 no MV
  switchgear / protection; -060 UPS B and XFMR B under-instrumented;
  -061 site metadata 40/56 MW. Roadmap track R1.2.
RELEASE R3-A (same day, same branch): Power Controls view.
  backend/device_control.py + GET /api/devices + POST
  /api/devices/{id}/authority|select|operate + views/device_control.js.
  SIMULATED devices (ups / ats / genset from the site model). Authority
  AUTO/REMOTE/LOCAL, select-before-operate (30 s), FACILITY_MANAGER
  from the session token, Forensic Ledger. No HAL binding. No agent may
  import the module (test fence, ADR-006). Floors: pytest 1751 / vitest
  717 (37 files). Open: DC-EPMS-063 OT Security does not inventory this
  surface; -064 shell not responsive; -065 /api/bms/write trusts a
  client-sent role. Design basis + findings on the operator's UPS 2N
  documents: docs/design/R3_POWER_CONTROLS_EVALUATION.md.
RELEASE R3-B (2026-11-14, same branch): closed plant design + MV
  switching safety + scenario library. config/power_plant.yml (8 x
  Trinergy 2500 and 9 x 2.5 MW gens at 13.8 kV per path, MV transfer;
  generators later 9 x 2.75 MW, DC-EPMS-066 / ADR-013)
  now drives the Power Controls roster (16 UPS, 2 MV transfer
  controllers, 18 generators); site_model.yml is NOT migrated
  (DC-EPMS-068). backend/mv_switching.py = pure interlock engine
  R1-R10 + forced procedures + two-person rule. backend/
  power_scenarios.py + config/power_scenarios/ = 8 sandbox scenarios.
  Routes /api/mv/*, /api/power-scenarios*. Floors: pytest 1800 /
  vitest 728 (37 files). Findings: DC-EPMS-066 generation has N but
  not N+1 once cooling is counted (21.5 MW vs 8 x 2.5 = 20 MW);
  -067 operator isolation rule counts IT load only. NOT done: arc
  flash, thermal model, protection, HAL. Roadmap R3-D / R3-E / R3-F.
RELEASE R3-C (2026-11-14, same branch): DC-EPMS-066 + -067 RESOLVED
  (ADR-013): 9 x 2.75 MW gens per path; generation floor = max(total
  path load, computed demand, 21.5 MW design total) drives R10 and the
  N / N+1 checks; one set per path out at a time. Generator ids are
  now genset_p_NN (same as the site model). DC-EPMS-068 IN PROGRESS:
  config/site_model_v2.yml + config/telemetry_mapping_v2.yml are
  GENERATED by scripts/build_site_model_v2.py (--check = drift fence)
  from site_model.yml + power_plant.yml. Runtime still loads
  site_model.yml. Inventory: docs/design/DC-EPMS-068_MIGRATION.md.
  Operator design docs live in docs/design/operator/. Proposed repo
  restructure mapped, not moved (docs/design/REPO_STRUCTURE_MAPPING.md).
  Floors: pytest 1826 / vitest 728 (37 files).
GO-LIVE (2026-11-14): master 696b66c pushed by the operator; Render
  dc-epms-pro.onrender.com runs it with the login gate ON (anonymous
  /api/* -> "authentication required"). DC-EPMS-071 RESOLVED (public
  /api/health reports absent subsystems as "disabled", no loopback
  URL). Windows floors: pytest 1832 passed / 8 skipped, vitest 728.
DC-EPMS-064 RESOLVED (2026-11-14, b101d1b): phone layout below 900 px
  (drawer nav core/mobile_nav.js, safe-area, 100dvh, 44 px targets),
  checked headless at 440 x 956 (iPhone 16 / 17 Pro Max); NOT yet on a
  real iPhone. Desktop unchanged.
DC-EPMS-068 lote A (2026-11-14, d90f4ef): DC_EPMS_SITE_MODEL runtime
  switch, legacy default; v2 verified (rebuild equality + validator)
  before load, unknown value fails closed; GET /api/site/model. NOT
  for the public host yet. Floors (Linux): pytest 1858 / vitest 742
  (38 files). Next: lote B = backend consumers on retired ids.
DC-EPMS-064 confirmed on a real iPhone by the operator.
DC-EPMS-068 lote B (2026-11-14, 56c7124): backend/site_roles.py
  resolves transfer / UPS blocks / utility transformer per path on
  both variants; power_chain_for, LOTO pillar 2 (single UPS block
  LOTO on v2 = PASS, legacy unchanged), warmup, copilot HLD mapping,
  CMMS seeder ported. HLD display keys left for the frontend lote.
  DC-EPMS-072 OPEN: 10 of 50 Phase 1 racks have a power chain.
  Floors (Linux): pytest 1886 / vitest 742. Under v2: 5 fixture
  failures (legacy ids). Next: lote C = frontend (node registry,
  power grid DAG, SLD with block LOD, topology), then procedures.
DC-EPMS-068 lote C1 (2026-11-14, 8fa0b96): Power SLD + What-If DAG on
  the closed design (mvtc_a/b replace ats_a/b; UPS bank 8 blocks and
  generator bus 9 sets with units_out / capacity / N / N+1;
  setUnitsOut in What-If). vitest 758 / 39 files. Next: lote C2 =
  topology HLD view, Mission Control, procedures + legacy-id fixtures.
SLD VIDA 1 (2026-11-14, 1ef07cf): core/power_flow.js (design-consistent
  drawn numbers), 52-U / 52-GM breakers, mv_swgr + usub nodes,
  animated flow by source, UPS bank block table in the asset panel.
  vitest 773 / 40 files. Optional next: vida 2 (event timeline in
  What-If, per-path status strip).
SLD VIDA 2 (2026-11-14, 3768abe): core/power_status.js, per-path status
  strip + clocked sequence of events (DAG diff) on the Power SLD.
DC-EPMS-068 lote C2 (2026-11-14, 4a862cc): topology labels, Procedure
  Architect presets from /api/site/model roles, legacy-id fixtures by
  role. Backend suite passes on BOTH models (1886 / 1886). vitest
  786 / 41 files. Remaining for -068: procedure YAMLs (operator
  review), simulator check of v2 points, v2 as default (8-14 h).
HMI H1 (2026-11-14, 0aeddff): ISA-101 style Power SLD. core/hmi_scheme.js
  = breaker convention (ansi default: red CLOSED / green OPEN, text
  state too); grey canvas, colour by exception, no animated dashes,
  static chevrons. vitest 794 / 42 files.
HMI H2 + H3 (78d3c23): 52-U / 52-GM interlock, unit-sub 52-P / 52-S
  (design lineup, not modelled), MV data tag P / Q / S / PF / kV / Hz
  labelled MODEL, battery 10 min spec.
HMI H4 (b1ad2c4): backend/alarm_engine.py + alarm_routes.py
  (/api/alarms, ack, ack-all; L1_OPERATOR; ledger ALARM_ACK) + banner
  on the Power view (live = backend, What-If = local sandbox).
  Floors (Linux): pytest 1904 / vitest 812 (43 files).
DC-EPMS-073 RESOLVED (2026-11-15, 5d7d397): core/plant_mirror.js maps
  GET /api/devices onto a copy of the DAG (power_grid.propagateStatic);
  LIVE drawing follows the Power Controls plant, What-If / Replay keep
  the DAG. Replay and N-1 shadow still read the DAG. vitest 823 / 44.
T1 + T2 TRAINING (2026-11-15, 61531a8 / 41911fe / a166776): plant gets
  utility loss + ANSI 27 trip (transfer state OPEN), AUTO sequence,
  START/STOP_GENERATORS, battery SOC + load-loss latch, UPS inverter
  fault, reset. backend/training.py + training_routes.py
  (/api/training/*, FACILITY_MANAGER, ledger) + config/training_drills
  DRILL-01..03. HMI: core/training_view.js coach, core/sbo_faceplate.js
  (SELECT -> EXECUTE from the SLD), core/control_room_audio.js (off by
  default). Rubric v1 is ours. Floors (Linux): pytest 1935 / vitest
  839 (45 files).
T3 (2026-11-15, 5cb337a / b4e47a6): closed transition = TRAINING MODE
  (off by default, outside the A3 design; 52-TIE rejected by the
  operator). Synchro model + ANSI 25 at EXECUTE, governor endpoint,
  DRILL-04, synchroscope in the faceplate. pytest 1943 / vitest 845
  (46 files). Next: T4 (PDF report, relay indicators); AI instructor
  needs a provider decision.
T3b (2026-11-15): sync-check supervised close (EXECUTE arms, server
  closes at computed window entry, 30 s timeout, /sync-cancel), window
  ETA in the faceplate, DC-EPMS-074 fixed (report SOE origin). Ledger
  has the arming, not the close instant. pytest 1953 / vitest 847.
UI-1 (2026-11-15): Power SLD at 100 % zoom. core/sld_viewport.js
  named views + wheel zoom + drag pan, viewport-height canvas, rail
  hidden on #power (body[data-route]), inspector toggle, drill HUD
  with ACK ALL. Phones unchanged. vitest 868 / 48 files.
RUBRIC v2 (2026-11-15): procedure_commands per drill (unplanned
  switching = violation, -10), holds -> REVERTED / restored steps in
  coach, report and SOE. Drills bumped. pytest 1958 / vitest 869.
T4 (2026-11-15): printable report (core/training_print.js, browser
  print to PDF) + report integrity block (ledger SHA-256); relay tags
  on the SLD (core/relay_tags.js: 27 / 25 simulated, 50/51 59 87T N/M).
  pytest 1958 / vitest 878 / 49 files. AI instructor still needs a
  provider decision.
L1 FIELD VIEW (2026-11-15): backend/mv_cubicle.py (52-U / 52-GM
  draw-out cubicles, C1-C8), POST /api/devices/{id}/field, field view
  core/field_switchgear.js (Layer 2 hardware look, ADR-014), DRILL-05.
  pytest 1985 / vitest 886 / 50 files. Next lots from the master spec:
  L2 transformer, L3 generator + fuel, L4 UPS bypass, L5 diagnostics,
  L6 oscillography.
L1b (2026-11-26): DRILL-05 v2 in OSHA 1910.147(d) order (lock, then
  release stored energy, verified against the eCFR); mechanical push
  buttons in DISCONNECTED. pytest 1986 / vitest 886.
L2 TRANSFORMER (2026-11-26, d872fd4 / 32cac4e, ADR-015): backend/mv_xfmr.py
  (52-T primary circuit switcher = model assumption, key chain K1 52-U ->
  K2 52-T -> DETC, 5-position DETC, 63 / 87T / 86T, 26 / 49 trips, fans,
  C57.91 Clause 7 form with typical constants, time x60). _incomer_live()
  replaces utility_ok in 52-U logic. POST /api/devices/{id}/xfmr, DRILL-06,
  field view core/field_xfmr.js, 87T chip live. Meta tag fix 251d865.
  Floors (Linux): pytest 2016 / vitest 896 (51 files).
L3 GENERATOR + FUEL (2026-11-26, 19a00d8 / 4da2bb2, ADR-016):
  backend/gen_fuel.py (ECS STOP/AUTO/RUN, e-stop, jacket heater + NFPA 110
  32 C, day tank floats 95/85/60/40/15, duplex pumps HAND-OFF-AUTO + 49/OL,
  duplex filter, basin float, 50,000 L bulk per path, Cummins DQLH fuel
  curve, time x30). Unavailable sets leave auto start / START / N+1;
  overload cascade (model). POST /api/devices/{id}/fuel, DRILL-07, field
  view core/field_gen.js. Floors (Linux): pytest 2038 / vitest 903 (52).
L4 UPS BYPASS (2026-11-26, ADR-017): backend/ups_bypass.py (Q1 / Q2 / Q4
  MIB / Q3 MBB / QF1 + padlock, SKRU two-key chain), _load_feed() drives
  battery / maintenance bypass / lost, POST /api/ups-systems/{path}/action,
  DRILL-08, field view core/field_ups.js. Floors (Linux): pytest 2058 /
  vitest 910 (53 files).
L5 DIAGNOSTICS (2026-11-26, bf614a5 / 9d38e26, ADR-018):
  backend/battery_room.py (4 x 40 VRLA jars, SB1-4 + padlock + mid-string
  link, IR scan, analyzer ohmic +30/+50 %, H2 EF-1/EF-2, alarm 1 % LEL,
  HIHI 25 % LEL) and backend/mv_wiring.py (F-1A utility sensing + 27,
  F-1B gen bus sensing, TB-1, multimeter). Inspections are "inspection"
  events. DRILL-09 hot jar, DRILL-10 false start. Field views
  core/field_battery.js, core/field_wiring.js. Floors (Linux): pytest
  2089 / vitest 925 (55 files).
L6 OSCILLOGRAPHY (2026-11-26, 4d16311 / a4077d6, ADR-019):
  backend/oscillography.py synthesises 3-phase records (MV bus, 480 V load
  bus) from plant state changes (collapse, open-transition gap 100 ms,
  static-switch notch 3 ms, sag, inverter-fault harmonics), IEEE 1159
  classes, COMTRADE C37.111-1999 ASCII. /api/oscillography/*, field view
  core/field_scope.js. Floors (Linux): pytest 2105 / vitest 934 (56).
AI-1 INSTRUCTOR (2026-11-26, e789253 / e6ae9f8, ADR-020): operator chose
  Meta Muse. backend/training_instructor.py + POST /api/training/debrief:
  post-drill debrief EN / ES, muse-spark-1.3 via MetaProvider, deterministic
  fallback (no key / cap / error), name scrubbed, citation guard, cache,
  META_INSTRUCTOR_DAILY_CAP default 20. Coach EN / ES buttons. Tested with
  a fake provider only. Floors (Linux): pytest 2115 / vitest 939 (57).
FIX (2026-11-26, 8a61eba / c0baa8f): live debrief hit Meta 404; provider
  now shows Meta's error text; deterministic FAIL debrief lists missing
  steps; field views FIT / MEDIUM / LARGE text size (localStorage
  dcepms.field.size). pytest 2117 / vitest 941 (58 files).
3D HALL TRACK lote 1 (2026-11-26, b3c1ae9 / ab7cad2, ADR-021): Building D
  800 VDC design model. config/design/building_d.yml = inputs only;
  backend/design_model.py sizes 2N end to end (24 rectifiers, 40
  busways 5,000 A, rack feeds 250 A / SSCB 315 A, BESS 7.5 MWh per path,
  42 x 3.2 MW gens, 80 MVA step-up 1+1, 30 CDUs), checks, hall layout
  in mm; GET /api/design/building-d[/racks[/{id}]]. Values tagged
  DESIGN / MODEL. DC-EPMS-075 (Phase 1 DLC flow) and -076 (site_model
  Building D stale) open. Commits now pass pre-commit hooks, no
  --no-verify. pytest 2126 / vitest 941.
3D HALL lote 2 (2026-11-26, 41e3b33, ADR-022): views/hall3d.js +
  core/hall3d_model.js (pure geometry), route #hall-3d. Instanced racks
  + cutaway, 800 VDC busways (flow texture + UnrealBloom), tap-offs,
  DLC headers, CDUs. three r166 addons vendored (three@0.166.0), vendor
  dir excluded from pre-commit. pytest 2127 / vitest 952 (59 files).
3D HALL lote 3 (2026-11-26, 5dae0e3, ADR-022): live Building D channels
  (main_bus_dc_d / mv_rectifier_d / sscb_d_01 / bess_d_01), per-rack MODEL
  load, bus band vs 640 / 840 V, rack click panel, 3 callouts in a screen
  lane with SVG leaders, 14 s tour, quality governor (30 fps floor).
  pytest 2127 / vitest 959 (59 files).
LOTS 4-7 (2026-11-26): d0a7c8e ADR-021 rev 2 sized upward (BESS 10 min /
  15 MWh per path, recharge as load, min_unit_margin 0.05: 28 rect, 48
  gens 8.6 %, 40 CDUs) + DC-EPMS-075 RESOLVED (README / corpus 40 -> 100
  L/min, thermal doc capacity fixed); 1df46ae 3D 2N path what-if
  (pathScenario, sandbox); 26e59e3 DC-EPMS-076 step 1 (path B mirror of
  the Building D DC side, 118 components, load_share 0.5, 3D shows A / B
  live). Format-only commits d762187 / 085f0e3 / b82ff53 so hooks pass.
  pytest 2129 / vitest 965 (59 files).
LOTS 8-10 (2026-11-27): cbabb2c ADR-021 rev 3 (13.8 kV gen bus split in
  2 sections per path x (12+1) = 26 per path / 52 total, section bus
  1,492 A of 2,000 A = 75 %; correction: rev 2 "93 %" compared the
  required rating, real load was 75 % of 4,000 A); 8b1b674 DC-EPMS-076
  step 2 (What-If DAG + Power SLD draw Building D as 2N: path B nodes
  *_d_b, RPPs fed by both buses, one path out = warning; node registry
  '!' exclusions + '_'/':' boundary; D-A / D-B labels, BESS 15 MWh);
  88fd7ac DC-EPMS-072 RESOLVED (one busway per row per path, all 50
  Phase 1 racks 2N, busways 2,500 A, RPP-A1/B1 5,400 kW, RPP-A2/B2
  3,600 kW at the 80 % rule; components 124 / v2 188). pytest 2135 on
  legacy AND v2, vitest 969 / 60 files (Linux).
LOTS 11-13 (2026-11-27, ADR-023): dde01c7 style + mypy fixes on four
  pre-hook files (alarm_engine, training, device_control, test_training;
  AST identical except type coercions). 7ae9279 backend/bldg_d.py =
  simulated Building D plant per path (35 kV utility, per-path farm,
  rectifier input + 14 modules, bus main SSCB, 800 VDC unipolar bus,
  BESS); racks share by capability (rectifiers first, BESS covers the
  rest), farm load acceptance 2 MW/s MODEL, latched hall load loss.
  DeviceController gets 8 devices (paths da / db) when built with
  building_d params; POST /api/bldg-d/inject; telemetry simulator
  set_state_overlay pins Building D channels to the plant; alarms
  BLDG_D*; DRILL-11 farm auto OFF, DRILL-12 800 VDC bus fault, DRILL-13
  load step on the farm with BESS open. 2be94f2 frontend: phase2_live.js
  live SLD numbers, plant mirror drives the Building D DAG, faceplate on
  rect / SSCB / BESS / farm with bench injections, Power Controls
  BLDG D-A / D-B tabs, standby farm no longer painted critical.
  Floors (Linux): pytest 2164 / vitest 986 (61 files). Live: DRILL-12
  PASS 100 x3, DRILL-13 PASS 100.
LOTS 14-15 (2026-11-27, ADR-023 addendum): a779882 plant rectifier
  groups = 2 sections x 7 x 5 MW, 6 required each (UNIT_OUT_S1/S2,
  UNIT_IN_S1/S2), farm 2 x 13 (12 req) + step-up 2 x 80 MVA 1+1 in
  Params. c1bdd43 SLD + What-If: one farm per path (gen_farm_d /
  gen_farm_d_b, own sections + step-up, started by its own utility),
  sizing from core/bldg_d_design.js fenced by test_bldg_d_design_js.py
  (26 sets per path), old N+2 heuristic no longer drawn; expanded farm
  = 26 cubicles + collector (section-to-step-up ties not defined in
  ADR-021). DC-EPMS-077 OPEN: test_anomaly_log_trim_is_constant_time is
  timing-flaky in full suite runs (passes alone). Floors (Linux):
  pytest 2169 / vitest 997 (62 files).
NEXT: operator fps check on the G14, DC-EPMS-068 closing lote,
  DC-EPMS-057 UPS sizing in site_model, DC-EPMS-077, farm telemetry
  component for path B. Meta debrief 404 still to confirm on Render.
Hackathon (Oct 26 - Nov 4): MOP Verification submitted 2026-11-03;
  that work predates this block and lives in README + git history.
```

## 📊 PREVIOUS STATE (synced 2026-06-12 — EDGE TRACK PHASE 2 DELIVERED; operator pivot to core dev)

```
HEAD:  EDGE TRACK PHASE 2 (2026-06-12, operator GO "punto 1, gateway-rs
       fase 2" after pivoting from demo polish to core/operations
       development). The field-edge loop is CLOSED live:
         modbus-sim --Modbus TCP--> gateway-rs --v1/HTTP--> backend
       * ed0b3b8 Batch A — real Modbus TCP client (rmodbus sans-io over
         tokio) + register-map gateway.toml + bench modbus-sim server
         (real protocol, synthetic values, quality=simulated honest).
         tonic REMOVED: canonical proto has no service; gRPC = RFC+ADR.
       * e6036e4 Batch B — canonical v1 envelopes (prost compiles the
         operator-approved .proto READ-ONLY; dc samples can only build
         the dc_unipolar arm — fence by type construction); NEW kind
         temperature_dlc_supply ships the RFC-3.4-mandatory ATD;
         framed HTTP egress with drop-and-continue. 19 cargo tests.
       * 4349642 Batch C — POST /api/telemetry/ingest/proto (mirror
         parser, whole-batch rejection) + EdgeChannelStore + GET
         /api/telemetry/edge. LIVE E2E: 28 envelopes / 0 rejected /
         4 channels, fence intact Rust->wire->Python. pytest 1443.
       Next edge bites: TimescaleDB persistence -> Kalman admission ->
       HMI surface -> real-PLC profile. Core-gap ranking: #2 platform
       ops (supervised service + TLS + metrics), #3 Alarm Storm ISA
       18.2. MVP S5 (feature freeze) queda en pausa por decisión del
       operador (sin narración de demo).
       Previous HEAD — MVP S4 — BUG CLOSEOUT (2026-06-12, same day as Epic 5 closure):
       reality check found T1.6 already delivered (ebefdb6) and 2 of 4
       E2E WARNINGs already closed but unrecorded. Delivered:
       * 07efabc DC-EPMS-TEST-01 — overview.test.js fetch leak fixed.
       * 441fea2 DC-EPMS-029c — SHI rollup reacts to ALL SIX LOTO
         types: baseline recalibrated to unit-level physics (was
         masking deltas at SHI 0.54), heat_rejection gains SPOF +
         condenser_water_envelope checks. pytest 1416 -> 1429.
       * E2E WARNING triage closed in the audit doc (F3-4/F3-5
         statuses corrected; only F2-3 remains, intentional).
       S4 fully closed ~3 weeks ahead of plan. NEXT = S5 FEATURE
       FREEZE scope: T1.1 Mission Control eyeball validation,
       DEMO_SCRIPT v5, replay_demo refresh, full regression,
       tag v1.0.0-rc.
       Previous HEAD — EPIC 5 SPRINT 3 — E5.F + E5.G (2026-06-12, commit 3269ae9):
       reality check revealed Epic 5 Sprints 1+2 AND E5.E were already
       on master since 2026-05-23 (0aa9e6b3 / 5b55111 / c1d334a) —
       the v11.18 plan's S3/S4 windows assumed them pending. This
       session completed the in-flight Sprint 3 working-tree diff
       with its missing test artifacts and committed:
       * E5.F OptimizerConfig inspector — config_snapshot() serialises
         every UPPER_CASE control-law threshold + PUE target +
         surfaces; GET /api/optimizer/config (read-only per ADR-006,
         503 when DC_EPMS_OPTIMIZER_ENABLED default-OFF); collapsed
         "Config & Bounds" panel, human-readable units (900 s = 15 min),
         lazy fetch on open.
       * E5.G rejection-reason analytics — pure client-side word/tag
         clustering over the E5.B approval feed; gated <10 rejections;
         ES/EN stopwords; operator-authored reasons escaped (S-SEC-01).
       Live smoke per S-RUNTIME-01: fresh boot (components=113),
       /api/optimizer/config -> 503 default-OFF on the wire; the
       200-enabled posture covered by TestClient with service wired.
       EPIC 5 IS NOW CLOSED COMPLETE (E5.A-E5.G). MVP runs ~3 weeks
       ahead of plan; S4 remaining scope = bug closeout only (T1.6,
       DC-EPMS-029c, DC-EPMS-TEST-01, E2E WARNING triage).
       Previous HEAD — MVP S2 BACKEND GROUNDING (2026-06-11, same session as S1,
       executed ahead of schedule under the blanket GO):
       * 3c0a2a3 S2-A: gen_farm_d + mv_bus_d + stepup_xfmr_d join the
         site_model.yml graph (Path D standby generation; 110 -> 113
         components; registry rows gain real graph ids).
       * 92f3fd9 S2-B: Phase 2 DESIGN-sim telemetry — 6 new generator
         types (utility_intake metadata-keyed 27.5/35 kV, mv_rectifier,
         sscb, dc_bus voltage_v_dc_bus, bess, genset_farm dead-bus
         standby) + dc_bus_sag anomaly + Kalman calibration for 9 new
         metrics. Live channels 238 -> 281.
       * 66288d4 S2-C: What-If DAG + N-1 Shadow extended to Building D
         (farm auto-run on utility-D loss, mvrect 2-input merge, hall_d
         as N-1 load; sscb_d/dc_bus_d = critical, util_d = warning).
       * 63bb9f0 smoke tool: scripts/smoke_phase2_channels.py — live
         SSE PASS (281 channels, vocab fence clean), boot verified
         per S-RUNTIME-01 (knowledge_graph components=113).
       Earlier same day — SLD REENGINEERING A-C. Root cause of "no veo las
       miniaturas" was structural: #view-power booted into the 2.5D
       iso stage, which carried ZERO Phase 2 / 50 MW content.
       * 345e098 Batch A: iso stage RETIRED (power_ups_iso.js +
         power_cam.js deleted, -851 LOC). Flat registry-driven SLD =
         the ONE Power surface; live Kalman severity finally paints
         it (it previously painted only the iso blocks). SLD-R1
         regression fence: farm + Phase 2 asserted on the DEFAULT
         surface after initPowerView().
       * cf0c331 Batch B: genset farm LEVEL-OF-DETAIL. LOD 0 =
         honest switchgear-lineup block at fit-width (count/rating/
         N+2/farm MW from power_budget.js, state summary, expand
         hint). LOD 1 = click -> viewBox focus + one REAL cubicle
         per unit (ANSI 52, gen glyph, G01..G22, rating, NFPA 110
         state strip). farmUnits() roster = single source.
       * a6eecd1 Batch C: S-VISUAL-01 visual-closure gate (registry
         32 skills / 15 categories) + preview tool renders the
         DEFAULT surface first + farm LOD 1 section.
       MVP PLAN S1-S6 APPROVED (operator: "aprobamos todo") -- see
       ROADMAP-V11.md v11.18. Decisions: iso retired (not demoted),
       Epic 5 complete (3 sprints), edge/ OUT of MVP unless the A3
       manifest lands before S3. NEXT: S2 = Bloque 3 backend
       grounding (farm into site_model graph + Phase 2 design-sim
       telemetry channels + DAG/N-1 over Building D).
       Previous sync 2026-06-10: (a) repo hygiene -- ruff gate fix acf00b9, root
       batch-era artifacts archived ca31e09, demo runbooks 9abd84a,
       doc-syncs 585763f/1859aee/bf16ca1; (b) DIAGRAM REBUILD
       Batches 0-5: shared diagram kit + canonical node registry
       0b3726f, Power SLD + Phase 2 800 VDC branch 9b99b18, Cooling
       P&ID + availability DAG b9787db, registry-driven HLD (static
       SVG retired, 480VDC vocab fix) de00cc2, site-graph live
       severity + SLD cross-link 84c1336, Power & UPS engineering
       detail (NFPA 110 genset sequence, IEC 62040-3 UPS modes)
       66d9eb2; (c) Batch 6 closure: ADR-012 + S-DIAGRAM-01 +
       preview tool. Stable baseline =
       v0.13.0 "Proactive Edge" (2026-05-19). Post-v0.17.0 work delivered:
       * Epic 1: full 4-agent fleet LLM-augmented + multi-agent façade.
       * Epic 2 (v0.13.0): "The Optimizer" proactive edge-agent (2.A-2.E).
       * Epic 3 (3.A + 3.C): Capacity Planner + Carbon/Grid agents → 6-agent fleet.
         3.B (OT Security via Morpheus) deferred pending GO.
       * Epic 4: Forensic Ledger (HMAC-chained, append-only) + Proposer-chain
         closure + Rollback Harness. ADR-011. S-LEDGER-01 + S-PROPOSER-01.
       * Epic 6 (13 atomic commits): 23 canonical MOP bodies + richer-template
         adoption + 6-vector risk taxonomy + parameterized-abort HARD_STOP +
         Library Pre-seed + Cuatro Ojos alignment.
       * v0.17.0: Life Safety + Combustible asset categories (6 new MOPs).
       * Gentle IA Bloque 4 cerrado: H13 Apply Continuity (5e35dfc),
         H16 Skill Resolution Feedback (8682fdf), H06 Phase DAG (1b26786).
       * Epic 8 (7 commits): canonical v1 telemetry.proto + schema invariant
         tests (37) + generated Python stubs + pipeline-to-proto adapter
         (34 tests) + SSE endpoint /api/telemetry/stream/proto (12 tests).
         Live smoke: 243 envelopes/tick decoded clean, vocab fence preserved
         through wire, ~93 Kbps wire util at dev scale.
       * Epic 9 (2 commits): BB84 educational QKD simulator + Forensic Ledger
         provenance + HMI. 28ca649 chore boot-stability (starlette<0.39 pin
         to match FastAPI 0.115, agent_copilot lifespan migration, protobuf
         excluded from ruff). 948f33c feat: backend/crypto/bb84_core.py +
         backend/services/qkd_service.py + ForensicLedger qkd_provider
         protocol + /api/qkd/status endpoint + frontend views/quantum.js
         (QBER badge, pool stats, audit table). Honest framing preserved
         throughout (educational simulator, not a real quantum channel).
       * Epic 10 (4 commits): backend IAM core (4 roles L1_OPERATOR /
         L2_TECHNICIAN / SAFETY_OFFICER / FACILITY_MANAGER, stateless JWT
         HS256, PBKDF2-SHA256 pwd hashing, login endpoint) 5a8252e;
         Maker-Checker dual-JWT enforcement on procedure sign (distinct
         SAFETY_OFFICER subs + content-sha gate, 409/403) a68381e; frontend
         login + auth gate + API middleware 58f648a; QKD-gated signing UI
         (blocks firmas when QBER >= 11%) b186bb3. Backward-compatible with
         the pre-Epic-10 body-only sign path. Pushed to origin/master.

Tests:   backend 1443 passed (edge ingest +14; 029c +13 physics
         sensitivity; E5.F +2 config inspector; S2 +5 design-sim;
         Epic 10 +60; incl. 7 PG integration) — full pytest ~70s,
         0 fail, 5 deselected (slow/FAISS).
         edge/gateway-rs: 19 cargo tests (16 lib + 3 integration over
         a real TCP socket) + clippy clean.
         frontend 523 vitest passed across 31 files (SLD Reengineering
         -> 500: SLD-R1 default-surface fence + SLD-R2 farm LOD;
         MVP S2-C -> 513: Building D DAG + N-1 coverage;
         Epic 5 Sprint 3 -> 523: E5.F render/units/postures/XSS +
         E5.G empty/sparse/dense/pure-fn/XSS).
         GraphRAG: 14 knowledge documents at boot (+2 Q-state track:
         galaxy-vx-internal-oneline, genset-farm-mv-paralleling).
         BMS catalog: 62 tags (+10 PWR.UPS_x.Qn_POS breaker positions).
         Architect library: 29 catalog MOPs pre-seeded, all audit=APPROVE.
         Skills registry: 32 explicit skills across 15 categories
         (S-VISUAL-01 added: visual closure on the DEFAULT rendered
         surface, never on markup strings alone).
         ruff: 0 violations in backend/ (generated protobuf excluded).

Perf baseline (AMD Ryzen + Win11):
  Numba JIT cold compile     : 4.8 ms
  Hot compute() / 238 channels: 5.11 ms / window
  Per-step Kalman             : 4.3 µs

Runtime (since 2026-12-08, K1e):
  full stack = Podman twin in deploy/dc-twin-infra (quadlets inside the
               Podman machine dc-twin; TimescaleDB, backend, Nginx on
               127.0.0.1:8080, Ollama, OT bridge). See its README.
  native     = `python backend\main.py` on :8080 for quick work; runs in
               no-database mode (DC-EPMS-071). The old Docker containers
               epms-db / epms-backend are retired.

V9 scope = feature-complete. Live backlog = docs/ROADMAP-V11.md (locked 2026-05-10).
```

## 🏗️ ARCHITECTURE (high-level)

```
backend/                     FastAPI + asyncpg — ~50 endpoints
  main.py                    central hub, ~50+ endpoints, lifespan boot
  physics_engine.py + physics/   facade + 4 modules (it_thermal, mechanical, electrical, heat_rejection)
  agent_*.py                 Sprint 10.1 multi-agent façade (6 agents + Safety Officer veto)
  agents/procedure_architect.py  H13 Apply Continuity wired
  agent_continuity.py        H13 CheckpointStore (JSONL append-only)
  skill_audit.py             H16 commit citation auditor + CLI
  phase_dag.py               H06 PhaseTracker + enforce_phase_dependency decorator
  procedure_engine.py / witness_engine.py / procedure_generator.py
  cmms_*.py                  Sprint 6 CMMS Core (91 assets)
  loto_auditor_*.py          6-pillar validator
  telemetry_simulator.py / telemetry_pipeline.py / cyber_physical_tools.py  Sprint 5 Kalman
  telemetry_proto/v1/        Epic 8 canonical wire format (.proto + _pb2)
  telemetry_proto_adapter.py Epic 8 pipeline → strict-SI envelopes
  telemetry_proto_stream.py  Epic 8 SSE encoder
  ledger/                    Epic 4 Forensic Ledger (Epic 9: qkd_provider seam)
  crypto/                    Epic 9 BB84 educational QKD simulator
  services/                  Epic 9 QKDService pool + status payload helper
  optimizer*.py              Epic 2 Optimizer + approve/reject routes
  graphrag_*.py / rag_service.py / knowledge_graph.py
  database.py / bms_connector.py / metrics_router.py
  migrations/                SQL migrations (apply with psql + restart)
  hal/                       Cummins, ASCO, Russelectric adapters
  mcp_server.py              Claude Desktop stdio subprocess
frontend/                    Fully modular ES (T2.1 closed; Diagram Rebuild 2026-06-10)
  index.html + assets/js/main.js  single ES-module entry
  assets/js/core/            router, bootstrap, telemetry_engine, hermes_events, ...
    diagram_kit.js           ADR-012 shared symbols/wires/legend/severity (orthoPath throws on diagonals)
    node_registry.js         ADR-012 canonical asset identity (SLD<->topo<->graph<->Kalman prefixes)
    power_grid.js            electrical DAG (NFPA 110 genset sequence, IEC 62040-3 UPS modes)
    cooling_grid.js          hydraulic availability DAG (N+1/2N peer degradation)
    asset_engineering.js     per-asset engineering sections (UPS mimic, genset phase strip, ...)
  assets/js/views/           12 views (overview, mission_control, copilot, bms, loto, ...)
config/
  site_model.yml             110 components, 91 locations
  telemetry_channels.yml     per-channel R/Q/F (Sprint 5 C3)
  procedures/                executable MOP YAMLs
  knowledge/                 GraphRAG markdown corpus
  .env                       PG creds (gitignored — see DC-EPMS-DB-001)
data/chroma_db/              20-doc 4-tier ChromaDB corpus
tests/                       1288 backend tests + 313 frontend vitest
docs/
  adr/                       ADRs (MADR format; ADR-011 ledger, ADR-012 diagram kit + node registry)
  ROADMAP-V11.md             live backlog (v11.7, 2026-05-19)
  rfc/                       telemetry v0.9 historical + v1 sizing+OCP RFC (Epic 8)
  skills/skill-registry.md   30 skills across 13 categories
  skills/agent-harness-registry.md  Gentle IA 30-harness master registry
  engram/main-context.md     architectural state snapshot
```

### Key endpoints (~50 total)

- **Health + telemetry**: `/api/health`, `/api/telemetry`, `/api/telemetry/stream` (JSON SSE), `/api/telemetry/stream/proto` (Epic 8 v1 proto SSE).
- **Site model**: `/api/site/components`, `/api/site/loto-impact/{id}`, `/api/site/health`.
- **GraphRAG**: `/api/graph/query`, `/api/graph/loto`, `/api/graph/upstream`.
- **RAG**: `/api/rag/query`, `/api/rag/docs`.
- **LOTO Auditor**: 4 endpoints under `/api/loto` (audit / get / markdown / recent).
- **Procedures**: `/api/procedures*` + Procedure Generator routes (SOP/MOP/EOP/EMP).
- **CMMS**: `/api/cmms/draft`, `/api/cmms/drafts/{id}`, `/api/cmms/approve/{id}` (SME_L6 RBAC).
- **Witness**: `/api/witness/sign`, `/api/witness/drafts`.
- **Ledger**: `/api/ledger/entries`, `/api/ledger/verify`, `/api/bms/write` (chained), `/api/bms/revert/{id}`.
- **QKD (Epic 9, educational)**: `/api/qkd/status` (pool depth + QBER + recent audit; HMI surface in `views/quantum.js`).
- **Optimizer**: queue + `/api/optimizer/approve|reject` (SME_L6 RBAC).
- **Agent Copilot**: `/agent/stream` (SSE).
- **Hermes EDA**: `/api/hermes` (WebSocket, multiplexed: telemetry + alerts + consensus).
- **MOPs**: `/api/mops` + `/api/mops/{doc_id}` + `/api/mops/generate`.

### LOTO Auditor 6-Pillar (all green)

| Pillar | Function | Status |
|---|---|---|
| 1 | Topology + GraphRAG impact radius | ✅ |
| 2 | Redundancy 2N validation | ✅ |
| 3 | Capacitor discharge per NEC 460.6 | ✅ |
| 4 | Witness Gate per CSA Z462 | ✅ |
| 5 | Cooling chain check | ✅ |
| 6 | PPE matrix per NFPA 70E | ✅ |

## 🐛 BUGS REGISTRY — open / deferred only

(Closed bugs are in git history. The full closed list lived in the pre-2026-05-27 CLAUDE.md if needed.)

- **DC-EPMS-TEST-01** (RESOLVED 2026-06-12, `07efabc`) — overview.test.js fetch leak: blanket ok:false fetch stub in the fixture; clean in isolation, floor unchanged.
- **DC-EPMS-029c** (RESOLVED 2026-06-12, `441fea2`) — SHI rollup now reacts to ALL SIX LOTO types. Two stacked defects: (1) steady-state baseline carried site-level magnitudes against unit-level physics models (pre-failed 4 checks, SHI 0.54 floor masked every delta under min() rollup) — recalibrated from the modules' own curves, baseline SHI = 1.0 with a regression fence; (2) heat_rejection blind to redundancy loss + condenser temp — Check 5 flags unit-offline-under-load (SPOF) and new Check 6 `condenser_water_envelope` (warn 34 C, CRITICAL at 40 C trip). +13 tests.
- **E2E audit WARNING-tier findings** (TRIAGE CLOSED 2026-06-12) — all 4 WARNINGs verified closed with commit evidence (F1-1, F3-6 v0.17.0; F3-4 `d3e333e` + Epic 10 IAM; F3-5 `5ed2409` sanitize.js + S-SEC-01) except **F2-3** (`write_procedure_yaml` production-orphan — intentional until a draft store lands, post-MVP). Closure table updated in `docs/audit/E2E_Security_Orphan_Audit.md`.
- **TODO(asset-manufacturer-migration)**: S-VENDOR-EATON-01 string-matches context for "eaton" today. Next sprint should add `Asset.manufacturer` to `backend/cmms_models.py` for deterministic lookup. Tracked in `backend/agents/procedure_architect.py`.
- **DC-EPMS-036** (RESOLVED 2026-05-28) — venv contamination. An uncommitted langchain-1.x / crewai / instructor experiment (parallel to the still-uncommitted `package.json` JS deps `@anthropic-ai/sdk` + `@langchain/anthropic` + `langchain`) pip-installed `langchain-core 1.4.0` **violating the pyproject pin `<0.3.0`**, which dragged in `chromadb 1.1.1` + `transformers 4.57.6` and downgraded `protobuf` to 5.29.6. Two failures resulted: (a) Epic 8 proto stubs (gencode 6.31.1) refused to import under protobuf 5.29.6; (b) `from transformers import GPT2TokenizerFast` (via nemoguardrails + incompatible langchain-core) hung past the 30 s `pytest-timeout`. **Fix**: forensic backup (`pip freeze` + `chroma_db/` copy → `logs/env-rollback-20260528-210919/`), `pip install -e .[all]` to restore pyproject baseline (chromadb 0.5.18, langchain-core 0.2.43, pydantic 2.9.2), uninstall orphans (crewai*, instructor, langchain-anthropic, langchain-protocol), bump `protobuf` to 6.33.6 (resolver floated otel up to 1.42.1). `pyproject` now pins `protobuf>=6.31.1,<7` to prevent recurrence. `pip check` clean; suite restored to 1409/368. The JS counterpart (`package.json` deps `@anthropic-ai/sdk` + `@langchain/anthropic` + `langchain`) was reverted 2026-05-28 — zero frontend usage, Node libs incompatible with the static-ESM frontend, no bundler — so nothing to rescue. Fully closed.

## 🗺️ ROADMAP

**V9 scope is feature-complete** (tags `v0.5.0` → `v0.10.13` + Epics 1-6 + 8 + v0.17.0). Live backlog: `docs/ROADMAP-V11.md` (v11.7).

Delivered headline tracks: Sprint 5 telemetry+Kalman, Sprint 5.5b PUE physics, Sprint 6 CMMS Core, Sprint 7.1 Tech Assist, Sprint 9.1 predictive WO, Sprint 10.1 multi-agent + Safety Officer veto, HMI Tier A/B/C polish, B1 Mission Control (three.js), 2.5D isometric SLD + DAG engine, SCADA asset panel, ProcedureGenerator (dual-graph taxonomy, micro-LOTO, hyperscale RBAC), Hermes WS EDA plane, CET-gated edge healing, Optimizer (Epic 2), Capacity Planner + Carbon/Grid (Epic 3), Forensic Ledger + Proposer-chain (Epic 4), Procedure Architect catalog + richer-template (Epic 6), Gentle IA Bloque 4 (H06/H13/H16), Epic 8 telemetry v1 wire format, Epic 9 BB84 educational QKD + Ledger provenance seam.

**Deferred → V11**: DPO edge-healing revival, Alarm Storm Mitigation (Bayesian correlation), EOP Abort <100 ms (async event bus), demo recording + DEMO_SCRIPT v5.

## 🛠️ TOOLING CONSTRAINTS

- **Hardware**: ASUS Zephyrus G14, AMD Ryzen, RTX 3060 6GB, CUDA 13.2, Windows 11 + WSL2 + Docker Desktop.
- **Python**: 3.12.10, venv at `C:\dev\DC-EPMS_PRO\.venv`. Activate: `.\.venv\Scripts\Activate.ps1`.
- **LM Studio**: gemma-4-e2b-it on `127.0.0.1:1234`.
- **TimescaleDB**: inside the Podman twin (`dc-twin-tsdb`, internal network, no published port). The old Docker container `epms-db` was retired in K1e (2026-12-08); the native backend runs in no-database mode.
- **FastAPI backend**: the twin's `sim-engine` behind Nginx on 127.0.0.1:8080, or native via `python backend\main.py` (no database). Never both at once: same port. `scripts/start.ps1` bootstraps venv + native backend.
- **Claude Desktop**: MCP server `dc-epms-pro` (stdio).
- **Libraries**: NetworkX 3.6.1, FAISS 1.13.2, sentence-transformers 3.2.1 (lazy-loaded), ChromaDB persistent client at `data/chroma_db/`, grpcio-tools 1.80.0 (Epic 8 stub regeneration).
- **pre-commit installed**: commit WITH the hooks, never `--no-verify` (project instructions, section 9). If a hook modifies files, re-add and commit again.

**Critical operational notes**:
- The old Docker containers (`epms-backend`, `epms-db`) are retired (K1e). If they still exist on a machine, `docker stop epms-backend epms-db`: `epms-backend` auto-restarts and steals port 8080.
- FAISS has AVX2 access violation on AMD Ryzen + Windows (DC-EPMS-001). Mitigated via `not slow` markers.
- Epic 8 stub regeneration: `.\scripts\gen_telemetry_proto_stubs.ps1` (worktree-aware, installs grpcio-tools on demand).

## 🎓 WORKING STYLE — "Fine Tuning Quirúrgico" (non-negotiable)

1. **Never assume defaults silently** — surface every decision with explicit rationale and reality check before coding.
2. **Reality check over hype** — if it's not demonstrable on a 6 GB RTX 3060 laptop, say so and propose what IS demonstrable.
3. **Approve-then-execute** — present plan in clear bullets, wait for explicit "GO" (Wilmer says "GO" / "approved" / "luz verde") before generating code.
4. **Atomic batches** — break sprints into 2-3 batches per session, each independently validatable.
5. **Defensive coding** — backup files (`.bak_pre_*`) before patching, AST validation before disk writes, syntax checks before tests.
6. **Honest scope** — 6 weeks means 6 weeks. No padding, no hidden buffers.
7. **ADRs** — significant decisions get ADRs in MADR format under `docs/adr/`.
8. **Tag is not closure** — verify with `git log --oneline --decorate -n 5` that the tag points to a NEW commit, not the predecessor.

## 🔒 V9 AI-FACTORY SPEED PROTOCOL (5 rules — default mode)

1. **Ingesta Total**: every response begins from a conscious read of project state (current bugs, decisions, container state, test count, latest commit hash). No cached assumptions.
2. **Migración CLI**: every multi-step operation gets a PowerShell or Python orchestrator. No copy-paste of 20-line snippets.
3. **Multi-Agente Lógica + QA**: every code artifact comes with its test artifact in the same turn. Tests are not deferred.
4. **Grounding Forzado**: architectural decisions cite the standard, the file path, and the specific section. No vague hand-waves.
5. **CI/CD LOCAL**: all validation is local. ZERO `.github/workflows/`. Edge-first autonomy means no cloud CI dependency.

## 🛡️ HYPERSCALE OVERRIDE PROTOCOL (7 rules)

When Wilmer initiates `[SYSTEM OVERRIDE: HYPERSCALE DEVELOPMENT MODE INITIATED]`, standard limits suspend:

1. **Zero-Placeholder Policy**: NO `pass`, `TODO`, "agrega tu lógica aquí". Production-ready even if 800+ lines.
2. **Deep Chain of Thought**: open `<architecture_analysis>` block before any code, exhaustively analysing physical dependencies (Thermodynamics, 800 VDC), 2N redundancy impact, race conditions.
3. **Multi-Agente Full Stack Delivery**: single turn delivers core code + integration tests (pytest + fixtures) + local PowerShell injection script.
4. **Defensive Coding Agresivo**: industrial-grade exception handling. Assume network failures and hardware degradation.
5. **Silencio Administrativo**: text outside code blocks limited to architectural decisions (ADRs) and reality checks.
6. **Documentation Drift Prevention**: auto-update CLAUDE.md if work alters architectural baseline.
7. **Honest Tech Debt Registry**: every batch closure generates DC-EPMS-NNN entry if any check failed during execution. Pre-commit failures, partial commits, false [OK] reports — all get tracked.

## ⚠️ POWERSHELL PRE-DELIVERY RULES (13 + ASCII-only)

Hard rules for every PowerShell artifact, distilled across Batches 1+2+3+3.5+5 and Camino 1:

1. **No `<` or `>` chars** inside double-quoted strings. PowerShell parses as redirection operators. Includes `->` arrow notation.
2. **No em-dashes anywhere** in PowerShell code. Replace with hyphen-minus or remove.
3. **No double-dash word starting tokens** in argument-like positions inside strings.
4. **Variable colons escape with backtick**: write `` `$variable: `` not `$variable:`.
5. **No `python -c` heredocs** with embedded code. Always write a `.py` file and invoke it.
6. **Wrap native command invocations** with `$ErrorActionPreference = 'Continue'` when stderr might be non-error (git, docker).
7. **AST-validate Python before disk write**, TOML-validate `pyproject.toml` before disk write.
8. **Validate $LASTEXITCODE before declaring [OK]**. Warning text on stderr can be misinterpreted as success.
9. **ASCII-only commit messages**.
10. **Use `Convert-Path` or `Get-AbsolutePath`** for .NET I/O calls. `[System.IO.File]::*` resolves relative paths against system PWD, not PowerShell CWD.
11. **`String.Replace`, NOT `[regex]::Replace`** when replacement contains `$N` patterns (interpreted as RegexOptions enum, breaks).
12. **Use UTF8NoBOM encoding** when writing Python files. `Set-Content -Encoding UTF8` preserves BOM; use `[System.IO.File]::WriteAllText` with `New-Object System.Text.UTF8Encoding($false)`.
13. **Multi-variant tolerance for special chars** (middle-dot U+00B7, multiplication sign U+00D7) — check all encoding variants when matching.

## 📜 CLOSING DISCIPLINE (Batch 3.5 Recovery lesson)

- **Tag is not closure**. After tagging, verify with `git log --oneline --decorate -n 5` that the tag points to a NEW commit.
- **Pre-commit hooks recursively modify**. Re-add the modified files and commit again; never `--no-verify`. If a hook fails, fix the cause.
- **Honest failure reporting**. Every batch closure must report what was attempted but failed.
- **Forensic tarball before destructive ops**. Save `.tar.gz` before any operation that rewrites git history.

## 🔌 V9.1 PowerShell Native Mandate (in force after DC-EPMS-035)

- **Filesystem ops on Windows**: PowerShell-native ONLY. NEVER `mkdir scripts\path` via Bash (backslash collapse).
- **Use**: `New-Item -ItemType Directory -Path 'a/b/c' -Force` (forward slashes), `Get-ChildItem`, `Move-Item`, `Remove-Item`, `Test-Path`.
- **Defensive**: `Test-Path -PathType Container` MUST verify destination is a directory BEFORE bulk `Move-Item`. `Move-Item -Force` to a non-existent directory creates a FILE; subsequent moves overwrite it.
- **Filtering**: `Select-String` (not `findstr` / `grep`).
- **Heredocs**: NO `python -c '...'` heredocs — write a `.py` file and invoke it.

## 🗂️ CONNECTORS / TOOLS

- **Containers**: Podman (rootless, quadlets) for the twin stack, see deploy/dc-twin-infra.
- **Git**: commit with the pre-commit hooks; never `--no-verify`.
- **Tests**: `pytest -m "not slow" --tb=short` (slow markers exclude FAISS AVX2 issue).
- **Browser**: http://127.0.0.1:8080/ for HMI smoke tests.
- **MCP**: stdio server `dc-epms-pro` for Claude Desktop.

## 📝 COMMUNICATION PREFERENCES

- **Language**: Spanish-English mix. Respond in the language Wilmer uses.
- **Pushback recognition**: when Wilmer pushes back ("ninguna de tus opciones evalua"), recognise as legitimate critical thinking. Re-analyse, do not capitulate.
- **Reality check first**: ALWAYS verify state before suggesting work. `git log --oneline -n 5` + `git status` before proposing.
- **Path C2 vocabulary**: precise terminology. "Upstream 3-phase AC into MV Rectifier downstream 800 VDC unipolar TN-S" — NOT "800 VDC trifásico".

## 🎯 IMMEDIATE NEXT STEPS (when resuming)

1. **Verify state**: `git log --oneline -n 6` (HEAD must be `66d9eb2` or descendant — Diagram Rebuild B5). `git status` (expect a clean tree — `.ai/`, `logs/`, `.claude/settings.local.json` are gitignored since the 2026-06-10 hygiene session).
2. **Bring up the stack**:
   - Full stack: `podman machine start dc-twin`, then inside it `systemctl --user restart` the dc-twin units and `deploy/dc-twin-infra/scripts/healthcheck.sh` (see its README).
   - Quick native loop: `python backend\main.py` (:8080, no database) or `.\scripts\start.ps1`.
3. **Activate venv** for any test / CLI work: `.\.venv\Scripts\Activate.ps1`.
4. **Read `docs/ROADMAP-V11.md`** — the live backlog. Tier 1 = demo readiness.
5. **Wait for explicit GO** from Wilmer before starting any V11 work.

## 🧠 OPERATIONAL HARNESS (post-v0.12.0 — binding for ALL sessions)

- **OPERATIONAL RULE — Skill Digestion Harness.** Before modifying any file, you MUST consult `docs/skills/skill-registry.md`, extract the 3-4 relevant rules for that task (cited by ID, e.g. `S-DET-01`, `S-SEC-01`, `S-TELEMETRY-01`, `S-VOCAB-01`), and strictly adhere to them. If a directive conflicts with a skill, surface the conflict BEFORE executing — do not silently override. The architectural snapshot lives at `docs/engram/main-context.md` — read it whenever working context has drifted (new session, long compaction, ambiguous baseline).
- **RUNTIME CONSTRAINT — `S-RUNTIME-01`.** The Python backend does NOT hot-reload. After any backend / agent-wiring change, the active process MUST be restarted and the `[BOOT]` log signature in `logs/epms_pro.log` verified alongside `/api/health` before conducting smoke tests — to prevent stale-code false positives (the post-Epic-1 smoke surfaced exactly this failure mode: PID 46172 ran a pre-T3.3 module for 2+ days while unit tests + frontend smoke all passed, silently returning empty narratives).
- **Companion files (binding)**:
  - `docs/engram/main-context.md` — architectural state snapshot.
  - `docs/skills/skill-registry.md` — 32 skills across 15 categories. Latest addition (SLD Reengineering): `S-VISUAL-01` (visual work closes on the DEFAULT rendered surface — vitest on the activated view + regenerated preview eyeballed, never markup strings alone); prior: `S-DIAGRAM-01` (ADR-012), `S-TELEMETRY-01`, `S-OCP-CDU-01`, `S-PTP-01`.
  - `docs/skills/agent-harness-registry.md` — 30-harness Gentle IA master registry. **Bloque 4 cerrado completo** (H06/H13/H16 all OPERATIVO). Implementations: `backend/phase_dag.py` + `backend/agent_continuity.py` + `backend/skill_audit.py`.
- **Audit CLI**: `python -m backend.skill_audit --since HEAD~N` prints per-commit CLEAN / GAPS / UNKNOWNS reports against the registry.

## ⏸ PAUSE_STATE (last updated 2026-06-12 — EDGE TRACK PHASE 2 DELIVERED; core-dev pivot)

> **✅ EDGE TRACK PHASE 2 DELIVERED (2026-06-12 evening session,
> operator GO).** Operator pivoted from demo polish to core/operations
> development ("no vamos a narrar ningún demo... en desarrollo del
> sistema core/núcleo y operación que nos falta"). Gap analysis ranked
> real field ingestion #1. Delivered `ed0b3b8` + `e6036e4` + `4349642`
> — the loop modbus-sim -> gateway-rs -> backend is CLOSED and
> verified LIVE (28 envelopes, 0 rejected, 4 channels, vocab fence
> intact Rust->wire->Python). Floors: **1443 pytest / 523 vitest /
> 19 cargo**. Backend RUNNING on :8080 (boot 20:30, edge ingest
> mounted). Commits LOCAL, push pending operator word.
>
> **🔴 NEXT SESSION ENTRY POINT — edge track continuation (operator
> priority) OR S5 freeze if the operator reverts to the MVP plan:**
> 1. TimescaleDB persistence of edge channels (hypertable + retention).
> 2. Kalman admission: edge channels into telemetry_pipeline with the
>    QUALITY_GOOD upgrade path (real PLC) vs SIMULATED (bench).
> 3. HMI surface for GET /api/telemetry/edge (ops visibility).
> 4. Real-PLC profile (hardware on the bench closes the honest-scope
>    gap: drop quality=simulated with zero code changes).
> Bench loop replay: `edge\gateway-rs\target\debug\modbus_sim.exe 1502`
> + `edge\gateway-rs\target\debug\dc-epms-gateway.exe` (desde
> edge/gateway-rs, lee gateway.toml) -> curl /api/telemetry/edge.
> Core-gap ranking standing: #2 platform ops (supervised service,
> TLS, Prometheus), #3 Alarm Storm ISA 18.2, #4 EOP Abort async,
> #5 IAM prod, #6 physics site<->unit calibration.

> **✅ MVP S4 BUG CLOSEOUT DELIVERED (2026-06-12, same session as the
> Epic 5 closure).** Reality check first: T1.6 was ALREADY closed
> (`ebefdb6` DC-EPMS-019+039; DC-EPMS-022 closed v11.4 "verified
> stale") — the v11.18 S4 list was partially stale. Delivered:
> * `07efabc` DC-EPMS-TEST-01 — overview fixture fetch stub.
> * `441fea2` DC-EPMS-029c — SHI reacts to ALL SIX LOTO types.
>   Baseline recalibrated to unit-level physics (Galaxy VX eta curve,
>   IEEE C57.12 xfmr thermal, Darcy at hall-nominal 0.066 m^3/s, CDU
>   balance at 7 K) -> pre-LOTO SHI 1.0 (was 0.54, masking deltas);
>   heat_rejection Check 5 flags unit-offline-under-load (SPOF) +
>   new Check 6 condenser_water_envelope (warn 34 C / CRITICAL 40 C).
>   Probe deltas: ups -0.51, cdu -0.55, chw_pump -0.46, rpp -0.325,
>   chiller -0.28, cooling_tower -0.28.
> * E2E WARNING triage: closure table corrected with commit evidence
>   (F3-4 `d3e333e`+Epic 10; F3-5 `5ed2409`+S-SEC-01). Only F2-3
>   remains open, intentional post-MVP.
> Floors: **1429 pytest / 523 vitest (31 files)**, ruff clean.
>
> **🔴 NEXT SESSION ENTRY POINT — MVP S5: FEATURE FREEZE** (jul 9-15
> window, running ~3-4 weeks ahead): T1.1 Mission Control eyeball
> validation, DEMO_SCRIPT v5, replay_demo refresh, full regression,
> tag v1.0.0-rc (tag-is-not-closure verified). Operator eyeball still
> pending per S-VISUAL-01 on the Epic 5 optimizer surfaces (see the
> superseded block below). S6 = OBS rehearsals + v1.0.0 MVP tag.
>
> **✅ EPIC 5 CLOSED COMPLETE (2026-06-12, commit `3269ae9`).** The
> session's reality check found Sprints 1+2 + E5.E already on master
> since 2026-05-23 (`0aa9e6b3` / `5b55111` / `c1d334a`) — the v11.18
> plan windows S3/S4 assumed them pending. Sprint 3 (E5.F config
> inspector + E5.G rejection analytics) was found in-flight in the
> working tree, completed with its test artifacts (+2 pytest, +10
> vitest) and committed. Floors: **1416 pytest / 523 vitest (31
> files)**, ruff clean. Live smoke per S-RUNTIME-01: fresh boot
> 2026-06-12 05:46 (components=113, graphrag 14), GET
> /api/optimizer/config -> 503 with the Optimizer default-OFF
> (200-enabled posture covered by TestClient). Backend left RUNNING
> on :8080. NOT yet pushed to origin (local commits: `3269ae9` +
> doc-sync).
>
> **✅ SUPERSEDED same day (S4 bug closeout delivered — see the block
> above). Original entry:** ~~MVP S4: bug closeout~~ (the Epic 5
> portion of S4 is done; MVP runs ~3 weeks ahead of the jul 2-8
> window): T1.6, DC-EPMS-029c (SHI rollup insensitivity),
> DC-EPMS-TEST-01 (overview.test.js fetch leak), E2E WARNING triage
> (docs/audit/E2E_Security_Orphan_Audit.md). Then S5 = FEATURE
> FREEZE -> T1.1 Mission Control eyeball validation, DEMO_SCRIPT v5,
> full regression, tag v1.0.0-rc. Per S-VISUAL-01 the new optimizer
> HMI surfaces (Config & Bounds panel + rejection analytics block)
> still await operator eyeball on the live view (Optimizer view ->
> open history sidebar / expand Config & Bounds; nota: el Optimizer
> es default-OFF, el panel muestra "Optimizer not running" salvo
> DC_EPMS_OPTIMIZER_ENABLED=true).

> **✅ SLD REENGINEERING A-C CLOSED (2026-06-11, operator GO "aprobamos
> todo").** Root cause of "no veo las miniaturas" was NOT the mini
> size: `power_cam.js` defaulted #view-power to the 2.5D ISO stage,
> which carried ZERO Phase 2 / 50 MW content — everything new lived on
> the flat SLD behind `.sld-legacy-hidden`. Delivered:
> * `345e098` Batch A — iso stage + camera RETIRED (-851 LOC). Flat
>   SLD = the ONE Power surface. Live Kalman severity retargeted to
>   `.pf-node` (was painting only the iso blocks). SLD-R1 regression
>   fence: farm + Phase 2 asserted on the DEFAULT surface.
> * `cf0c331` Batch B — farm LEVEL-OF-DETAIL: LOD 0 honest lineup
>   block at fit-width; click -> LOD 1 viewBox focus with one real
>   switchgear cubicle per unit (52, G01..G22, rating, NFPA 110 state
>   strip). `farmUnits()` in power_budget.js = single source.
> * `a6eecd1` Batch C — `S-VISUAL-01` (visual closure on the DEFAULT
>   rendered surface; registry 32/15) + preview tool default-first +
>   farm LOD 1 section. `node scripts/preview_diagrams.mjs` -> open
>   `logs/diagram_preview.html` (secciones 1 y 1b) for acceptance.
> **PENDING OPERATOR VISUAL ACCEPTANCE** of the preview / live HMI —
> per S-VISUAL-01 the loop closes when Wilmer SEES it.
>
> **✅ MVP S2 — BACKEND GROUNDING CLOSED (2026-06-11, same day, ahead
> of the jun 18-24 plan window).** Operator visual acceptance of the
> S1 preview received ("ok lo veo bien"). Delivered: `3c0a2a3` farm
> into the site graph (113 components), `92f3fd9` Phase 2 design-sim
> channels (281 live on the wire, voltage_v_dc_bus fence clean),
> `66288d4` What-If + N-1 over Building D, `63bb9f0` live smoke tool
> (`python scripts/smoke_phase2_channels.py` — PASS against fresh
> boot). Backend left RUNNING on :8080 (booted 2026-06-11 16:40,
> knowledge_graph components=113 in the boot log).
>
> **✅ SUPERSEDED 2026-06-12 (Epic 5 closed — Sprints 1+2 were already
> on master since 2026-05-23; see the block above). Original entry:**
> ~~MVP S3: Epic 5 Sprints 1+2.~~
> Per ROADMAP-V11.md (plan v11.18, Epic 5 spec v11.17): E5.A
> Optimizer heartbeat strip + E5.C per-agent voting breakdown
> (Sprint 1, ~12 h), then E5.B approval sidebar + E5.D forensic
> trail link (Sprint 2, ~9 h). Epic 5 risk note: E5.C touches
> `multi_agent.py` — run `tests/test_multi_agent.py` targeted FIRST.
> The Optimizer is default-OFF (`DC_EPMS_OPTIMIZER_ENABLED`) — E5.A
> must verify BOTH postures (200 enabled / 503 default-OFF).
> Executive decisions standing: iso retired, Epic 5 complete (3
> sprints), edge/ OUT of MVP unless the A3 manifest lands before S3.
> Demo maneuver unlocked by S2: Power SLD What-If -> trip UTILITY D
> -> the farm lineup flips RUNNING and the whole D chain rides it
> degraded; N-1 badges live on Building D (sscb_d/dc_bus_d critical).

> **Diagram Rebuild (2026-06-10)** — the 5 diagram views now share ONE
> visual language + ONE asset identity (ADR-012, skill S-DIAGRAM-01):
> `core/diagram_kit.js` (orthogonal-by-construction symbols/wires/legend,
> unified --dk-sev-* severity tokens, RBAC modal factory) +
> `core/node_registry.js` (canonical id <-> topo key <-> graph id <->
> Kalman channel prefixes, grounded on the live backend). Power SLD
> gained the Phase 2 Building D branch with the AC/DC fence DRAWN
> (35 kV 3-phase AC -> MV Rectifier -> 800 VDC UNIPOLAR TN-S -> SSCB ->
> BESS/RPP, dashed DESIGN, non-operable). Cooling What-If became a real
> availability DAG (`cooling_grid.js`, N+1 peer degradation). The 18 KB
> static HLD SVG was retired (registry-generated; "480VDC" vocab error
> eradicated; 8 s poll -> Hermes). Site graph gained live severity +
> "Open in Power SLD / Cooling P&ID" cross-links. Power & UPS gained
> engineering detail: genset NFPA 110 sequence (STANDBY->CRANKING->
> RUNNING->ON LOAD->COOLDOWN) in power_grid.js, UPS IEC 62040-3 modes
> (VFI-SS-111) with internal power-path mimic, ATS/XFMR/batt sections,
> Phase 2 spec sheets (`asset_engineering.js` + asset panel wiring).
> Preview tool: `node scripts/preview_diagrams.mjs` -> logs/diagram_preview.html.
> Mission Control breadcrumb DELIVERED (0cc7d5e): drill-down trail
> surviving navigation + Building D retargeted to the Power SLD with
> mv_rect_d pre-selected (scene -> SLD -> Phase 2 spec sheet in one
> click). The Diagram Rebuild plan is 100% closed.
>
> **INNOVATION TRACK (2026-06-10, same session)** — two market-first
> features on top of the rebuild:
> * **N-1 Shadow** (c18b7c8): pure steady-state contingency
>   (`core/contingency.js` — genset = degraded survival, battery
>   holdup excluded, tone = load impact) painted live on the Power
>   SLD + Cooling P&ID via one shared overlay (`core/n1_overlay.js`):
>   tone-coded N-1 badges per node, hover lights victims. Disabled
>   inside What-If.
> * **Forensic Replay** (065d45f): session flight recorder
>   (`core/flight_recorder.js`, 600-tick in-browser ring buffer) +
>   REPLAY scrubber on the Power SLD — re-renders the full mimic at
>   any past instant; Forensic Ledger actions ride the timeline as
>   clickable markers with their HMAC chain prefix. Honest scope:
>   session-only, not persisted history.
> Vitest floor **481 / 30 files**. Demo gallery:
> `frontend/assets/demo/` (breadcrumb_demo + innovation_demo).
>
> **Q-STATE TRACK (2026-06-10, closing batch)** — the Galaxy VX
> one-line upgraded twice: (a) full Q-breaker discipline a002a55
> (Q1/Q2/Q3/Q5 glyphs, position != energization, MBP sequence);
> (b) operator-spec topology + Q-STATE AS BMS TAGS 45c2203: SSM as
> the common inverter/bypass output junction -> NEW Q4 -> load;
> 10 writable PWR.UPS_x.Qn_POS tags (62 total); parseQTags +
> qMismatches turn a wrong lineup into an ALARM ("Q3 reads CLOSED
> in double conversion -- MBP still bridged?"). Demo maneuver: BMS
> view -> write PWR.UPS_A.Q3_POS = Closed (SME_L6) -> Power SLD ->
> click UPS A -> pulsing alarm ring + mismatch banner. Knowledge
> corpus +2 (5838581): Galaxy internals + farm-scale MV paralleling
> (ANSI 25, dead-bus, load shedding) -- graphrag boot count now 14.

> Epic 10 closed on `master` via 4 atomic commits, **pushed to origin/master**:
> `5a8252e` backend IAM core (roles + JWT + login),
> `a68381e` Maker-Checker dual-JWT on procedure sign,
> `58f648a` frontend login + auth gate + API middleware,
> `b186bb3` QKD-gated signing UI (block firmas when QBER >= 11%).
>
> Verified green after a full venv-contamination remediation (DC-EPMS-036):
> backend **1409 passed / 0 skipped / 5 deselected** (62 s, epms-db healthy),
> frontend **368 vitest passed**, `pip check` clean.

### State at sync time

- SLD Reengineering A-C committed locally (`345e098` / `cf0c331` / `a6eecd1` + doc-sync); push at session end.
- Test floors: **1409 backend pytest / 500 vitest across 31 files** (SLD Reengineering +10 vitest net of fixture migration; backend untouched this session).
- Env: venv restored to pyproject baseline (chromadb 0.5.18, langchain-core 0.2.43, pydantic 2.9.2); `protobuf` bumped to 6.33.6 + pinned `>=6.31.1,<7` in pyproject; otel floated to 1.42.1; orphan experiment pkgs (crewai*, instructor, langchain-anthropic, langchain-protocol) uninstalled. Forensic backup at `logs/env-rollback-20260528-210919/`.
- Rust toolchain INSTALLED (rustup 1.29 / rustc+cargo 1.96, host x86_64-pc-windows-msvc, linker via VS Build Tools 2026). `edge/gateway-rs/` scaffolded + builds + 2 tests green (tokio + nalgebra wired; rmodbus + tonic declared, phase 2).
- Ruff: generated protobuf (`*_pb2.py`, `*_pb2_grpc.py`) excluded.
- Skills: 31 / 14 categories (S-DIAGRAM-01 new, ADR-012). Harnesses: H06+H13+H16 all OPERATIVO.
- Honest framing: Epic 9 BB84 remains an EDUCATIONAL simulator (random.Random entropy). Epic 10 JWT uses an ephemeral dev secret unless `DC_EPMS_JWT_SECRET` is set; in-memory user store is a demo MVP (production = Argon2id/OIDC + backing DB) — flagged in-code.

### Open architectural decisions / loose ends

- ~~`package.json` JS deps uncommitted~~ — CLOSED: reverted to the vitest-only harness and committed in `f3a3d06` (DC-EPMS-036 fully closed).
- **2026-06-10 hygiene session note**: the formerly-tracked forensic tarball `pre_recovery_batch3_5_20260506_223123.tar.gz` is now UNtracked (moved to `scripts/_archive/root_batch_era/` on disk, covered by the new `pre_recovery_*.tar.gz` ignore — consistent with the original "forensic tarballs are not versioned" design). 54 untracked root logs/.bak files relocated to `logs/root-archive-202605/`. Empty `scripts_archivesesion_sprint5/` (DC-EPMS-035 backslash-collapse residue) removed.
- **`edge/` polyglot monorepo IN FLIGHT** — gateway-rs scaffold done; PENDING the A3 manifest (`edge/CLAUDE.md`: 6-feature holographic vector + early-transcendentals control rules — operator to provide spec), the Swift stub (`edge/node-swift/`), and the proto-fence wiring (tonic -> existing v1 .proto, no backend changes).
- Deferred from Epic 8: gRPC service shim, MCP resource exposure of the proto stream, frontend proto-aware HMI surface.

### Resumption protocol (next session entry)

1. Run `IMMEDIATE NEXT STEPS` checklist.
2. Read `docs/ROADMAP-V11.md` for live backlog.
3. Verify boot log shows `[graphrag] loaded 14 knowledge documents` + `[BOOT] Architect library pre-seeded with 29 catalog MOP(s)` + `[BOOT] QKDService primed`.
4. Wait for Wilmer's explicit GO before any new work.

## 🚨 DO NOT TOUCH

- The Podman twin volumes `dc-twin-tsdb-data`, `dc-twin-agent-state`, `dc-twin-ollama` (database, audit log, model store).
- `_legacy_backup/` directory (archived Batch 1+2 materials).
- `.venv/` directory (regenerate via `pip install -e .[dev]` if needed).
- Any commits older than `v0.5.0` (foundation, brittle).
- `agent_engine.py` (dual-AI fallback per ADR-004, do NOT delete).
- `backend/telemetry_proto/v1/telemetry.proto` (Epic 8 schema is operator-approved; changes require RFC + ADR).
