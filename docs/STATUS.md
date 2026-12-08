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
| 2 Transient 1D and data quality | not started |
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
