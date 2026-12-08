# Spec: Digital Twin MVP

Requirements and design for the MVP described in `docs/intent.md`, using the stack in `docs/TECH_STACK.md`. This file is detailed enough to write `docs/plan.md` from it.

Requirement ids (FR-x, NFR-x) are referenced by the plan and the tests.

---

## 0. Read first: concerns, choices and open questions

### 0.1 Skills used

- `.claude/skills/` holds only one skill, **brand** (fonts, colours, surfaces, tone). It is applied to the whole dashboard (section 9) and to the wording of labels, messages and API errors.
- No security, UX or coding-convention skill exists in the repo or in the user's skill folder. Sections 10 and 11 therefore set out the conventions chosen for this project. They should be moved into skills (or `docs/STANDARDS.md`) if the user agrees with them.
- Other repo rules followed: `AGENTS.md` (update `docs/STATUS.md`), `.claude/settings.json` (`.env` is never read by the agent; `git push` needs approval; `npm test` is the allowed test command).

### 0.2 Conflicts and the option chosen

| # | Conflict | Chosen | Why |
|---|---|---|---|
| C1 | The brand palette has five fixed colours. A stress or damage scale is usually a continuous colormap. | Markers use **four labelled bands** built from brand colours (Sea Green, Marigold, Coral, Raspberry) and always show the number with its unit. | This keeps the brand and makes the colours meaningful. A continuous rainbow scale would break the brand and is hard to read. Bands also work for colour-blind users when they come with numbers and a legend. |
| C2 | The brand tone asks for "no jargon". The users are stress engineers who need exact terms such as Tresca, structural stress and EN 13445 Clause 18. | Labels use plain words ("Stress", "Fatigue damage", "Metal temperature"). The exact method is named in tooltips, in the detail panel and in the API field descriptions. | Plain labels for scanning, exact terms where an engineer checks the method. |
| C3 | The brand says "money is always shown with its currency". The product shows no money. | The same rule is applied to **physical units**: every number carries its unit (MPa, °C, bar g, kg/s, h). Damage is shown as a plain fraction labelled "damage (1.0 = end of life)". | This is the spirit of the rule, and in this domain missing units are the commonest reading error. |
| C4 | The course harness and `.claude/settings.json` assume `npm test`. The backend is Python (pytest via uv). | A root `package.json` whose `npm test` runs `uv run pytest` and then `vitest run`, and fails if either fails. | One command for all tests, already allowed in the settings, without moving the backend away from Python. |
| C5 | The brand defines light and dark surfaces. | MVP ships **light mode**. All colours go through CSS variables with the dark values defined, so dark mode is a small later change. | It halves the UI testing in the MVP. The variables keep dark mode cheap. |
| C6 | The intent says one local user with no login. The measurement client may run on another machine on the plant network. | The service binds to `127.0.0.1` by default with no auth. It **refuses to start** on any other address unless an ingest token is set in `.env`; the token is then required on `POST` endpoints. | Safe default. No auth work if everything is local, and no silent exposure if it is not. |
| C7 | The intent says flagged measurements "do not add damage". Skipping their time is **non-conservative** for creep. | Flagged time adds no damage, but it is **counted and shown** per location as "Time not assessed (h)". | Keeps the intent's rule and makes the gap visible, so nobody reads the damage as complete. |
| C8 | The intent allows "glTF or STL". | glTF binary (`.glb`) only. | It holds several named parts (shell, tubesheets, nozzles) with materials in one file; `useGLTF` loads it directly. |
| C9 | Linear-elastic, constant material properties (TECH_STACK) against the 5 % target vs ANSYS. | Kept for the MVP, and checked in tests. **If the error exceeds 2 %** at any location, step responses are computed at several metal temperature levels and interpolated, as is already done for flow. | The cheapest model that might meet the target. The test decides whether it does. |

### 0.3 Open questions (need the user's answer)

1. **Fluids** (from intent). Which media flow on each side, and can either boil or condense? *Assumed until answered:* liquid water on both sides, single phase. Results are flagged when the local fluid comes within 5 K of saturation.
2. **Outlet measurements** (from intent). Are outlet temperatures and pressures measured? *Assumed:* optional fields in the API. When present they drive the energy-balance check and later calibration. Without them `calibration.yaml` stays at factor 1.0 and every result is flagged "not calibrated".
3. **Reference exchanger data.** Who supplies the real dimensions, material grades, weld details and weld classes for `geometry.yaml`? *Assumed:* the user. Until then a made-up example exchanger (marked as such) is used to build and test the chain.
4. **Creep safety factor and creep range start temperature** per material. *Assumed:* taken from EN 13445-3 Clause 19 and EN 10028-2 and entered by the user in `materials.yaml`. The service will not run creep without them.
5. **Network position of the measurement client.** Same machine, or plant network? This decides C6.
6. **Marker band thresholds.** *Assumed:*
   - damage: 0.1 / 0.5 / 1.0
   - stress utilisation (σ_eq / Rp0.2/T): 0.5 / 0.8 / 1.0

   Both are configurable.
7. **Reference (zero thermal stress) temperature.** *Assumed:* 20 °C, uniform.
8. **Pressure convention.** *Assumed:* gauge pressure in bar at the API (`bar g`). Absolute pressure for CoolProp uses 1.01325 bar.
9. **ANSYS validation transients.** Which 3–5 transients are run in ANSYS for the 5 % check? *Assumed:* start-up, shut-down, a flow step 100 % → 30 % → 100 %, a trip, and a pressure test. They should be agreed before stage 3.
10. **Data retention.** *Assumed:* keep all 1-second data in the MVP. That is about 25–30 GB per year (section 7.4). A likely later rule is to keep 1-second results for 90 days and the 1-minute and 1-hour tables for ever.

