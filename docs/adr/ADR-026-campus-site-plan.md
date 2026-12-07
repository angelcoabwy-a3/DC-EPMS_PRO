# ADR-026: Campus site plan, assumed lot with counts owned elsewhere

- Status: accepted (lot and dimensions open for operator review)
- Date: 2026-12-07
- Deciders: Wilmer Y. Angel Beltran (operator: decision D5, "Claude
  proposes the lot"), Claude (proposal and implementation)

## Context and problem statement

The platform models what is inside the buildings (site model, Phase 1
power plant, Building D design model, ADR-021) but not where anything
stands on the ground. The Mission Control scene places four boxes by
eye and still draws the old yard (DC-EPMS-082). The polish roadmap
(P3-C, then P4-B) needs one geometric source for the campus before any
new 3D or 2D drawing is built on it.

There is no real parcel. The operator chose (D5) to let Claude propose
the lot and to label every dimension as an assumption.

## Decision

1. `config/design/site_plan.yml` holds the lot (500 x 250 m, about
   12.5 ha), plan north, frontage, setbacks, clearance rules, building
   footprints, plant pads and rows of counted equipment. Every dimension
   is an ASSUMPTION; the file says so in its header and the API payload
   carries a `provenance` field.
2. **No count is typed in the plan.** Each row names its owner in
   `count_from`; `backend/site_plan.py` reads it:
   - Phase 1 generators: `config/power_plant.yml` units per path x paths
     (9 x 2 = 18);
   - Building D generators: design model totals split by path and 13.8 kV
     bus section (52 = 2 paths x 2 sections x 13), one row per section;
   - Building D BESS: design model installed energy / block size
     (30 MWh / 2.5 MWh = 12 blocks, 6 per path).
   A change in ADR-021 sizing changes the number of units drawn, and the
   checks show whether they still fit.
3. `backend/site_plan.py` (pure) expands the rows and runs the checks:
   unique ids, everything inside the setbacks, pairwise clearances by
   object class, clear space inside each row, counts against their
   owners, one generator row per bus section, 2N separation between
   path A and path B plant of each phase, Building A and B footprints
   against their rooms in `site_model_v2.yml`, Building D against the
   DH1 rack extent from the design model. PASS / WARN / FAIL, as in
   ADR-021.
4. Read-only route `GET /api/design/site-plan` (ADR-006).
5. `scripts/render_site_plan.py` draws the plan to
   `frontend/assets/img/design/site_plan.svg` from the same expansion;
   `--check` fails when the committed drawing is stale (fenced by a test).

## Layout rationale (assumptions)

- Phase 1 (A, B, C, chillers, 27.5 kV substation, fuel) on the west half,
  next to the entrance; Phase 2 (D, its generators, BESS, 35 kV
  substation) on the east half, so Phase 2 could be built without
  working inside the Phase 1 yard.
- Building D path A plant north of the building, path B plant south: a
  single event on one side does not reach both paths.
- The 35 kV substation sits on the east edge, where an overhead or
  underground utility line would arrive (frontage assumed south).

Clearance rules used (metres, all assumptions): 3 between any two
objects, 6 generator to building, 3 BESS to building, 6 BESS to
generator, 25 between path A and path B plant. They are placeholders to
verify against the zoning by-law and the NFPA 37 and NFPA 855 editions in
force; no clause of those documents was checked for this ADR.

## Consequences

- One geometric source for P4-B (three.js campus) and for any later 2D
  plan; DC-EPMS-082 is closed when the 3D campus reads this file.
- The validator caught a fault in the first proposal: generator rows at
  6 m pitch left 2 m between sets against a 3 m rule; pitch raised to
  7 / 7.5 m.
- Not modelled: Building D heat rejection (the design file does not
  size it), roads, fire lanes, drainage, fencing, grading, utility
  easements.

## Open items for the operator

1. Confirm or replace the lot size and orientation.
2. Confirm the clearance rules or supply the references to use.
3. Decide where Building D rejects heat (roof dry coolers, a cooling
   tower yard, or a heat-reuse connection); the plan reserves no pad yet.

## Addendum (2026-12-07): cinematic loop from the same plan (P4-C, D6)

Operator decision D6: Claude chooses the render tool. Chosen: **Blender**.

- Scriptable in Python, so the film is generated from
  `config/design/site_plan.yml` through the same export the API serves
  (`scripts/cinematic/export_site_plan_json.py`), not modelled by hand.
  Heights match `HEIGHTS_M` in `core/campus_model.js` (fenced by a test).
- Free, and its Eevee renderer runs on the operator's RTX 3060 6 GB.
  UE5 memory use on 6 GB was never measured; Blender avoids that risk.
- No downloaded assets: procedural materials and a gradient dusk sky.
- Final render on the operator's GPU (Eevee, 1280 x 720, 36 s at 30 fps,
  seamless loop). The build environment has 2 CPU cores, so it only
  renders preview frames (Cycles CPU, 640 x 360).
- Size budget: under 1000 KB, because pre-commit refuses files over
  1024 KB. H.264 MP4 (plays on the iPhone and every browser); the encoder
  steps down to 960 px wide before shipping a blocky picture.
- The landing shows the film only when `frontend/assets/video/manifest.json`
  says a render is published; muted, inline, no autoplay with reduced
  motion or data saving; labelled DESIGN CONCEPT.
