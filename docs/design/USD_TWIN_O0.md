# USD twin, O0: conventions, schema tooling and the vertical slice

Status: report for approval before O1 (project instructions, section 7.1).
No implementation in this lot. Date: 2026-12-08.

## 1. Question

Before writing the O1 vertical slice in OpenUSD, decide which conventions
of the NVIDIA Omniverse DSX Blueprint and of the SimReady asset pipeline
we adopt, whether a codeless applied API schema can carry the
`dcepms:` attributes with the tools of `usd-core` alone (no Omniverse Kit,
which the workstation cannot run), and which prims the slice contains,
each with its simulator id.

## 2. Sources read

| Source | Version read | What it gave |
| --- | --- | --- |
| `NVIDIA-Omniverse-blueprints/omniverse-dsx-blueprint-for-ai-factories` (GitHub) | commit `d940314`, 2026-05-07 | `ARCHITECTURE.md`: Kit application, scene hierarchy, simulation layers |
| `NVIDIA-Omniverse/aif-pipeline-samples` (GitHub, MIT) | commit `4103896`, 2026-03-13 | SimReady asset layout, property namespaces, electrical time series |
| DSX Blueprint guide, docs.omniverse.nvidia.com/dsx/latest (Overview, Quick Start, Platform Components) | read 2026-12-08 | repository scope, content pack, partner simulation hand-off |
| openusd.org "Generating New Schema Classes" and the usdGenSchema reference | read 2026-12-08 | applied API schemas, codeless mode |
| `usd-core` 26.11 from PyPI (Linux cp313 and Windows cp312 wheels) | installed and exercised in the build sandbox | which tools the wheel really ships |

Not read: the DSX USD content pack. It is distributed separately on NGC
and was not reachable from the build sandbox, so prim names inside the
reference site geometry are known only from `ARCHITECTURE.md`.

## 3. What the DSX Blueprint is, for this project

- The repository is a Kit application (Kit SDK 109.0, RTX renderer,
  WebRTC streaming) plus a React front end and an AI agent. The USD
  scene is loaded from an Omniverse Nucleus path (`USD_URL`), not from
  the repository. The guide says the blueprint is not a turn-key
  production application.
- Scene hierarchy documented in `ARCHITECTURE.md`: `/World` with
  `hall_GPUs`, a `rack_unit` with a `rackVariant` variant set
  (GB200 / GB300 / Placeholder), `DATAHALL` (hot aisle containment,
  mechanical cooling, power trays, remote power panels, power cables),
  `BIM`, a `CFD_Layer` (CGNS dataset, time steps 40/60/80/100), `SKY`
  and cameras.
- Engineering results are attached to USD entities by partner tools
  (Cadence for thermal, ETAP for electrical), and the guide names a
  "USD Simulation Schema" as the design baseline without publishing it
  in the pages read.

Consequence: DC-EPMS PRO cannot consume the blueprint as a library on
the workstation (Kit needs an RTX 3070 class GPU, section 7.1). What
transfers is its structure: one `/World`, variant sets for rack
generations, simulation data as separate layers.

## 4. SimReady asset conventions (aif-pipeline-samples)

Observed in `assets/Generic_CDU` and `metadata/`:

- Root layer metadata: `defaultPrim`, `metersPerUnit = 1`,
  `upAxis = "Z"`, time codes declared.
- Root prim is an `Xform` with `kind = "assembly"`.
- Properties live in a separate sublayer (`layers/<Asset>_Properties.usda`)
  that `over`s the root prim; connection points in another sublayer;
  geometry in payloads (`payloads/external.usd`, `internal.usd`).
- Attribute namespaces: `aif:core:*` (identity, class, version,
  description, clearance) and `aif:spec:*` (data-sheet values; the UPS
  template lists rating, output power, voltages, battery data). They are
  `custom` attributes, not a registered schema.
- Electrical time series: a CSV is converted to a USDC layer holding a
  `Float2Array` attribute in the `aif:electrical:` namespace, one
  (time, value) pair per element.
- Validation: the standalone `omniverse-asset-validator` with custom
  rules.

## 5. Tooling check with usd-core 26.11 (run in the sandbox)