### 0.4 Main risks (details in section 13)

- **R1** Interpolating step responses between flow levels while the flow changes is an approximation (a linear time-varying system). It is the most likely cause of missing the 5 % target. The test case "flow change in the middle of a temperature transient" checks it.
- **R2** Heat transfer from the 1D model is uncertain (±20–30 %), most at the nozzles and the tubesheet. The 5 % criterion only compares stresses for the same boundary conditions (the CSV export). It says nothing about how well the real plant is matched.
- **R3** The tube-to-tubesheet joint needs a local (sub)model. An equivalent solid tubesheet plate cannot give the local peak stress there.
- **R4** The creep-fatigue linear sum and the creep approach without relaxation are MVP approximations (labelled as such).
- **R5** Tool installation on Windows (CalculiX binary, Gmsh and CadQuery wheels for Python 3.12) may cost time in stage 3.

---

## 1. Summary

A local service that takes inlet measurements (flow, pressure, temperature on the tube and shell sides) about once a second. For each measurement it computes:

1. fluid temperatures and heat transfer coefficients along the exchanger (1D thermal-hydraulic model)
2. the stress tensor and metal temperature at four critical locations (a reduced-order model from precomputed CalculiX step responses)
3. accumulated fatigue and creep damage per location following EN 13445

Everything is stored in SQLite. A browser dashboard shows the history, a 3D view with coloured markers and a replay slider. Export endpoints provide STEP, CSV and geometry data for checking results in ANSYS.

### 1.1 In scope

- the live calculation chain, with data-quality checks and validity flags
- the offline precomputation (CAD, mesh, CalculiX runs, step-response library)
- the API, SSE, storage with downsampling, restart from saved state
- the dashboard: charts, 3D markers, replay, flags
- exports: STEP (full and simplified), glTF, CSV (measurements, boundary conditions, stresses)
- the test suite proving each stage

### 1.2 Out of scope (later)

- full-field stress contours
- OpenFOAM
- Prony recursive convolution
- quantified uncertainty
- a dedicated creep-fatigue interaction method
- creep relaxation
- remaining-life prediction
- several exchangers or users, login, deployment
- dark mode (prepared only)

---

## 2. Users and usage

- **One user:** a stress or plant engineer on their own Windows computer.
- **Typical day:**
  - The measurement client posts data every second.
  - The engineer opens the dashboard, checks the current state and flags, and looks at a recent transient with the replay slider.
  - They export a time range to CSV and STEP to rerun it in ANSYS.
- **Setup (rare):**
  - Edit `geometry.yaml` and `materials.yaml`.
  - Run the precomputation (hours).
  - Start the service, optionally with a known initial state.

---

## 3. Functional requirements

### 3.1 Ingestion

- **FR-1** `POST /api/measurements` accepts one measurement or a batch of up to 3,600, with:
  - a timestamp
  - tube side and shell side: mass flow, inlet pressure and inlet temperature
  - optionally, outlet temperature and outlet pressure for each side
- **FR-2** Timestamps must be ISO 8601 with a time zone. They are stored in UTC. Naive timestamps are rejected (422).
- **FR-3** Measurements are processed in strict timestamp order.
  - A measurement older than the last stored one is rejected with 409. The response gives the last stored timestamp, so a buffering client can skip what was already received.
  - A repeated timestamp with an identical payload is ignored and counted as a duplicate (safe resend after an outage). A repeated timestamp with a different payload gets 409.
- **FR-4** Only structurally invalid input is rejected with 422: missing fields, wrong types, NaN or infinity. Physically implausible values are **stored and flagged** (FR-6), never rejected, so the record stays complete.
- **FR-5** Ingestion stores the measurement durably **before** processing and returns `202 Accepted` with counts. Processing happens in one ordered worker (section 5.3).

### 3.2 Data quality

- **FR-6** Each measurement gets quality flags per signal:
  - `RANGE`: outside the physical range configured per sensor
  - `JUMP`: change from the previous accepted value above a configured rate (for example K/s)
  - `FROZEN`: identical value for longer than a configured time
  - `GAP`: time since the previous measurement above 10 s (configurable)
  - `ENERGY_BALANCE`: duty on the tube side and shell side differs by more than a set share, only when outlet temperatures are given
- **FR-7** A measurement with any blocking flag (`RANGE`, `JUMP`, `FROZEN`) is *flagged*. The model is fed the last accepted value for that signal; the stresses are computed and stored with the flag `FROM_FLAGGED_INPUT`; the damage increment for that step is zero; the step's duration is added to "time not assessed" per location (C7).
- **FR-8** Gaps:
  - Up to 10 s: inputs are interpolated linearly, with the flag `GAP_FILLED`.
  - Longer than 10 s: the last values are held, results are flagged, and the gap duration counts as time not assessed.

### 3.3 1D thermal-hydraulic model

- **FR-9** A transient model of N segments per side (default 20) with a metal tube wall between them. It solves the energy balance per segment for every new measurement over the elapsed time step.
- **FR-10** Heat transfer coefficients:
  - tube side: Gnielinski for turbulent flow, with laminar (Nu = 3.66 / 4.36 or the Hausen form for developing flow) and transitional (linear blend, Re 2,300–10,000)
  - shell side: Bell–Delaware with baffle geometry from `geometry.yaml`
  - nozzles: pipe-flow Gnielinski at nozzle diameter
