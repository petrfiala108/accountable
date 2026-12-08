# Plan: building the Digital Twin MVP

This plan explains how to build what `docs/spec.md` describes, which delivers `docs/intent.md` on the stack in `docs/TECH_STACK.md`. Requirement ids (FR-x, NFR-x, C-x, R-x) refer to the spec.

The work runs in **eight phases**. They follow the spec's five build stages (section 12), with stage 3 split into an offline half and a live half, and stage 5 split into API and dashboard. Each phase:

- ends with `npm test` passing (quick tests always, plus the `slow` CalculiX tests from phase 3 on, when the binary is installed)
- is a commit point
- adds a line to `docs/STATUS.md` saying what now works

No phase starts before the previous phase's exit tests pass (TECH_STACK: "every stage must have automated validation tests before the next one starts").

**Precondition.** The spec (section 12) and the course ask for three dashboard mockups before phase 1. `docs/mockups/` does not exist yet. Phases 1–6 do not depend on the mockups. Phase 7 does, so the look must be chosen before then.

---

## Decisions this plan adds to the spec

These are gaps or inconsistencies in the spec that the plan settles. Please check them.

1. **Two fingerprints instead of one (fixes a circular reference in FR-33/FR-43).**
   - **ROM key** = SHA-256 of `geometry.yaml` + `materials.yaml` + the precompute version. It names the folder `data/rom/<rom_key>/`.
   - **Run fingerprint** = SHA-256 of the ROM key + `calibration.yaml` + `sensors.yaml` + `manifest.json`. It is stored in `meta` and guards the damage history (FR-33).

   One hash can't name the ROM folder *and* include the manifest stored in that folder. Changing the calibration must not force a precompute rerun that takes hours.
2. **Synthetic ROM library.** `uv run precompute synthetic` writes a library in the real format (`responses.npz` + `manifest.json`), using analytic first-order step responses G(t) = G∞·(1 − e^(−t/τ)) per location, input and flow level.
   - The walking skeleton runs on it ("fake ROM" in spec stage 1).
   - All quick tests and the end-to-end test run on it, so they need no CalculiX.
   - Its convolution has a closed-form answer, so the sliding window can be tested exactly without CalculiX.
3. **Direct CalculiX reference runs.** `uv run precompute direct --bc <csv>` runs one CalculiX transient with time-varying boundary conditions taken from a boundary-conditions CSV (the same format as FR-36). It is the reference for the ROM accuracy tests (NFR-2) and is used only in `slow` tests.
4. **End-to-end tests use `@playwright/test`** in the repo, not the Playwright MCP. The MCP server currently fails to connect, and `npm test` has to run the end-to-end tests without an agent anyway. This adds one dev dependency to the stack.
5. **The 1D solver** uses `scipy.integrate.solve_ivp` with `method="BDF"`, fixed `rtol`/`atol` and a fixed maximum step, so the output is deterministic (NFR-5). Fluid properties use a CoolProp `AbstractState` per side (much faster than `PropsSI`), evaluated once per segment per step. *Changed in phase 2:* with properties frozen over a step the equations are linear, so each step is solved exactly with one matrix exponential (inputs ramped linearly) instead of BDF. It has no tolerances and is deterministic (see `docs/STATUS.md`).
6. **EN 13445 constants live in data, not code.** The welded class curves, the thickness, temperature and plasticity correction formulas and their constants go in `backend/src/twin/damage/en13445_data.yaml`, with each value citing its clause. The user checks this file against their copy of EN 13445-3 (see risk P4).

---

## Files that change

Only the docs exist so far, so almost every file is new. The phase column says when each file first appears. Later phases extend files that already exist.

### Root