| Need | Result |
| --- | --- |
| `usdGenSchema` | Present as `pxr/Usd/usdGenSchema.py` with its code-generation templates; runs with `jinja2` installed. |
| Codeless applied API schema | Works. A `schema.usda` with `skipCodeGeneration = true` produced `generatedSchema.usda` and `plugInfo.json`; with `PXR_PLUGINPATH_NAME` set before `pxr` is imported, `prim.ApplyAPI("DcepmsTwinAPI")` succeeded, `HasAPI` was true, the four `dcepms:` properties appeared as built-ins and a token fallback (`DESIGN`) resolved. |
| Gotcha 1 | The generated `plugInfo.json` keeps CMake placeholders (`@PLUG_INFO_ROOT@`, `@PLUG_INFO_RESOURCE_PATH@`, `@PLUG_INFO_LIBRARY_PATH@`). Until they are replaced (`"."`, `"."`, `""`), USD warns and the prim definition is empty. O1 must commit the resolved file and test it. |
| Gotcha 2 | Registering the plugin with `Plug.Registry().RegisterPlugins()` after `pxr.Usd` is loaded is too late for the schema registry; the path must be in the environment first. |
| Conformance check | `UsdUtils.ComplianceChecker` and the `usdchecker` script are **not** in this wheel. The replacement is `pxr.UsdValidation`: 30 registered validators, among them `usdGeomValidators:StageMetadataChecker`, which flagged a stage without `metersPerUnit` and `upAxis` and passed once both were set. |
| Windows | A `usd-core` 26.11 wheel exists for CPython 3.12 on win_amd64, so the workstation venv can run the same tests. |

Answer to the viability question: yes, a codeless applied API schema is
viable with `usd-core` alone, with the two gotchas handled in O1 and its
tests. A compiled C++ schema is not needed (section 15 keeps it deferred).

## 6. Conventions adopted and rejected

| Convention | Decision | Reason |
| --- | --- | --- |
| `metersPerUnit = 1`, `upAxis = "Z"`, `defaultPrim` on every layer | Adopt | Same as SimReady and as the current USD Export; validated by `StageMetadataChecker`. |
| `/World` root `Xform`, `kind = "assembly"`; groups `kind = "group"`; equipment `kind = "component"` | Adopt | Matches SimReady and the current export. |
| Root stage composing layers (D18): `a3_alpha_twin.usda` over `topology.usda` and `site_layout.usda`, then `drill01.usda` | Adopt | Same idea as the DSX `CFD_Layer`: simulation data as its own layer. |
| Properties in a separate `over` layer per asset | Adopt for equipment data-sheet values only | Keeps topology, layout and specs editable apart. |
| Racks as one instanceable asset with a `rackVariant`-style variant set | Adopt (variant set `rackModel`: `GB200_NVL72`, later `GB300_NVL72`) | DSX uses `rackVariant`; Building D stays out of the slice (section 15). |
| Namespace `aif:core:` / `aif:spec:` on our own prims | Reject | Those names are managed by NVIDIA tooling (`[AIF-MANAGED]`). Writing them on our own assets would suggest SimReady conformance we do not claim (section 7.1 limits). |
| Our namespace `dcepms:` carried by a codeless applied API schema `DcepmsTwinAPI` | Adopt | Typed, discoverable (`HasAPI`), with fallbacks; works with `usd-core` (section 5). |
| Electrical time series as `aif:electrical:` `Float2Array` | Reject for O2 | It packs time into values, so Blender, usdview and Omniverse cannot animate it. O2 writes real USD time samples on `dcepms:` attributes. A `Float2Array` export can be added later if a partner tool asks for it. |
| `omniverse-asset-validator` | Defer | Needs its own install; `pxr.UsdValidation` covers stage metadata now. Re-evaluate in O1. |
| Geometry payloads from vendor CAD | Reject in the slice | No vendor CAD; boxes with illustrative heights, declared as such (section 7.1). |

## 7. Proposed schema `DcepmsTwinAPI` (single-apply, codeless)

| Property | Type | Values | Meaning |
| --- | --- | --- | --- |
| `dcepms:simId` | string | simulator or site-model id | link to `/api/devices` or `config/site_model_v2.yml` |
| `dcepms:provenance` | token | `DESIGN`, `MODEL`, `SIMULATED` | section 8.3 labels |
| `dcepms:zone` | token | a zone id of `config/design/network.yml` | IEC 62443 zone |
| `dcepms:path` | token | `a`, `b`, empty | 2N path |
| `dcepms:heightIllustrative` | bool | fallback `true` | heights are not surveyed |

O2 adds time-sampled state attributes on the same prims (energized, on
battery, breaker state, kW). Their names are fixed in O2, not here.

## 8. Slice prim list with simulator ids

Source of ids: `config/site_model_v2.yml` (representative power chain of
`rack_a_01_01`) and the device controller behind `GET /api/devices`.
Zones from `config/design/network.yml` (`component_types`).