- **FR-11** Fluid properties come from CoolProp at the local temperature and absolute pressure. The fluid names are set in `geometry.yaml` under `fluids:`.
- **FR-12** For each critical location the model reports:
  - the fluid temperature and heat transfer coefficient on each side (from the segment or nozzle assigned in `geometry.yaml`)
  - the pressure drop per side (for checking only)
- **FR-13** Correction factors for heat transfer come from `calibration.yaml`. They default to 1.0 with the flag `UNCALIBRATED`.
- **FR-14** If the local fluid comes within 5 K of saturation, the flag is `PHASE_CHANGE_RISK` (open question 1).

### 3.4 Stress ROM

- **FR-15** For each location, input and flow level, the step-response library gives the six stress tensor components and the metal temperature as functions of time since a unit step. The inputs are tube-side fluid temperature and shell-side fluid temperature.
- **FR-16** Pressure stresses are the unit-pressure stress tensors times the gauge pressure, for each side.
- **FR-17** Thermal stress at time t is the sum of two parts:
  - the **window part**: each input change ΔT_k inside the window, times its step response at age t − t_k, interpolated at the current heat transfer coefficients
  - the **settled part**: G∞ × the sum of ΔT for older changes
- **FR-18** Interpolation between flow levels is bilinear in (log h_tube, log h_shell). Outside the precomputed range the nearest level is used, with the flag `OUT_OF_ROM_RANGE`.
- **FR-19** Window length per location and input: the time where the step response at the lowest flow level stays within 1 % of its final value, × 1.5. It is computed in precomputation and stored in the manifest.
- **FR-20** Initial state, chosen once before the first measurement:
  - `steady` (default): steady state at the first measurement, with the flag `UNKNOWN_INITIAL_STATE` until one window length has passed
  - `record`: a previous operating record (CSV) is replayed without storing damage
  - `known`: the user supplies the input values held for a given time before the first measurement
- **FR-21** Stress type per location (`geometry.yaml`):
  - `structural` at welds: membrane + bending from through-wall linearization, done in precomputation
  - `total` at unwelded locations

### 3.5 Damage

- **FR-22** Rainflow input per location: the signed scalar σ_n = nᵀ σ n. The direction n is fixed per location and taken from precomputation: the first principal direction of the step response with the largest stress range.
- **FR-23** Incremental rainflow (ASTM E1049 four-point method) on the turning points of σ_n, keeping the open residue between measurements. Each closed cycle records the timestamps of its two turning points.
- **FR-24** For each closed cycle, the stress range is the Tresca equivalent of the tensor difference σ(t_a) − σ(t_b) (EN 13445-3 Clause 18). This also handles a change of principal direction.
- **FR-25** EN 13445-3 Clause 18 corrections, with parameters from `geometry.yaml` (weld class, thickness, surface) and `materials.yaml`:
  - temperature, using the cycle's mean metal temperature
  - thickness
  - surface finish and mean stress (unwelded locations)
  - plasticity correction (k_e mechanical, k_ν thermal) when the range exceeds 2 × Rp0.2/T

  Then the number of allowed cycles is taken from the welded (class) or unwelded curve.
- **FR-26** Fatigue damage D_f = Σ n_i / N_i over closed cycles. The open residue is shown separately as a **conservative estimate** (residue counted as half cycles). It is not stored as damage.
- **FR-27** Creep damage D_c = Σ Δt_i / t_r(σ_i, T_i).
  - It is computed only while the metal temperature is above the creep range start in `materials.yaml`.
  - σ is the primary membrane stress from pressure. The secondary thermal stress is excluded and relaxation is not modelled.
  - t_r comes from creep rupture strength data at 10⁴, 10⁵ and 2·10⁵ h, interpolated as log t vs log σ and linearly in T, and divided by the creep safety factor (open question 4).
  - Outside the data range the result is clamped and flagged.
- **FR-28** Total D = D_f + D_c, always returned with `"method": "linear_sum_mvp_approximation"` and labelled "MVP approximation" in the UI.

### 3.6 Validity

- **FR-29** Every stored result row carries a bit set of flags:

  | Flag | Kind |
  |---|---|
  | `FROM_FLAGGED_INPUT` | blocking |
  | `GAP_FILLED` | blocking |
  | `UNKNOWN_INITIAL_STATE` | blocking |
  | `OUT_OF_ROM_RANGE` | blocking |
  | `OUT_OF_CALIBRATED_RANGE` | blocking |
  | `UNCALIBRATED` | blocking |
  | `PHASE_CHANGE_RISK` | blocking |
  | `CREEP_DATA_CLAMPED` | blocking |
  | `PLASTICITY_CORRECTION` | information |

- **FR-30** A result is *valid* only when it has no blocking flag. The dashboard shows valid, flagged and the reason (section 9).

### 3.7 Storage and restart

- **FR-31** Everything goes into SQLite: measurements and their flags, 1D results per location, stresses, cycles, damage, downsampled tables, model checkpoints and the configuration fingerprint.
- **FR-32** A model checkpoint is saved every 60 s and on clean shutdown. It holds:
  - the 1D state
  - the convolution windows and settled sums
  - the rainflow residue
  - the accumulated damage
  - time not assessed
  - the last processed timestamp

  On start, the worker loads the last checkpoint and reprocesses stored measurements after it. Writes are upserts, so reprocessing gives identical rows.