| File | What it holds | Phase |
|---|---|---|
| `package.json`, `package-lock.json` | npm workspace (`frontend`). `test` runs `test:backend` (`uv run --project backend pytest`), `test:frontend` (`vitest run`) and `test:e2e` (`playwright test`) in turn and fails if any fails (C4). Also `dev` and `test:quick` | 1 |
| `playwright.config.ts` | starts the backend on a free port with a temporary database and the synthetic ROM, plus the Vite preview build | 1 |
| `.env.example` | `TWIN_BIND`, `TWIN_PORT`, `TWIN_INGEST_TOKEN` (empty), `TWIN_DB_PATH` | 1 |
| `.gitignore` | add `data/runs/`, `data/rom/*/` (except the committed example's `manifest.json`), `data/twin.sqlite` | 1 |
| `AGENTS.md` | the test commands and how to run the service | 1 |
| `docs/STATUS.md` | how to run it, what is done; updated every phase | every |
| `docs/STANDARDS.md` | spec sections 10 and 11 moved here once the user agrees (spec 0.1) | 1 |

### Data (`data/`)

| File | What it holds | Phase |
|---|---|---|
| `data/exchanger/geometry.yaml` | the example exchanger, `example: true` (spec 6.1, R11) | 1 (minimal), 2 (full) |
| `data/exchanger/materials.yaml` | example grades, such as P265GH and P355GH, with temperature tables, creep and fatigue data (spec 6.2). Values marked "example, check against EN 10028-2" | 1 (minimal), 5 (full) |
| `data/exchanger/calibration.yaml` | `version: 0`, all factors 1.0 | 1 |
| `data/exchanger/sensors.yaml` | ranges, rates, frozen times, gap limit, energy-balance tolerance | 2 |
| `data/rom/<rom_key>/` | `manifest.json`, `responses.npz`, `exchanger.step`, `exchanger-simplified.step`, `exchanger.glb` (generated, gitignored) | 3 |

### Backend (`backend/`)

| File | What it holds | Phase |
|---|---|---|
| `backend/pyproject.toml`, `uv.lock`, `.python-version` | Python 3.12. FastAPI, uvicorn, pydantic, SQLAlchemy, NumPy, SciPy, CoolProp, msgpack, PyYAML, sse-starlette. Dev: pytest, httpx, ruff, mypy, hypothesis | 1 |
| `src/twin/main.py` | CLI: `serve`, `init-state`, `new-run`; the startup sequence (spec 5.4) | 1, 4 |
| `src/twin/config.py` | pydantic models for the four YAML files (`extra="forbid"`), loading, both fingerprints | 1, 4 |
| `src/twin/units.py` | the only place that converts between SI and engineering units (bar g ↔ Pa abs, °C ↔ K, MPa ↔ Pa) | 1 |
| `src/twin/ingest.py` | payload validation, ordering, duplicate detection by payload hash, durable insert (FR-1…5) | 1 |
| `src/twin/worker.py` | the single ordered processing loop, batches of 100, checkpoints, catch-up, lag, SSE publish (spec 5.3) | 1, 4 |
| `src/twin/quality.py` | FR-6…8: flags, last-accepted hold, gap fill, time not assessed | 1 (pass-through), 2 |
| `src/twin/thermal/geometry.py` | derives segment areas, hydraulic diameters and Bell–Delaware factors from `geometry.yaml` | 1, 2 |
| `src/twin/thermal/correlations.py` | Gnielinski, laminar, transitional blend, Bell–Delaware, nozzle pipe flow, pressure drop (FR-10, 12) | 2 |
| `src/twin/thermal/model.py` | `step(th_state, model_input, dt) -> (th_state, LocationBC[4])`; steady solve; saturation check (FR-9, 11, 13, 14) | 1 (steady), 2 |
| `src/twin/rom/library.py` | loads and validates `manifest.json` + `responses.npz` | 1 |
| `src/twin/rom/convolution.py` | sliding window, settled sums, bilinear interpolation in (log h_tube, log h_shell), pressure scaling (FR-15…19) | 1 (simple), 4 |
| `src/twin/rom/initial_state.py` | `steady`, `record` and `known` modes (FR-20) | 4 |
| `src/twin/damage/rainflow.py` | incremental four-point rainflow with residue and cycle timestamps (FR-23) | 1 |
| `src/twin/damage/multiaxial.py` | σ_n projection, Tresca of the tensor difference (FR-22, 24) | 1 (σ_n only), 5 |
| `src/twin/damage/en13445.py`, `en13445_data.yaml` | curves and corrections (FR-25), N allowed | 1 (one curve), 5 |
| `src/twin/damage/creep.py` | t_r interpolation, safety factor, clamping (FR-27) | 5 |
| `src/twin/damage/accumulate.py` | `damage.step(...)`: D_f, D_c, residue estimate, time not assessed, linear sum (FR-26, 28) | 1, 5 |
| `src/twin/validity.py` | flag bits, `combine`, `is_valid`, plain-English reasons (FR-29, 30) | 1, 5 |
| `src/twin/storage/schema.py` | SQLAlchemy Core tables and indexes (spec 7.1), WAL, `meta` | 1 |
| `src/twin/storage/repo.py` | upserts, range queries, resolution choice | 1, 6 |
| `src/twin/storage/downsample.py` | 1-minute and 1-hour buckets (spec 7.3) | 6 |
| `src/twin/storage/checkpoint.py` | msgpack + NumPy (de)serialisation with a schema version, no pickle (FR-32) | 1 |
| `src/twin/api/app.py` | FastAPI factory, problem+json errors, bind and token check (C6), static frontend in production | 1 |
| `src/twin/api/measurements.py`, `results.py`, `state.py`, `stream.py`, `config.py`, `exports.py` | the endpoints in spec section 8 | 1 (measurements, state, results, stream), 6 (rest) |
| `src/twin/exports/csv.py` | streamed CSV with the safety header and formula-injection escaping | 6 |
| `src/twin/exports/files.py` | STEP/glb passthrough from the ROM folder, geometry JSON | 6 |
| `tests/conftest.py` | temporary database, synthetic ROM fixture, TestClient, transient generators | 1 |
| `tests/test_*.py`, `tests/hand_calcs/*.yaml` | see Proof | every |

### Precompute (`precompute/`)

| File | What it holds | Phase |
|---|---|---|
| `precompute/pyproject.toml`, `uv.lock` | CadQuery, gmsh, NumPy, SciPy, meshio; depends on `twin` (path dependency) for the config models | 1 (synthetic only), 3 |
| `src/precompute/cli.py` | `build`, `synthetic`, `direct`, `sensitivity`, `check-tools` | 1, 3 |
| `src/precompute/synthetic.py` | the analytic library (decision 2) | 1 |
| `src/precompute/cad.py` | CadQuery model from `geometry.yaml`: full and simplified STEP, glb with named parts and a translucent bundle cylinder | 3 |
| `src/precompute/mesh.py` | Gmsh meshing, refinement at the locations, `.inp` export, node sets for the location points and the through-wall lines | 3 |
| `src/precompute/calculix.py` | writes thermal and structural decks per case, runs `ccx` (argument list, no shell), resumable per case (NFR-4) | 3 |
| `src/precompute/submodel.py` | the tube-to-tubesheet cell submodel driven by the plate model (R3) | 3 |
| `src/precompute/extract.py`, `linearize.py` | results at the points, membrane + bending through the wall (FR-21) | 3 |
| `src/precompute/library.py` | windows (FR-19), directions n (FR-22), `responses.npz`, `manifest.json` (FR-43) | 1 (format), 3 |
| `src/precompute/sensitivity.py` | ±30 % heat transfer report (FR-44) | 3 |
| `tests/test_*.py` | see Proof | 1, 3 |

### Frontend (`frontend/`)

| File | What it holds | Phase |
|---|---|---|
| `package.json`, `vite.config.ts`, `tsconfig*.json`, `index.html`, `eslint.config.js`, `.prettierrc` | Vite + React + TS strict, dev proxy `/api`, Vitest config | 1 |
| `src/api/schema.d.ts` | generated by `openapi-typescript` from FastAPI's schema (`npm run gen:api`) | 1 |
| `src/api/client.ts`, `sse.ts` | fetch with problem+json errors; SSE with reconnect and refetch from the last timestamp | 1 |
| `src/state/store.ts` | selected location, colour mode, range, replay cursor, buffered live updates | 1, 7 |
| `src/theme/tokens.css`, `fonts.ts` | brand variables, light and dark values (C5), `@fontsource` Instrument Sans and JetBrains Mono | 1, 7 |
| `src/lib/format.ts`, `bands.ts`, `flags.ts`, `resolution.ts` | units on every number (C3), the four bands (C1), flag text (C2), resolution choice | 1, 7 |
| `src/components/StatusStrip.tsx`, `ExchangerView.tsx`, `Marker.tsx`, `Legend.tsx`, `LocationPanel.tsx`, `LocationList.tsx`, `TimeSeriesChart.tsx`, `RangeBar.tsx`, `ReplaySlider.tsx`, `EmptyStates.tsx`, `SafetyFooter.tsx` | spec section 9 | 1 (bare chart + one marker), 7 |
| `src/views/Dashboard.tsx`, `src/App.tsx`, `src/main.tsx` | the one page | 1, 7 |
| `tests/*.test.ts(x)` | Vitest, see Proof | 1, 7 |
| `e2e/*.spec.ts` | Playwright, see Proof | 1, 7 |

---

## Order of work

### Phase 1: Walking skeleton (spec stage 1)

**Goal:** a posted measurement goes through every stage of the chain, using deliberately simple models, and shows up in the dashboard.

1. **Tooling check (R5).** `uv run precompute check-tools` reports the versions of Python, CadQuery, gmsh and `ccx`. Install CadQuery and gmsh now, even though phase 3 is the first to use them, so that any Windows problem appears on day one. If CalculiX doesn't run natively, set up the WSL2 fallback now.
2. **Scaffolding:** the root `package.json` with `npm test` (C4), the backend and precompute uv projects, the Vite app, ruff/mypy/ESLint configs, `.env.example`, and the Playwright config.
3. **Config:** pydantic models for `geometry.yaml`, `materials.yaml` and `calibration.yaml`, with only the fields this phase needs plus `extra="forbid"`. Minimal example files. Both fingerprints (decision 1).
4. **Synthetic ROM:** `precompute synthetic` writes the real file format. `rom/library.py` loads it.
5. **Storage:** all tables from spec 7.1 (the downsample tables stay empty until phase 6), WAL mode, upserts, and checkpoints in msgpack.
6. **Ingestion (FR-1…5):** validation, 422/409/413, duplicate handling, and a durable insert before the 202.
7. **Chain with simple models:**
   - `quality` passes everything through
   - `thermal` solves steady state only, with constant heat transfer
   - `rom` uses convolution at one flow level with no interpolation
   - `damage` uses σ_n, incremental rainflow and Miner's rule with one placeholder curve
   - `validity` sets `UNCALIBRATED` and `UNKNOWN_INITIAL_STATE`

   The module signatures are the final ones from spec 5.2.
8. **Worker:** ordered batches, a checkpoint every 60 s and on shutdown, catch-up on start, lag, SSE `update` and `status` events.
9. **API:** `POST /measurements`, `GET /state`, `GET /results`, `GET /stream`, `GET /health`. Bind and token check (C6). Errors as problem+json.
10. **Bare dashboard:** the status strip, one uPlot chart of σ_eq for one location, and the glb placeholder (a cylinder built in code) with one marker coloured by band. Live updates over SSE. Fonts and tokens from the brand skill.
11. **End-to-end smoke test** (see Proof).

**Exit:** ingestion, durability, rainflow-basics, checkpoint and smoke end-to-end tests pass.

### Phase 2: Transient 1D model and data quality (spec stage 2)

1. Full `geometry.yaml` schema (spec 6.1) and the derived geometry: segment areas, hydraulic diameters, and the Bell–Delaware J and R factors.
2. Correlations (FR-10, 12): each one a pure function with a cited source, and each tested on its own against a textbook example.
3. Transient model (FR-9): N segments per side plus a wall, BDF integration (decision 5), and CoolProp `AbstractState` (FR-11). Calibration factors (FR-13). The `PHASE_CHANGE_RISK` flag (FR-14).
4. Assignment of a segment or nozzle to each location, giving the `LocationBC` per location.
5. `sensors.yaml` and all quality flags (FR-6…8), including `ENERGY_BALANCE` when outlet temperatures are given. Last-accepted hold, gap fill, zero damage on flagged steps, and time not assessed (C7).
6. Performance test with the synthetic ROM (NFR-1).

**Exit:** 1D, correlation and quality tests pass. p95 ≤ 50 ms per measurement with the synthetic ROM.

### Phase 3: Offline precompute with CalculiX (first half of spec stage 3)

1. `cad.py`: CadQuery model of shell, channel, tubesheets, nozzles and the bundle. Full and simplified STEP (equivalent plate per EN 13445-3 Clause 13), and the glb with named parts.
2. `mesh.py`: Gmsh mesh with refinement at the four locations and node sets for the points and the linearization lines.
3. `calculix.py`:
   - for each location, input (T_tube, T_shell) and flow level, a transient thermal run for a unit step, then a structural run at each saved time
   - one unit-pressure run per side
   - resumable per case, with each case's working directory in `data/runs/`
4. `submodel.py`: the tube-to-tubesheet cell, driven by displacements from the plate model (R3).
5. `extract.py` and `linearize.py`: the six components and the metal temperature at each point; membrane + bending at welded locations (FR-21).
6. `library.py`: window lengths (FR-19), directions n (FR-22), the library and its manifest (FR-43).
7. `direct` command (decision 3) and `sensitivity` command (FR-44).
8. Coarse-mesh mode (`--coarse`) for the `slow` tests, so they run in minutes rather than hours.

**Exit:** precompute unit tests pass. A coarse `build` of the example exchanger finishes and the library loads in the backend. The mesh-convergence check for the four points is recorded in `STATUS.md`.

### Phase 4: Live stress ROM, initial state and fingerprint (second half of spec stage 3)

1. Sliding window with settled sums (FR-17), bilinear interpolation in log h (FR-18), `OUT_OF_ROM_RANGE`, pressure scaling (FR-16).
2. Initial-state modes (FR-20), `POST /initial-state`, and the `init-state` CLI.
3. Run-fingerprint guard (FR-33) and `new-run`.
4. Startup sequence (spec 5.4) in full.
5. Accuracy runs against `precompute direct` for the five validation cases (open question 9).

**Exit:** exact tests against the synthetic library pass. The `slow` ROM accuracy tests pass (≤ 2 % of the peak range per location), as do W vs 2W and the initial-state and fingerprint tests. **Decision point:** if any location is above 2 % in the temperature-dependent case, add temperature levels (C9, R6). If the case with a flow change in the middle of a transient fails, add denser flow levels (R1). Record the outcome in `STATUS.md` before phase 5.

### Phase 5: Full EN 13445 damage and validity (spec stage 4)

1. Multiaxial ranges from the tensor difference with Tresca (FR-24).
2. `en13445_data.yaml` and every correction (FR-25): temperature, thickness, surface, mean stress, and the plasticity factors k_e and k_ν. The `PLASTICITY_CORRECTION` flag.
3. Fatigue: closed cycles stored with all their correction factors (for hand checking), plus the residue estimate (FR-26).
4. Creep (FR-27): primary membrane stress only, above the creep range start, with clamping and its flag. Refuse to run creep if the safety factor or the creep range start is missing (open question 4).
5. Total damage with the method label (FR-28). All validity flags and reasons (FR-29, 30).
6. Full `materials.yaml` schema.

**Exit:** all damage tests pass against hand calculations prepared from the user's copy of the standard (see P4). The incremental rainflow matches the batch rainflow.

### Phase 6: API completion, downsampling and exports (spec stage 5, backend)

1. Downsampling (spec 7.3) and automatic resolution, with the 31-day limit at 1 s.
2. The remaining read endpoints: measurements, locations, cycles, damage, config.
3. Exports (FR-36): measurements, boundary conditions and stresses CSV (streamed, with the safety header and escaping), STEP full and simplified, glb, geometry JSON.
4. Regenerate `schema.d.ts`.
5. Performance check for R10: a large export while ingesting.

**Exit:** API contract, export and downsampling tests pass. Lag stays under 5 s during a 30-day CSV export.

### Phase 7: Complete dashboard (spec stage 5, frontend)

1. The look from the chosen mockup, following spec section 9 and the brand skill.
2. The 3D view with the real glb, the markers, the band legend, the Stress | Damage switch, selection, a tooltip and Reset view. The location list as the keyboard and no-WebGL fallback.
3. Charts: the three input charts, stress with metal temperature, damage. Flagged periods shaded, a shared cursor and zoom, and min/max bands at 1-minute and 1-hour resolution.
4. Range bar, replay slider (1×, 10×, 60×, 600×), the "Replay" badge, and Live with buffered updates.
5. The four states (spec 9.5) and the safety footer.

**Exit:** Vitest and Playwright tests pass. Screenshots of each state are saved and compared with the mockup.

### Phase 8: Acceptance against ANSYS (manual, user)

This phase writes no code. It proves success criterion 2.

1. Run the five validation transients through the service. Export the boundary-conditions CSV, the stresses CSV and the STEP.
2. The user reruns them in ANSYS and compares the stresses per location (≤ 5 %).
3. Record the results in `docs/STATUS.md` and in `docs/validation.md`.

---

## Risks

The spec lists R1–R11 (section 13). The plan keeps them and attaches each one to the phase where it is decided. Below are the risks to the plan itself, the riskiest first.

| # | Risk | Where | What we do |
|---|---|---|---|
| P1 | **ROM accuracy misses 2 %** for a flow change in the middle of a transient (R1) or with temperature-dependent properties (R6). This is the core physics bet. | phase 4 | Test these two cases first in phase 4. The fallbacks (denser flow levels, temperature levels) are known and only change the library dimensions. Keep `convolution.py` written over arbitrary interpolation axes from the start, so adding a third axis is cheap. |
| P2 | **Windows tooling** (CalculiX, gmsh, CadQuery on 3.12) blocks phase 3 (R5). | phase 1 | `check-tools` runs in phase 1. WSL2 fallback for precompute only. The backend never imports CadQuery or gmsh, so the live service is unaffected. |
| P3 | **Precompute runtime.** 4 locations × 2 inputs × 25 flow combinations × transient + structural runs could take a day or more. | phase 3 | Resumable per case. Coarse mode for tests. Run cases in parallel processes. One thermal run serves every location (the locations are points in the same model), so the count is inputs × flow levels, not × locations. |
| P4 | **EN 13445 data correctness.** If the agent writes both the curve constants and the hand-calculation tests from memory, a wrong constant passes its own test. | phase 5 | Constants in one data file citing clauses. The user checks `en13445_data.yaml` against the standard and prepares at least three hand calculations (`tests/hand_calcs/`) independently. Until then, phase 5 is "done, not verified". |
| P5 | **Tube-to-tubesheet submodel** (R3) adds a second FE model and a coupling step. It's the least-defined piece of the spec. | phase 3 | Build it last in phase 3. If it slips, ship the location with the plate result and a blocking flag `SUBMODEL_MISSING`, and say so in `STATUS.md`. |
| P6 | **1D speed.** CoolProp calls and BDF per measurement could exceed 50 ms. | phase 2 | `AbstractState`, properties evaluated once per segment per step, and the performance test in phase 2 before anything is built on top. Fallback: property tables precomputed over the operating range and interpolated. |
| P7 | **Determinism across restart** (NFR-3, NFR-5) breaks silently, for example through float order in sums or an adaptive solver step depending on batch boundaries. | phase 1 on | The durability test compares stored rows **bit for bit**, from phase 1 on. The worker integrates each measurement interval separately, so batch boundaries don't change results. |
| P8 | **Example data is made up** (R11, open questions 1–4). Everything up to phase 7 is proven only on the example. | all | `example: true` is shown in the status strip. Phase 8 can't start until the user supplies the real `geometry.yaml` and `materials.yaml`. |
| P9 | **Mockups missing** before the look is built. | phase 7 | Phase 1 uses tokens only. The mockups are made before phase 7. |
| P10 | **What could break between phases:** a later phase changes a module signature or the checkpoint format and breaks stored state. | every | The signatures are fixed in phase 1 (spec 5.2). The checkpoint has a schema version and loading a different version is refused with a clear message. Any schema change starts a new run in development. |

**Rejected options:**

- Building the precompute before the walking skeleton. That would mean hours of CalculiX before anything runs end to end.
- Testing the ROM only against CalculiX. The synthetic library gives exact, fast tests, and CalculiX checks only the physics.
- Using the Playwright MCP for the end-to-end tests. It can't be part of `npm test`.

---

## Proof

`npm test` runs everything: pytest (backend and precompute), Vitest, and Playwright. `npm run test:quick` skips `slow`. Tests that need CalculiX are marked `slow` and skipped, with a visible reason, when `ccx` is missing.

### Unit and integration tests (pytest)

| File | Tests | Pass criterion | Phase |
|---|---|---|---|
| `backend/tests/test_config.py` | valid example loads; unknown key, missing unit field and bad type are each rejected with a clear message; both fingerprints are stable and change when their inputs change | exact | 1 |
| `backend/tests/test_ingest.py` | single and batch; batch of 3,601 → 413; body over 2 MB → 413; naive timestamp → 422; NaN/inf → 422; out of order → 409 with `last_timestamp`; same timestamp and payload → counted duplicate; same timestamp, different payload → 409; implausible value → stored, not rejected | exact responses (FR-1…5) | 1 |
| `backend/tests/test_durability.py` | kill the worker at random points in a batch (subprocess, 20 seeds), restart, compare with an uninterrupted run | stored rows identical bit for bit (NFR-3, NFR-5) | 1 |
| `backend/tests/test_checkpoint.py` | round trip of every state type; a different schema version is refused; contains no pickle | exact | 1 |
| `backend/tests/test_security.py` | non-local bind without a token refuses to start; with a token, POST without or with the wrong bearer → 401; CSV formula escaping; no stack trace in a 500 response | exact (spec 10) | 1, 6 |
| `backend/tests/test_quality.py` | each flag on a synthetic signal (RANGE, JUMP, FROZEN, GAP ≤ 10 s fill, GAP > 10 s hold, ENERGY_BALANCE); a flagged step adds **zero** damage; time not assessed adds up to the flagged duration (property test with hypothesis) | exact (FR-6…8, C7) | 2 |
| `backend/tests/test_correlations.py` | Gnielinski, laminar, transition blend continuity at Re 2,300 and 10,000; Bell–Delaware against a worked textbook example; pressure drop | < 1 % | 2 |
| `backend/tests/test_thermal.py` | steady state vs effectiveness–NTU for counterflow and the actual pass arrangement; energy balance over a transient (stored + transferred = in − out); segment-count convergence (20 vs 40); saturation flag | < 1 % (NFR-2) | 2 |
| `backend/tests/test_rom_synthetic.py` | convolution against the closed-form answer for a step, a ramp and random steps; settled sum equals the full sum; pressure scaling; bilinear interpolation reproduces the grid points exactly; out-of-range clamping and flag | ≤ 1e-9 relative | 1 (step), 4 |
| `backend/tests/test_window.py` | window W vs 2W on the five validation transients | < 0.5 % (NFR-2) | 4 |
| `backend/tests/test_initial_state.py` | `steady`, `record` (no damage stored during replay), `known`; the flag clears after exactly one window; `POST /initial-state` → 409 after the first processed measurement | exact (FR-20) | 4 |
| `backend/tests/test_fingerprint.py` | changing any YAML or the manifest stops adding damage with a message naming both fingerprints; `new-run` starts a fresh database | exact (FR-33) | 4 |
| `backend/tests/test_rom_vs_calculix.py` (`slow`) | ROM vs `precompute direct` for constant flow, a fast flow change, a flow change in the middle of a temperature transient, combined T/flow/p, and temperature-dependent properties | ≤ 2 % of the peak range per location (NFR-2, C9) | 4 |
| `backend/tests/test_rainflow.py` | ASTM E1049 example; incremental equals batch on 1,000 random histories split at random points; residue kept across a checkpoint | exact | 1 |
| `backend/tests/test_multiaxial.py` | proportional case (equals the scalar range); rotating principal stresses vs hand calculation; direction n from the precompute | to 0.1 % | 5 |
| `backend/tests/test_en13445.py` | each correction on its own and each welded class curve against `tests/hand_calcs/*.yaml`; plasticity correction just below and above 2 Rp0.2/T; endurance limit behaviour | to 0.1 % | 5 |
| `backend/tests/test_creep.py` | constant σ and T gives Δt / t_r; interpolation log t vs log σ and linear in T; below the creep range start → zero; outside the data → clamped and flagged; missing safety factor → refuses | exact | 5 |
| `backend/tests/test_damage_total.py` | D = D_f + D_c with the method label; residue estimate not stored as damage | exact (FR-26, 28) | 5 |
| `backend/tests/test_validity.py` | every flag maps to blocking or information as in the FR-29 table; reason text for each | exact | 5 |
| `backend/tests/test_api.py` | every endpoint in spec 8: shape matches the OpenAPI schema; `from` inclusive and `to` exclusive; resolution choice keeps ≤ ~2,000 points; 31-day limit at 1 s → 400 | exact | 1, 6 |
| `backend/tests/test_downsample.py` | min/max/mean and OR of flags for 1 min and 1 h equal those computed from the 1 s rows | exact | 6 |
| `backend/tests/test_exports.py` | CSV headers and units; the boundary-conditions CSV round-trips into `precompute direct`; STEP and glb served from the ROM folder only; safety line in every CSV | exact | 6 |
| `backend/tests/test_performance.py` | a 1-hour synthetic transient: p95 per measurement; replay of 1 hour of stored measurements | p95 ≤ 50 ms; replay ≥ 20× (NFR-1) | 2, 4, 5 |
| `precompute/tests/test_synthetic.py` | library format valid; manifest matches the arrays | exact | 1 |
| `precompute/tests/test_cad.py` | the model builds from the example; STEP and glb files exist with the named parts; the simplified variant has a solid tubesheet; the location points lie on the surface | exact | 3 |
| `precompute/tests/test_linearize.py` | linearization of an analytic linear + quadratic through-wall distribution | to 0.1 % | 3 |
| `precompute/tests/test_calculix.py` (`slow`) | a flat plate with a step in surface temperature vs the analytic solution (erfc / series); unit pressure on a cylinder vs Lamé; resume skips finished cases | < 2 % | 3 |

### Frontend unit tests (Vitest)

| File | Tests | Pass criterion | Phase |
|---|---|---|---|
| `frontend/tests/bands.test.ts` | band edges for damage and utilisation, including exactly 0.1, 0.5 and 1.0 | exact (C1) | 1 |
| `frontend/tests/format.test.ts` | every quantity shows its unit; damage format; timestamps in local time | exact (C3) | 1 |
| `frontend/tests/flags.test.ts` | plain-English text and tooltip method name for every flag | exact (C2) | 7 |
| `frontend/tests/resolution.test.ts` | range → resolution choice | exact | 7 |
| `frontend/tests/replay.test.ts` | SSE updates buffered during replay and applied on Live; cursor at each speed | exact | 7 |
| `frontend/tests/sse.test.ts` | reconnect refetches from the last timestamp without gaps or duplicates | exact | 1 |

### End-to-end tests (Playwright, against a real backend with the synthetic ROM and a temporary database)

| File | Scenario | Pass criterion | Phase |
|---|---|---|---|
| `frontend/e2e/smoke.spec.ts` | open the dashboard with no data and see the "No measurements received" state; post 60 s of a transient; see the status strip go Live and the chart and marker update | values in the panel equal `GET /state` | 1 |
| `frontend/e2e/dashboard.spec.ts` | post a start-up transient with one frozen-sensor period; the switch changes the marker colours; clicking a marker opens its charts; the flagged period is shaded; "Why flagged" shows the reason | DOM values equal the API values; screenshots saved | 7 |
| `frontend/e2e/replay.spec.ts` | replay a loaded range at 60×; the "Replay" badge shows; new live data is posted during replay and appears only after pressing Live | exact | 7 |
| `frontend/e2e/states.spec.ts` | service stopped → "Cannot reach the service"; lag over 5 s → "Catching up"; fingerprint mismatch → full-page message | text matches spec 9.5 | 7 |
| `frontend/e2e/exports.spec.ts` | download each export for a range; the CSV has the safety line and the expected row count | exact | 7 |

### Manual proof (phase 8)

| Check | Criterion |
|---|---|
| The five validation transients rerun in ANSYS from the exported STEP and boundary-conditions CSV, compared with the exported stresses CSV | ≤ 5 % per location (success criterion 2) |
| `/api/cycles` for one transient recalculated by hand from the standard | matches (success criterion 3) |
