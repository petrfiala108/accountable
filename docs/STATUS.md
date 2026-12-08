# Status

## How to run

```
npm install
npx playwright install chromium        # once, for the end-to-end tests
npm run precompute:synthetic           # writes data/rom/<rom_key>/ (synthetic library)
npm run dev                            # backend :8000 + dashboard http://localhost:5173
npm test                               # everything
```

Post measurements to `POST http://127.0.0.1:8000/api/measurements` (example payload in `docs/spec.md` section 8).

## Build phases (docs/plan.md)

| Phase | State |
|---|---|
| 1 Walking skeleton | done |
| 2 Transient 1D and data quality | done (Bell–Delaware textbook check pending, see below) |
| 3 CalculiX precompute | blocked: CalculiX (`ccx`) is not installed |
| 4 Live ROM, initial state, fingerprint | not started |
| 5 EN 13445 damage | not started |
| 6 API completion, exports | not started |
| 7 Dashboard | not started (mockups needed first) |
| 8 ANSYS acceptance | manual, user |

## History

- 2026-12-08: `docs/intent.md` refined with the user (exchanger type, inlets, critical locations, damage method, standard, outage handling, frontend, validation). Added a parametric geometry file, STEP CAD export and CSV exports for checking results in ANSYS. Added a 3D dashboard view with stress and damage markers at the critical locations. `docs/TECH_STACK.md` cleared; it now lists only `@react-three/fiber`.
- 2026-12-08: `docs/TECH_STACK.md` filled in with the user: Python/FastAPI/uv, SQLite, CalculiX + Gmsh offline, a Green's-function ROM, CadQuery, React + Vite + TS with R3F and uPlot, pytest + Vitest, run locally.
- 2026-12-08: Stack reviewed with a 1D thermal-hydraulic flow model added (Gnielinski / Bell–Delaware, CoolProp), flow-dependent step responses with recursive convolution, incremental rainflow, downsampled tables, SSE, heat-transfer CSV export for ANSYS. OpenFOAM moved to "later". Two open questions added to `docs/intent.md` (fluids, outlet measurements).
- 2026-12-08: Stress ROM convolution changed to a sliding window (exact step responses, settled history collapsed into a running sum); the exponential fit moved to "later".
- 2026-12-08: Stack reviewed for consistency: step responses per input and per stress tensor component plus metal temperature; EN 13445 stress types, plasticity correction and creep on primary stress; `materials.yaml`; strict timestamp order and saved model state; marker coordinates in `geometry.yaml`; extra tests (flow change, temperature-dependent properties, window, restart).
- 2026-12-08: Added points from an external review: data quality checks, multiaxial fatigue in four steps (rainflow for instants, Tresca of the tensor difference for ranges), creep-fatigue sum labelled as an MVP approximation, selectable initial state, validity flags, `calibration.yaml`, wider ROM validation cases, build order starting with a walking skeleton. The intent now limits use until validation (no safety decisions or EN 13445 compliance).
- 2026-12-08: `docs/spec.md` written: requirements (FR/NFR), architecture, config files, data model, API, dashboard design with the brand skill, security and coding conventions (no such skills exist yet), tests per stage, build stages, and open questions, conflicts and risks at the top.
- 2026-12-08: `docs/plan.md` written: files that change, eight phases (walking skeleton → transient 1D → CalculiX precompute → live ROM → EN 13445 damage → API and exports → dashboard → ANSYS acceptance), risks, and the tests that prove each phase. It adds six decisions to the spec (two fingerprints, synthetic ROM library, direct CalculiX reference runs, `@playwright/test`, BDF solver with CoolProp AbstractState, EN 13445 constants in a data file). Dashboard mockups are still to be made before phase 7.
- 2026-12-08: **Phase 1 (walking skeleton) done.** A posted measurement goes through ingestion → quality (pass-through) → steady counterflow 1D (constant h) → sliding-window ROM on the synthetic library (one flow level) → σ_n rainflow + Miner with one placeholder curve → SQLite → API → dashboard (status strip, one stress chart, placeholder 3D cylinder with band-coloured markers, live SSE). Tests: config and both fingerprints, ingestion (FR-1…5), durability (20 random kills, bit-identical), checkpoint (msgpack, no pickle), security (C6 bind/token, no stack traces), rainflow (ASTM E1049 example, incremental = batch on 1,000 random histories), ROM vs closed form, API; Vitest bands/format/SSE; Playwright smoke. Chain p95 ≈ 3 ms per measurement.
  - Tooling (R5): Python 3.12.12, CadQuery 2.8.0 and gmsh 4.15.2 install and run on Windows. **CalculiX is missing**: `uv run --directory precompute precompute check-tools` reports it. Phase 3 needs `ccx` on PATH (Windows build from calculix.de / bConverged, or the WSL2 fallback).
  - Deviations: no `manifest.json` is committed under `data/rom/` (the library and its manifest are generated; `npm run precompute:synthetic` rebuilds them). `docs/STANDARDS.md` not created yet: spec sections 10–11 move there once the user agrees (spec 0.1). The placeholder fatigue curve in `en13445_data.yaml` is not EN 13445 (marked as such).
  - Not done: dashboard mockups (needed before phase 7).