- **FR-33** Configuration fingerprint: the SHA-256 of `geometry.yaml`, `materials.yaml`, `calibration.yaml` and the ROM manifest. If it differs from the stored one, the service will not add to existing damage. It stops with a clear message, and the user must either start a new run (`--new-run`, a new database file) or revert the files.

### 3.8 API, SSE and exports

- **FR-34** Read endpoints for measurements, results, cycles, damage, current state, locations, configuration and health (section 8).
- **FR-35** SSE stream: one `update` event per processed measurement, at most one per second, sent as a summary per location. Also a `status` event (lag, last timestamp, worker state).
- **FR-36** Exports for a chosen time range and location:
  - measurements CSV
  - boundary conditions CSV (time, fluid temperature and heat transfer coefficient per side, for ANSYS tabular loads)
  - stresses CSV (six components, metal temperature, equivalent stress, flags)
  - STEP (full or simplified tubesheet)
  - glTF
  - geometry parameters (JSON)

### 3.9 Dashboard

- **FR-37** Charts over time: inputs, stresses and metal temperature per location, and damage per location. Flagged periods are shaded.
- **FR-38** A 3D view (rotate, zoom, pan, reset) with one marker per location.
  - A switch sets the marker colour to stress utilisation or damage.
  - Clicking a marker selects the location and opens its charts.
- **FR-39** A time slider replays any loaded range at 1×, 10×, 60× or 600×. A "Live" button returns to live updates.
- **FR-40** Current values per location: stress (MPa), metal temperature (°C), fatigue damage, creep damage, total damage (labelled MVP approximation), time not assessed (h) and validity.
- **FR-41** A service status strip: live, lagging or no data; the last measurement time; and the configuration and calibration versions.

### 3.10 Offline precomputation

- **FR-42** `uv run precompute build` runs, from `geometry.yaml` and `materials.yaml`:
  - CadQuery (STEP and glTF)
  - Gmsh (CalculiX `.inp`)
  - CalculiX transient thermal and static structural runs for each step case and flow level
  - result extraction at the locations
  - linearization
  - window lengths
  - the response library and its manifest
- **FR-43** The responses are stored in `data/rom/<fingerprint>/` as `responses.npz` plus `manifest.json` (inputs, flow levels, time grid, windows, directions n, stress types, versions). The service loads the library matching the current fingerprint.
- **FR-44** `uv run precompute sensitivity` reruns chosen cases with heat transfer at ±30 % and writes a report of stress and damage sensitivity per location.

---

## 4. Non-functional requirements

- **NFR-1 Throughput:** each measurement is processed within 50 ms at the 95th percentile on a typical laptop (4 locations, 20 segments, 1-hour windows). Replay after an outage runs at least 20× real time.
- **NFR-2 Accuracy:**
  - ROM vs direct CalculiX for the same boundary conditions: ≤ 2 % of the peak stress range per location (leaving room inside the 5 % vs ANSYS)
  - window W vs 2W: < 0.5 %
  - 1D steady state vs effectiveness–NTU: < 1 %
- **NFR-3 Durability:** an acknowledged (`202`) measurement is never lost. A kill at any moment, followed by a restart, gives the same results as an uninterrupted run.
- **NFR-4 Footprint:** the service uses one CPU core and under 1 GB of RAM. Precomputation may take hours and must be resumable per case.
- **NFR-5 Determinism:** the same inputs and configuration give bit-identical stored results (fixed solver tolerances, no unordered reductions).
- **NFR-6 Dashboard responsiveness:**
  - a chart range loads in under 1 s (at most about 2,000 points per series via automatic resolution)
  - replay runs at 30 fps or more for the markers
- **NFR-7 Traceability:** every stored result can be traced to the measurement, the configuration fingerprint and the software version that produced it.

---

## 5. Architecture

### 5.1 Repository layout

```
package.json                 # root: npm test -> pytest + vitest (C4)
backend/
  pyproject.toml, uv.lock
  src/twin/
    main.py                  # CLI: serve, init-state, new-run
    config.py                # load + validate YAML (pydantic), fingerprint
    api/                     # FastAPI routers: measurements, results, state, exports, stream
    ingest.py                # validation, ordering, duplicate handling, durable insert
    worker.py                # single ordered processing loop, checkpoints
    quality.py               # FR-6..8
    thermal/                 # 1D model: segments, correlations, solver
    rom/                     # library loading, interpolation, sliding window
    damage/                  # rainflow, ranges, EN 13445 corrections, curves, creep
    validity.py              # flag bits, FR-29..30
    storage/                 # SQLAlchemy Core tables, downsampling, checkpoints
    exports/                 # CSV, STEP/glTF passthrough, geometry JSON
  tests/
precompute/
  pyproject.toml
  src/precompute/            # cad.py, mesh.py, calculix.py, extract.py, linearize.py, library.py, sensitivity.py
data/
  exchanger/geometry.yaml, materials.yaml, calibration.yaml, sensors.yaml
  rom/<fingerprint>/manifest.json, responses.npz, exchanger.step, exchanger-simplified.step, exchanger.glb
  runs/                      # CalculiX working dirs (gitignored)
  twin.sqlite                # gitignored
frontend/
  src/ (api/, state/, components/, views/, theme/)
  tests/
```

### 5.2 Module boundaries

The calculation modules are **pure**: they take state and input, and return new state and output, without I/O. Only `worker.py`, `storage/` and `api/` touch the database or network. This makes each stage testable on its own, as TECH_STACK requires.

