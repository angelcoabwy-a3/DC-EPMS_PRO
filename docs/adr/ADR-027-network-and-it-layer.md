# ADR-027: Network and IT layer: zones, conduits and fabrics from one model

- Status: accepted (design concept; assumptions open for operator review)
- Date: 2026-12-07
- Deciders: Wilmer Y. Angel Beltran (operator: decisions D10, D11),
  Claude (proposal and implementation)

## Context and problem statement

The platform modelled power, cooling, the campus and Building D, but no
network. OT Security reported "zones and conduits are not modelled"
(OT-NET-02) as a hard-coded fact. The polish roadmap (P5) names the IT
and network layer as the largest gap against the Data Centre Operations
profile (networking, OT, cybersecurity).

## Decision

1. `config/design/network.yml` (DESIGN CONCEPT) holds:
   - **Zones** placed on Purdue-style levels: path A electrical, path B
     electrical, mechanical, life safety and security, supervisory, the
     industrial DMZ (where DC-EPMS PRO lives), enterprise, and three IT
     zones (front-end, GPU scale-out, out-of-band management).
   - **Conduits** with direction (up, down, both) and protocols.
   - **Forbidden conduits**: path A to path B (2N), OT to enterprise or IT
     without the DMZ, anything touching the GPU scale-out fabric.
   - **Assignment rules**: every site-model component by type and every
     BMS tag by prefix lands in a zone; electrical assets in the zone of
     their path. Four legacy tags with no path in the name are mapped by
     an explicit, commented override.
   - **Physical OT networks**: one per path for electrical, each on its
     own cable route.
   - **Fabric inputs**: GPUs and trays per rack, ports per GPU and tray,
     switch radix. Rack counts are read from `pue_targets.yml` and
     `building_d.yml`, never typed.
2. `backend/network_model.py` (pure) assigns, sizes and checks:
   NW-CONDUITS, NW-SLT-D11, NW-ASSETS, NW-ELEC-PATH, NW-SHARED-FEED,
   NW-FORBIDDEN, NW-TELEMETRY-PATH (every OT zone reaches the DMZ upward),
   NW-WRITE-PATH (every zone with writable points is reachable downward
   from the DMZ), NW-LIFE-RO, NW-2N-PHYSICAL, NW-FABRIC-COMPUTE,
   NW-FABRIC-FE. Read-only route `GET /api/design/network` (ADR-006).
3. OT Security reads the model: OT-NET-02 passes only when the model loads
   and passes; new OT-NET-03 fails (high) if any conduit bypasses the DMZ.
   OT-NET-01 (no traffic inspection) stays open: nothing observes traffic.
4. Addendum, polish P5-A2: `scripts/render_network_diagram.py` draws the
   zones and conduits to `frontend/assets/img/design/network_zones.svg`
   and writes the tables of `docs/design/NETWORK_DESIGN.md` between
   generated markers. Its `--check` mode is a drift check run by the
   apply scripts, so the diagram and the note cannot disagree with the
   model.
5. Addendum, polish P5-B (decision D12): the Network & Zones view
   (OT & Integration, `frontend/assets/js/views/network.js`) inlines that
   same SVG, cropped to the map, and wires its zone and conduit elements;
   it lays nothing out itself. Read-only. OT Security links OT-NET-02 and
   OT-NET-03 to it as evidence.

## D10: GPU scale-out fabric technology

Options evaluated (sources in the CHANGELOG entry):

| Option | For | Against |
|---|---|---|
| InfiniBand (NVIDIA Quantum-X800, XDR) | Named by NVIDIA for GB300 NVL72; the fabric Microsoft Azure runs for its GB300 NVL72 cluster | Single vendor; separate operations tooling |
| NVIDIA Spectrum-X Ethernet | NVIDIA enterprise reference architecture with GB300 NVL72; same ConnectX-8 NICs | Single vendor for switches and NICs |
| Open multi-vendor Ethernet (UEC-ready switch silicon) | No switch lock-in; Ultra Ethernet 1.0 published June 2025; Cisco publishes a GB300 NVL72 reference architecture with its own switches | No NVIDIA reference architecture for this combination; younger ecosystem |

**Chosen by the operator: open multi-vendor Ethernet.** Reality check
recorded with the decision: the GB300 NVL72 NICs are integrated NVIDIA
ConnectX-8, documented at 800 Gb/s XDR InfiniBand or 2 x 400 GbE. No
Ultra Ethernet transport support was found in the ConnectX-8
documentation, so the design runs **RoCEv2 over 2 x 400 GbE per GPU**,
one port per plane (dual plane), on switch silicon that is UEC-ready. It
is not "Ultra Ethernet end to end" and does not claim to be.

Sizing (computed, assumption: 102.4 Tb/s switches as 256 x 400G, 2 tiers,
non-blocking): Phase 2, 18,000 GPUs, 2 planes, 282 leaf and 142 spine
switches; Phase 1, 8,496 GPUs, 1 plane at 400G (assumption to verify),
67 leaf and 34 spine.

## D11: target security levels

SL-2 for the OT electrical, mechanical, life safety and supervisory
zones; SL-3 for the DMZ. A design assumption, not the outcome of an
IEC 62443-3-2 risk assessment. IT zones carry no SL-T (outside the IACS
model). Fenced by NW-SLT-D11.

## Consequences

- OT Security shows zones and conduits as modelled, with the model as
  evidence; any edit that bypasses the DMZ turns OT-NET-03 red.
- The validator surfaced a site-model fidelity gap as a WARN
  (NW-SHARED-FEED): Building D generation (`gen_farm_d`, `mv_bus_d`,
  `stepup_xfmr_d`) feeds both rectifier paths, a common point that
  contradicts ADR-021 revision 3. It is part of the open DC-EPMS-076 model
  closure (roadmap P6); the assets are zoned with path A until then.
- Rack label (DC-EPMS-090, resolved by decision D13): the project called
  Building D racks "GB300 NVL144", a name that does not exist (NVL144 was
  the first branding of Vera Rubin, later renamed NVL72). They are GB300
  NVL72, and 200 kW per rack is a provisioned allocation. Sizing uses
  72 GPUs per rack.
- Not modelled: traffic inspection, firewall rule sets, addressing,
  wireless, the fire alarm signalling network itself, WAN carriers.

## References (checked for this ADR)

- IEC 62443-3-3 FR 5 (restricted data flow): SR 5.1 network segmentation,
  SR 5.2 zone boundary protection (secondary sources; verify against the
  purchased standard before quoting clause text).
- NVIDIA GB300 NVL72 product page and Enterprise Reference Architecture
  (NVL72 AI factory, Spectrum-X); NVIDIA ConnectX-8 SuperNIC user manual.
- Microsoft Azure and NVIDIA announcements of the GB300 NVL72 cluster on
  Quantum-X800 InfiniBand (October 2025).
- Ultra Ethernet Consortium specification 1.0 (June 2025); Cisco Nexus
  Hyperfabric reference architecture with GB300 NVL72.