- 2026-12-08: **Phase 2 (transient 1D model and data quality) done.**
  - `geometry.yaml` has the full schema from spec 6.1: tubesheet type and simplified plate, tube pitch, layout, passes and joint, baffles with Bell–Delaware clearances, nozzles, and locations referencing a segment (`{segment, tube_pass}`) or a nozzle. The config checks that the baffle spacings fill the shell, that there is one inlet and one outlet nozzle per side, and that each location's x lies inside its segment. `materials.yaml` gained density, conductivity and specific-heat tables. `sensors.yaml` is new and required. `calibration.yaml` needs `valid_range` once `version > 0`.
  - Example exchanger changed: shell inner diameter 800 → 600 mm, so that 400 tubes at 25.4 mm pitch fill the bundle as Bell–Delaware assumes. There are 17 baffles at 300 mm with 600 mm end spacings, and the shell nozzles are at x = 300 and 5700 mm. The ROM key changed: run `npm run precompute:synthetic` again. The old folder `data/rom/961fc38142b13779/` is stale and can be deleted.
  - Correlations (`thermal/correlations.py`): Gnielinski with the Petukhov friction factor, Hausen for laminar flow, and the VDI blend between Re 2,300 and 10,000. Bell–Delaware (Taborek) with J_c, J_l, J_b, J_s and J_r, and shell-side pressure drop. Tube-side pressure drop with Kern return losses. Nozzles use pipe flow at the nozzle diameter. Wall property corrections: (Pr/Pr_w)^0.11 on the tube side and (μ/μ_w)^0.14 on the shell side.
  - Transient model (`thermal/model.py`): N segments per tube pass, a tube wall, and N shell segments, with any number of tube passes and the shell flow direction taken from the nozzles. Properties come from CoolProp `AbstractState` (HEOS), once per cell per step. Calibration factors apply per side and zone. Two flags are added: `PHASE_CHANGE_RISK` (within 5 K of saturation, at the location) and `OUT_OF_CALIBRATED_RANGE`. Fluid temperatures at a location are interpolated at its x position along the profile, so the tubesheet sees the inlet temperature and not the first cell's mean.
  - **Deviation from plan decision 5:** the step is not integrated with BDF. With properties frozen over a step the equations are linear, so each step is solved exactly by one matrix exponential with the inputs ramped linearly (first-order hold). There are no solver tolerances and the results are deterministic (NFR-5). The heat flux uses a log-mean weight of the cell inlet and outlet temperatures, which stays stable at zero flow. At 20 segments it is within 0.3 % of effectiveness–NTU.
  - Quality (`quality.py`): RANGE, JUMP (rate measured since the last accepted value), FROZEN, GAP_FILLED (interpolated, still assessed), GAP (> 10 s: inputs held, not assessed) and ENERGY_BALANCE (information only). A flagged signal is replaced by its last accepted value. Flagged steps add no damage and their interval counts as time not assessed. The checkpoint format is now version 2, so older checkpoints are refused.
  - Synthetic library: its heat transfer levels per location and flow level now come from the 1D correlations, as the CalculiX precompute will do.
  - Tests: `test_correlations.py` (hand calculations from the published formulas, continuity of the blends, Bell–Delaware factors within Taborek's ranges), `test_thermal.py` (ε-NTU for counterflow and 1-2 shells < 1 %, energy balance over a transient < 1 %, 20 vs 40 segments, saturation flag, calibration zones, zero flow, gap hold, determinism), `test_quality.py` (each flag, zero damage on flagged steps through the chain, hypothesis property for time not assessed), `test_performance.py` (1-hour transient: chain p95 ≈ 7 ms, replay ≈ 160× real time), and new config checks. `npm test`: 97 backend + 4 precompute + 13 Vitest + 1 Playwright, all passing.
  - **To check (like P4):** the Bell–Delaware coefficient table (`_BD_ROWS`, `_BD_EXPONENTS`) was copied from Taborek (HEDH) and has not yet been compared with a worked textbook example. Please check it against your source, or provide a worked example to turn into a test. The steel conductivity and specific heat in `materials.yaml` are typical values, not EN 10028-2.
  - Not supported yet: 60° tube layout (the Bell–Delaware tables cover 30, 45 and 90°), pass-partition bypass lanes, heat loss to ambient, and heat capacity of the shell or tubesheet in the 1D model.
  - Next: phase 3 needs CalculiX (`ccx`) on PATH. The plan does not start phase 4 before phase 3's exit tests pass.