```
quality.check(meas, q_state)                  -> (flags, model_input, q_state)
thermal.step(th_state, model_input, dt)        -> (th_state, LocationBC[4])
rom.step(rom_state, LocationBC, inputs)        -> (rom_state, StressResult[4])
damage.step(dmg_state, StressResult, assessed) -> (dmg_state, DamageResult[4], Cycle[])
validity.combine(...)                          -> flags per location
```

### 5.3 Process model

- One process runs FastAPI (uvicorn) and **one worker thread**.
- `POST` handlers validate the input and insert the measurements in one transaction. A measurement only counts as received once that transaction is committed. The handler then wakes the worker.
- The worker reads unprocessed measurements in timestamp order and runs the chain. It writes results, cycles and damage in one transaction per batch of up to 100 measurements, and then publishes SSE events.
- A single writer means there are no write races. SQLite WAL mode lets the API read while the worker writes.
- **Lag** = newest received timestamp − newest processed timestamp. It is exposed in `/api/state` and in the status strip.

### 5.4 Startup sequence

1. Load and validate the YAML files and compute the fingerprint (FR-33).
2. Load the ROM library for the fingerprint, or stop with "Run `precompute build` first".
3. Open the database, check the stored fingerprint, and load the last checkpoint.
4. Check the bind address and ingest token (C6).
5. Start the worker, which catches up from the checkpoint, then start the API.

---

## 6. Configuration files

All files are YAML, loaded with `yaml.safe_load` and validated with pydantic models. Unknown keys are an error. Units appear in the key names.

### 6.1 `geometry.yaml` (single source of truth)

- `name`, `version`, `example: true|false`
- `shell`: inner diameter (mm), thickness (mm), length (mm)
- `channel`: the same fields
- `tubesheet`: thickness (mm), type (fixed), `simplified_equivalent: {E_ratio, nu}` per EN 13445-3 Clause 13
- `tubes`: count, outer diameter (mm), wall (mm), pitch (mm), layout (30/60/90/45°), passes, joint type (expanded / welded / both)
- `baffles`: count, spacing (mm), cut (%), clearances for Bell–Delaware
- `nozzles[]`: id, side, inlet/outlet, inner diameter (mm), thickness (mm), position (x, y, z mm), orientation
- `fluids`: `tube: Water`, `shell: Water` (CoolProp names)
- `materials`: map from part to grade (keys into `materials.yaml`)
- `locations[]`: id, name, position (x, y, z mm), part, `stress_type: structural|total`, `weld_class` (if welded), `surface` (if unwelded), `thickness_mm`, `segment` or `nozzle` reference for the boundary conditions
- `flow_levels`: per side, a list of mass flows (kg/s) for the step responses (default 5 levels from 20 % to 120 % of design)
- `design`: design flows, pressures and temperatures per side (for the ranges and the validity flags)

### 6.2 `materials.yaml`

Per grade:

- `standard` (for example "EN 10028-2")
- temperature tables of Rp0.2/T, Rm/T, E(T), α(T), λ(T), cp(T), ρ
- `creep`: `range_start_c`, a rupture strength table (temperatures × 10⁴/10⁵/2·10⁵ h), `safety_factor`
- `fatigue`: `unwelded_curve` parameters
- `reference_temperature_c` for the constant properties

### 6.3 `calibration.yaml`

- `version`, `date`, `fitted_on` (time range and data description), `valid_range` (flows, temperatures and pressures per side)
- factors on the heat transfer coefficient per side and per zone (bundle, nozzle, tubesheet)

`version: 0` means not calibrated.

### 6.4 `sensors.yaml`

Per signal: physical range, maximum rate of change, frozen time, plus the gap limit and the energy-balance tolerance. Kept apart from the geometry because it describes instruments, not the exchanger.

---

## 7. Data model (SQLite, SQLAlchemy Core)

### 7.1 Tables

| Table | Key | Columns (main) |
|---|---|---|
| `run` | id | fingerprint, created, software version, initial-state mode, notes |
| `measurement` | ts | 6 inlet values, 4 optional outlet values, payload hash, quality flags per signal, processed (bool) |
| `result` | (ts, location) | fluid T and heat transfer coefficient per side, metal T, σxx σyy σzz σxy σyz σxz (MPa), σ_eq Tresca (MPa), σ_n (MPa), utilisation, validity flags |
| `cycle` | id | location, ts_a, ts_b, range (MPa), corrected range, mean metal T, n (0.5 or 1), N allowed, damage, plasticity flag |
| `damage` | (ts, location) | D_f, D_c, D_total, time not assessed (s), residue estimate; written when a cycle closes, when creep adds damage, and every 60 s |
| `result_1m`, `result_1h` | (bucket, location) | min/max/mean of stresses, T and damage; OR of flags |
| `measurement_1m`, `measurement_1h` | bucket | min/max/mean per signal; count of flagged |
| `checkpoint` | ts | model state as msgpack of NumPy arrays (not pickle) plus a schema version |
| `meta` | key | fingerprint, schema version |

### 7.2 Units

SI is used inside the calculation code (Pa, K, kg/s, s, W/m²K). The database and the API use engineering units with the unit in the name (MPa, °C, bar g, kg/s, s). The conversion is done only at the boundary.

### 7.3 Downsampling

The worker updates the 1-minute buckets when a minute closes, and the 1-hour buckets when an hour closes. The API picks the resolution automatically, so a series has at most about 2,000 points.

### 7.4 Size

Per second: 1 measurement row and 4 result rows (about 200 bytes each with the index) ≈ 1 kB, which is about 25–30 GB per year at 1-second resolution. Damage rows are stored only when a cycle closes, when creep adds damage, and every 60 s, which adds little. SQLite handles this size, but it is noted as risk R8. Retention is an open question.