| Prim (under `/World/Slice/PathA`) | Simulator / model id | In `/api/devices` | Zone |
| --- | --- | --- | --- |
| `Utility` | `utility_feed_a` | no (state in `mvtc_a`) | Z-OT-ELEC-A |
| `MvTransformer` | `mv_xfmr_a` | no | Z-OT-ELEC-A |
| `TransferController` | `mvtc_a` | yes | Z-OT-ELEC-A |
| `TransferController/Breaker52U` | `mvtc_a` indication "52-U utility incomer" | yes (indication) | Z-OT-ELEC-A |
| `TransferController/Breaker52GM` | `mvtc_a` indication "52-GM generator main" | yes (indication) | Z-OT-ELEC-A |
| `GenBus` (13.8 kV) | `gen_bus_a` | no | Z-OT-ELEC-A |
| `Genset01` to `Genset09` | `genset_a_01` to `genset_a_09` | yes | Z-OT-ELEC-A |
| `MvSwitchgear` | `mv_swgr_a` | no | Z-OT-ELEC-A |
| `UnitSubstation` | `unit_sub_a_01` | no | Z-OT-ELEC-A |
| `LvSwitchboard` | `lv_swbd_a_01` | no | Z-OT-ELEC-A |
| `Ups01` to `Ups08` | `ups_a_01` to `ups_a_08` | yes | Z-OT-ELEC-A |
| `UpsOutputBus` | `ups_out_bus_a` | no | Z-OT-ELEC-A |
| `Rpp01` | `rpp_a_01` | no | Z-OT-ELEC-A |
| `Busway01` | `busway_a_01` | no | Z-OT-ELEC-A |
| `/World/Slice/BuildingA/Row01/Rack01` to `Rack10` | `rack_a_01_01` to `rack_a_01_10` | no | Z-IT-MGMT |

Path B is the 2N counterpart with the same structure and less detail:
`utility_feed_b`, `mvtc_b`, `gen_bus_b`, `ups_b_01` to `ups_b_08` as one
group prim, `rpp_b_01`, `busway_b_01`, feeding the same ten racks. Out of
the slice and drawn as labelled volumes: Building B, Building D, other
rows, network, cooling.

## 9. Conflicts with the plan

1. **USD Export runs on the legacy site model by default.** It reads
   `config/site_model.yml` unless `DC_EPMS_SITE_MODEL=v2`; the legacy
   model still holds `ats_a` / `ats_b` (a 480 V ATS that the closed
   design does not have) and the retired ids `ups_a` / `ups_b`. O1 must
   build `topology.usda` from `site_model_v2.yml` explicitly, whatever
   the runtime variable says.
2. **52-U and 52-GM have no simulator id of their own.** They are
   indications of `mvtc_a`. Proposal: child prims of the transfer
   controller with `dcepms:simId = "mvtc_a"` and a second attribute
   naming the indication.
3. **The plan's chain is shorter than the model's.** The model inserts
   `mv_xfmr_a`, `mv_swgr_a`, `unit_sub_a_01`, `lv_swbd_a_01`,
   `ups_out_bus_a` and `busway_a_01` between the elements the plan
   lists. Proposal: include them (section 8) so every relationship
   points to an existing prim.
4. **There is no rack-level power in the simulator.** The device
   controller reports per-path totals, not per-rack kW. O2 can record
   path kW and states; per-rack kW would have to be derived, which
   section 8.3 forbids. Proposal: racks carry state (energized by A, by
   B) in O2, not kW, until a rack-level model exists.
5. **Legacy HLD scale (DC-EPMS-103).** The topology endpoint still
   mixes plant-scale UPS nodes with unit-scale RPP and busway nodes. The
   slice must not read `/api/topology/state`; it reads the site model
   and the device controller.

## 10. Decisions for Angel before O1

1. Approve `dcepms:` with the codeless `DcepmsTwinAPI` and reject the
   `aif:` namespaces on our prims (section 6).
2. Approve the extended slice of section 8 (conflict 3).
3. Approve breakers as child prims of `mvtc_a` (conflict 2).
4. Approve rack state without rack kW in O2 (conflict 4).
5. Approve real time samples instead of `Float2Array` for O2 (section 6).

## 11. What this report does not claim

No Omniverse integration, no SimReady conformance and no use of the DSX
content pack. The DSX scene hierarchy is quoted from the repository's
`ARCHITECTURE.md`, not inspected in USD. `usd-core` behaviour was
verified in the build sandbox (Linux, CPython 3.13); on the workstation
it is expected from the published CPython 3.12 Windows wheel and is
confirmed by the O1 tests.