---

## 8. API

Base `/api`, JSON. Errors use RFC 9457 `application/problem+json` with a plain-English `title` and `detail`. There are no stack traces in responses.

| Method and path | Purpose | Notes |
|---|---|---|
| `POST /measurements` | ingest one or a batch | 202 `{accepted, duplicates, last_timestamp}`; 409 out of order `{last_timestamp}`; 413 batch over 3,600 or body over 2 MB |
| `GET /measurements?from&to&resolution=auto\|1s\|1m\|1h` | stored inputs and flags | |
| `GET /locations` | ids, names, positions, stress type, weld class | from `geometry.yaml` |
| `GET /results?location&from&to&resolution` | stresses, metal T, boundary conditions, flags | |
| `GET /cycles?location&from&to` | closed cycles with damage | |
| `GET /damage?location&from&to&resolution` | D_f, D_c, D_total, time not assessed | includes `method` (FR-28) |
| `GET /state` | latest result per location, lag, worker status, run info | used when the dashboard opens |
| `GET /stream` | SSE `update` and `status` events | on reconnect the client refetches from its last timestamp |
| `POST /initial-state` | set the FR-20 mode before the first measurement | 409 once processing has started |
| `GET /config` | the YAML contents, fingerprint, calibration version, ROM manifest summary | |
| `GET /health` | liveness | |
| `GET /exports/measurements.csv?from&to` | | |
| `GET /exports/boundary-conditions.csv?location&from&to` | ANSYS tabular loads | columns: time_s, T_tube_c, h_tube_w_m2k, T_shell_c, h_shell_w_m2k, p_tube_bar_g, p_shell_bar_g |
| `GET /exports/stresses.csv?location&from&to` | for comparison with ANSYS | |
| `GET /exports/geometry.step?variant=full\|simplified` | | prebuilt file from the ROM folder |
| `GET /exports/geometry.glb` | | |
| `GET /exports/geometry.json` | the geometry parameters | |

Measurement payload:

```json
{
  "timestamp": "2026-12-08T10:15:00+01:00",
  "tube":  { "flow_kg_s": 12.5, "pressure_bar_g": 18.0, "temperature_c": 210.0,
             "outlet_temperature_c": null, "outlet_pressure_bar_g": null },
  "shell": { "flow_kg_s": 30.1, "pressure_bar_g": 6.0, "temperature_c": 95.0,
             "outlet_temperature_c": null, "outlet_pressure_bar_g": null }
}
```

A batch is `{"measurements": [ ... ]}` in ascending time order.

Time ranges in queries are ISO 8601. `from` is inclusive and `to` exclusive. A range over 31 days at 1 s resolution gets 400 with advice to use a coarser resolution.

---

## 9. Dashboard design (brand skill applied)

### 9.1 Layout (one page, desktop first, minimum width 1280 px)

```
+----------------------------------------------------------------------------+
| Exchanger twin   Live · last data 10:15:03 · lag 0 s   Config v3 · Calib 0 |  status strip
+--------------------------------------+-------------------------------------+
|                                      |  Tubesheet to shell        Flagged  |
|           3D view                    |  Stress        142 MPa   (0.61 Rp)  |
|   markers coloured by                |  Metal temp    213 °C               |
|   [Stress | Damage]                  |  Fatigue dmg   0.0123               |
|                                      |  Creep dmg     0.0000               |
|   legend with 4 labelled bands       |  Total dmg     0.0123  MVP approx.  |
|                                      |  Not assessed  1.5 h                |
|                                      |  Why flagged: not calibrated        |
|                                      |  [list of the 4 locations]          |
+--------------------------------------+-------------------------------------+
| Range: 1 h  24 h  7 d  30 d  All  Custom    [Live]  [replay slider ▶ 60×]  |
+----------------------------------------------------------------------------+
| Inputs: temperature (°C), flow (kg/s), pressure (bar g)   tube / shell     |
| Stress at selected location (MPa): σ_eq, metal temp on second axis          |
| Damage at selected location: fatigue, creep, total                         |
+----------------------------------------------------------------------------+
```

### 9.2 Brand rules applied

- **Fonts:** Instrument Sans for headings and body; JetBrains Mono for all numbers, timestamps and ids; Instrument Serif not used (no tagline in a tool UI).
- **Surfaces:** page `#F0F4F5`, white panels, rounded corners (8 px), no outlines, no single-edge borders, no gradients.
- **Ink:** Midnight `#073B4C`.
- **Series colours:**
  - **tube side = Sea Green, shell side = Marigold**, a third series (total damage) = Coral
  - Cerulean for information (the live indicator, info flags)
  - Raspberry for alerts (blocking flags, damage ≥ 1, utilisation ≥ 1)
- **Text in Sea Green or Marigold** is darkened (for example `#048A67` and `#B57F00`) to reach a contrast of 4.5:1 on white. Full brightness is used only for lines, fills and markers.
- **Marker bands (C1):**

  | Band | Damage | Stress utilisation σ_eq / Rp0.2/T | Colour |
  |---|---|---|---|
  | 1 | < 0.1 | < 0.5 | Sea Green |
  | 2 | 0.1–0.5 | 0.5–0.8 | Marigold |
  | 3 | 0.5–1.0 | 0.8–1.0 | Coral |
  | 4 | ≥ 1.0 | ≥ 1.0 | Raspberry |

  The thresholds are configurable (open question 6). The legend always shows the bands with their numbers.
- **Tone:** short labels, plain words, no exclamation marks.
  - Flag reasons in words: "Not calibrated", "Sensor value out of range", "Outside precomputed flows", "Start-up: history still filling".
  - The exact method names appear in tooltips (C2).
- **Units** on every value and axis (C3).

### 9.3 3D view

- The `.glb` file holds shell, channel, tubesheets and nozzles as named meshes. The tube bundle is a single translucent cylinder (thousands of tubes are not needed for orientation). Shell and channel are drawn semi-transparent, so the tubesheet markers are visible.
- Markers are spheres drawn on top of the geometry, with a short label (location name and value) that is always readable.
- The selected marker has a ring around it. Hovering shows a tooltip with the value, unit and flags.
- Controls:
  - OrbitControls (rotate, zoom, pan) and a "Reset view" button
  - the Stress | Damage switch
- The location list in the side panel mirrors the markers. It works by keyboard and is the fallback if WebGL is not available.

### 9.4 Charts (uPlot)

- **Inputs:** three stacked charts (temperature, flow, pressure) with tube and shell series. Flagged periods are drawn as light Raspberry bands. Outlet temperatures, when present, are drawn dashed.
- **Stress:** σ_eq (or a chosen component) plus metal temperature on a second axis. The six components can be toggled.
- **Damage:** fatigue, creep and total. Total is labelled "MVP approximation".
- **Shared behaviour:**
  - all charts share the time cursor and zoom
  - the replay slider moves the cursor
  - at 1-minute or 1-hour resolution, min/max is drawn as a band and the mean as the line

### 9.5 States

- **No data yet:** "No measurements received. Send data to POST /api/measurements." plus the example payload.
- **Service unreachable:** "Cannot reach the service. Retrying…" The last data stays visible.
- **Lagging (> 5 s):** the status strip shows "Catching up: 12 min behind" in Cerulean.
- **Configuration mismatch** (FR-33): a full-page message with the two fingerprints and the command to run.

### 9.6 Replay

- Replay plays a loaded range at 1×, 10×, 60× or 600×.
- The markers and side panel show the values at the cursor. A "Replay" badge makes clear that these are not live values.
- New SSE updates are buffered and applied when the user presses Live.

---

## 10. Security design (no security skill exists; conventions chosen here)

- **Network:** bind `127.0.0.1` by default. On another address, the service refuses to start without `TWIN_INGEST_TOKEN` in `.env`; with it, `POST` endpoints need `Authorization: Bearer <token>`, compared in constant time (C6).
- **CORS:** only the Vite dev origin in development. In production FastAPI serves the built frontend from the same origin, so CORS is off.
- **Input limits:**
  - pydantic models with `extra="forbid"`
  - finite floats only
  - batch ≤ 3,600, body ≤ 2 MB
  - query ranges limited (section 8)
- **SQL:** SQLAlchemy Core with bound parameters only, no string-built SQL.
- **Files:**
  - YAML with `safe_load`
  - export filenames are fixed server-side (no user-supplied paths)
  - the ROM folder is chosen by fingerprint, not by request
- **Subprocesses:** only `precompute` runs CalculiX and Gmsh, with argument lists (no `shell=True`). No API endpoint starts a solver.
- **CSV exports:** text cells starting with `= + - @` are prefixed with `'` (spreadsheet formula injection). Numeric cells are written as numbers.
- **Checkpoint format:** msgpack plus numpy arrays, not pickle, so a tampered database file cannot run code.
- **Secrets:** only in `.env`, which is gitignored; `.env.example` is committed. The agent never reads `.env` (repo settings). Logs never include the token or payload bodies.
- **Dependencies:** locked with `uv.lock` and `package-lock.json`. No telemetry and no external calls at runtime. Fonts are self-hosted (`@fontsource`) instead of the Google Fonts CDN, so the dashboard works offline on a plant network and makes no third-party requests.
- **Safety-use limit** (intent constraint): the dashboard footer and every CSV header say "Not validated. Not for safety decisions or EN 13445 compliance."

---

## 11. Coding conventions and testing (no coding skill exists; conventions chosen here)

### 11.1 Conventions

- **Python:**
  - ruff (lint and format)
  - mypy in strict mode for `thermal/`, `rom/`, `damage/`, `quality.py` and `validity.py`
  - dataclasses (frozen) for state, NumPy arrays with documented shapes
  - SI units inside; unit suffixes on every quantity name that crosses a module boundary (`temperature_k`, `stress_mpa`)
- **TypeScript:** strict mode, ESLint and Prettier; API types generated from FastAPI's OpenAPI schema (`openapi-typescript`), so the frontend and backend cannot drift.
- **Calculation code:** no hidden globals; every constant traceable to a config file or a cited formula (a comment with the clause or reference).
- **Test commands:**
  - `npm test` at the root runs everything (C4)
  - `uv run pytest -m "not slow"` is the quick backend loop
  - tests that need CalculiX are marked `slow` and skipped if the binary is missing

### 11.2 Proof (tests per stage)

| Area | Test | Pass criterion |
|---|---|---|
| Ingestion | ordering, duplicates, 409, 422, batch limits | exact responses |
| Durability | kill the worker mid-batch, restart | results identical to an uninterrupted run (NFR-3) |
| Quality | each flag type on synthetic signals; flagged input adds zero damage; time not assessed adds up | exact |
| 1D | steady state vs effectiveness–NTU; energy balance on transients; Gnielinski and Bell–Delaware vs textbook examples | < 1 % |
| ROM | vs direct CalculiX: constant flow, fast flow change, flow change in the middle of a transient, combined T/flow/p, temperature-dependent properties | ≤ 2 % of the peak range per location (NFR-2) |
| Window | W vs 2W | < 0.5 % |
| Initial state | the three modes; flag clears after one window | exact |
| Rainflow | ASTM E1049 example; incremental = batch on the same history | exact |
| Multiaxial | rotating principal stresses (non-proportional) vs hand calculation | exact to 0.1 % |
| EN 13445 | each correction and curve vs hand-calculated examples; plasticity correction above 2 Rp0.2/T | exact to 0.1 % |
| Creep | constant σ and T vs t_r; interpolation; clamping flag | exact |
| Fingerprint | changed YAML blocks adding damage | refuses with a message |
| Performance | 1-hour synthetic transient | p95 ≤ 50 ms; replay ≥ 20× (NFR-1) |
| Frontend (Vitest) | band mapping, unit formatting, flag text, resolution choice, replay buffering | exact |
| End to end | start the service with the example ROM, post a transient, dashboard shows values (Playwright, when the MCP connects) | values and screenshots match |

---

## 12. Build stages (from TECH_STACK, with exit criteria)

1. **Walking skeleton:**
   - ingestion → quality → steady 1D → a fake ROM (analytic step response) → rainflow and Miner's rule with one curve → SQLite → API → a bare dashboard with one chart and one marker
   - *Exit:* a posted measurement shows up in the dashboard; ingestion and durability tests pass.
2. **Transient 1D:**
   - segments with a wall, all correlations, CoolProp, `sensors.yaml`, all quality flags, phase-change flag
   - *Exit:* 1D tests pass; NFR-1 met with the fake ROM.
3. **CalculiX and stress ROM:**
   - CadQuery, Gmsh, CalculiX runs, linearization, library and manifest, sliding window, interpolation, initial states, fingerprint, sensitivity study
   - *Exit:* ROM accuracy and window tests pass (decision point for C9 and R1).
4. **Full EN 13445 damage:**
   - multiaxial ranges, all corrections, plasticity, creep, validity flags complete
   - *Exit:* all damage tests pass against hand calculations.
5. **Complete dashboard and exports:**
   - the full layout from section 9, 3D bands, replay, all exports, states
   - *Exit:* Vitest and end-to-end tests pass; an exported transient rerun in ANSYS is within 5 % (success criterion 2).

Before stage 1, the course's design step makes three dashboard mockups following this section and the brand skill.

---

## 13. Risks and trade-offs (full list)

| # | Risk or trade-off | Impact | Mitigation or decision |
|---|---|---|---|
| R1 | Step responses interpolated between flow levels while the flow changes (LTV approximation) | could miss 5 % on fast flow changes | dedicated test; if it fails: denser flow levels, or a state-space ROM (later) |
| R2 | 1D heat transfer uncertain ±20–30 % (nozzles, tubesheet) | stresses vs the real plant are not proven by the 5 % ANSYS check | BC CSV export keeps the comparison fair; sensitivity study; calibration once outlet data exist; OpenFOAM later |
| R3 | Tube-to-tubesheet joint needs local detail | an equivalent solid plate underestimates the peak | precompute a submodel (one tube cell with the joint) driven by the plate model; the "simplified" STEP is for global checks only |
| R4 | Creep-fatigue linear sum, no relaxation | not a validated assessment | labelled everywhere (FR-28); a dedicated method later |
| R5 | Windows tooling (CalculiX binary, Gmsh, CadQuery on Python 3.12) | stage 3 delays | check the installs at stage 1; WSL2 as a fallback for precompute only |
| R6 | Constant material properties | error at high temperatures (E and α change 10–20 % over 20–400 °C) | test decides; temperature levels if > 2 % (C9) |
| R7 | Skipping damage for flagged time is non-conservative | damage too low if sensors are often flagged | time not assessed is shown (C7); a conservative fill option later |
| R8 | SQLite growth (~25–30 GB/year at 1 s) | slower queries, disk | downsampled tables, indexes on (location, ts), retention decided later |
| R9 | Signed scalar for rainflow from a fixed direction n | may miss cycles if the loading changes its dominant direction | ranges from tensor differences still correct; non-proportional test; review after the first real data |
| R10 | Python worker thread and API share the GIL | lag spikes during large exports | exports stream in chunks; NumPy releases the GIL; lag is monitored |
| R11 | Missing user data (geometry, materials, creep factors) | the chain runs on an example only | example marked `example: true` and shown in the status strip until real data arrives |

Trade-offs chosen (with the alternative rejected):

- **Sliding window** over Prony recursion: exact responses, simpler to test; Prony later only if speed needs it.
- **202 and an async worker** over synchronous processing: outage replays of hours must not block the HTTP request.
- **Bands** over a continuous colour scale (C1).
- **Fixed rainflow direction** over a critical-plane search: much cheaper and enough for the MVP, with correct ranges from tensors (R9).
- **One SQLite file** over a time-series database: no extra server for a single user; growth watched (R8).
- **Self-hosted fonts** over the Google Fonts CDN: works offline and makes no external calls; the font families still follow the brand skill.

---

## 14. Traceability to the intent's success criteria

| Success criterion | Proven by |
|---|---|
| Keeps up with the input rate | NFR-1 performance test; lag in the status strip |
| Stresses within 5 % of ANSYS | ROM ≤ 2 % vs CalculiX (NFR-2), then the stage 5 comparison with ANSYS using the exported BC CSV and STEP |
| Damage follows EN 13445 and can be checked by hand | per-cycle table (`/api/cycles`), hand-calculation tests, every correction stored per cycle |
