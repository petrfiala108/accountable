This project will use the following technical stack.

## Calculation chain (live, every measurement)

```
inlet measurements (flow, pressure, temperature, both sides)
  -> data quality checks         -> accepted / flagged measurements
  -> 1D thermal-hydraulic model  -> fluid temperatures + heat transfer coefficients at each critical location
  -> stress ROM                  -> six stress tensor components + metal temperature at each critical location
  -> damage                      -> fatigue + creep damage per location (EN 13445)
  -> validity check              -> flag: inside / outside the precomputed and calibrated range
  -> SQLite                      -> API -> dashboard
```

All steps run in Python, in timestamp order, and take milliseconds per measurement.

## Backend (`backend/`)

- Python 3.12, managed with `uv`
- FastAPI for the service endpoints (measurements, results, stored data, exports)
- Server-Sent Events to push new results to the dashboard
- NumPy / SciPy for all numerics
- CoolProp for fluid properties (density, viscosity, conductivity, heat capacity versus temperature and pressure)

### Data quality checks

- Range checks per sensor (physically possible flow, pressure and temperature)
- Unrealistic jumps between consecutive measurements, frozen (constant) sensors, gaps in the data
- Energy balance check, once outlet temperatures are available
- A flagged measurement is stored but does not enter the damage calculation, so bad sensor data cannot create damage; every flag is visible in the API and the dashboard

### 1D thermal-hydraulic model

- A transient 1D model: tube side and shell side split into segments along the length, with a metal wall between them (energy balance per segment, SciPy ODE integration)
- Heat transfer formulas: Gnielinski (tube side, turbulent flow), with laminar and transitional ranges handled; Bell–Delaware (shell side)
- Pressure drop from the same formulas (for checking against design data)
- Correction factors on the heat transfer coefficients in `calibration.yaml` (kept apart from the physical data in `geometry.yaml` and `materials.yaml`), calibrated against plant data when available. Each calibration records its version, date, the data it was fitted on and the operating range it is valid for.

### Stress ROM

- Green's functions / Duhamel superposition. Unit-step responses are precomputed in CalculiX at each critical location, one per input: tube-side fluid temperature, shell-side fluid temperature, tube-side pressure, shell-side pressure. The live result is the sum of all of them.
- Responses are stored for all six stress tensor components (superposition is valid for components, not for von Mises or Tresca), plus the metal temperature at each location (needed for the EN 13445 temperature correction and for creep)
- Stress type per location as EN 13445 Clause 18 requires: structural stress (membrane + bending, by linearization through the wall) at welds; total stress at unwelded locations
- Step responses at several flow levels (heat transfer coefficients); the live model interpolates between them because the heat transfer changes with flow
- Sliding-window convolution: steps within the settling time (the window) are summed in full with the step response exactly as CalculiX gives it; older, settled steps are collapsed into one running sum (G∞ · ΣΔT). The cost per measurement is bounded by the window length and does not grow with the history.
- Window chosen per location and input from the step responses at the lowest flow level (where the response settles to within 1 % of its peak), with a 1.5× margin
- Pressure stresses scale linearly from a unit-pressure case (no window needed)
- Initial state, chosen when the service starts: a known initial state supplied by the user, the state from a previous operating record, or steady state at the first measurement (the default). If the real initial state is unknown, the results are flagged until the window has filled with measured history.
- Linear-elastic with constant material properties (evaluated at a reference temperature); the error from temperature-dependent properties is checked in the tests

### Damage

- Fatigue is assessed in four separate steps, each tested on its own:
  1. Stress tensor history: the full six-component tensor is kept for every time step
  2. Cycle identification: incremental rainflow (keeping the open residue between measurements) finds the time instants of the peaks and valleys, using a signed scalar stress
  3. Stress range per cycle: computed from the difference of the stress tensors at those two instants (Tresca equivalent of the tensor difference, as EN 13445 Clause 18 requires), so a change in the principal stress directions (non-proportional loading) is handled correctly
  4. EN 13445 Clause 18 rules: fatigue curves and their corrections (temperature, thickness, weld class, mean stress for unwelded parts), and the plasticity correction when the elastic stress range exceeds 2 × Rp0.2/T
- Creep: time fraction rule D_c = Σ Δt_i / t_r(σ_i, T_i) using creep rupture strength data for the material, on the primary (membrane) stress and the metal temperature, only above the creep temperature range of the material. Stress redistribution and relaxation are not modelled in the MVP (conservative for the primary stress).
- Fatigue and creep damage combined per critical location by the linear sum D_f + D_c. This is an MVP approximation, labelled as such in the API and the dashboard, and is not presented as a validated EN 13445 assessment; EN 13445 gives no detailed creep-fatigue interaction rule, so a dedicated method (for example from RCC-MRx or ASME III Division 5) is needed later.
- Material data (Rp0.2/T, Rm/T, creep rupture strength, E(T), α(T)) in a `materials.yaml` file next to `geometry.yaml`, with the standard it comes from (for example EN 10028)

### Validity of results

- Every result carries a validity flag: inside or outside the precomputed range (flow levels, temperatures and pressures covered by the step responses) and the calibrated range (from `calibration.yaml`)
- Results are also flagged when they come from flagged measurements or an unknown initial state
- The dashboard shows the flags next to the values

### Storage

- SQLite (via SQLAlchemy Core) in WAL mode for measurements, 1D results, stresses and damage history
- Downsampled tables (for example 1 min and 1 h min/max/mean) so the charts stay fast over long time ranges
- Measurements are processed strictly in timestamp order: a measurement older than the last processed one is rejected (with an error) rather than corrupting the history
- The model state (convolution window, rainflow residue, accumulated damage) is saved so the service can restart where it stopped

### Geometry and exports

- `geometry.yaml` is the single source of truth for the 1D model, the FE models and the CAD, including the coordinates of the critical locations (used for the FE result points and the dashboard markers)
- CadQuery builds the geometry and exports STEP (full or simplified tubesheet, for ANSYS) and glTF (for the dashboard)
- CSV exports for a chosen time range: measurements, fluid temperatures and heat transfer coefficients at each location (thermal boundary conditions for ANSYS), and stresses (for comparison)

## Offline precomputation (`precompute/`)

- Gmsh (Python API) for meshing the CadQuery geometry, exporting CalculiX `.inp` meshes
- CalculiX for the thermal and structural FE runs that produce the unit-step responses (on Windows: a prebuilt binary, installed separately from `uv`)
- Python scripts that run the whole chain from `geometry.yaml`, so a new geometry is just a rerun
- A sensitivity study: heat transfer ±30 %, to show where stress and damage depend on the 1D model's accuracy

## Frontend (`frontend/`)

- React + Vite + TypeScript, as a single-page dashboard
- `@react-three/fiber` with `@react-three/drei` (camera controls, `useGLTF`) for the 3D view with stress and damage markers and the time slider
- uPlot for the time-series charts (inputs, stresses, damage)

## Testing and running

- pytest for the backend, including:
  - the 1D model against an analytical steady-state solution (effectiveness–NTU) and the energy balance
  - the stress ROM against direct CalculiX transient runs, including: constant flows, fast flow changes, a flow change in the middle of a temperature transient, combined changes of flow, temperature and pressure, and a run with temperature-dependent properties. A maximum allowed error is set for each critical location.
  - the sliding window against the window doubled (difference below 0.5 %)
  - rainflow counting and damage against hand calculations and analytical examples, including a non-proportional case (rotating principal stresses)
  - data quality checks: flagged measurements never add damage
  - restart: stopping and restarting the service gives the same results as an uninterrupted run
- Vitest for the frontend
- Run locally: a single user on a single instance, with no deployment target for the MVP
- Every stage below must have automated validation tests before the next one starts

## Build order

1. **Walking skeleton:** the whole chain end to end in its simplest form: geometry and material files, a steady-state 1D model, one critical location with a simple stress model, fatigue damage, SQLite, API, one chart and one 3D marker. Problems with connecting the parts show up early.
2. **Transient 1D model:** fluid and wall temperature histories, checked against the energy balance and an analytical solution
3. **CalculiX and the stress ROM:** step responses for all critical locations and inputs, sliding window, flow-level interpolation, validated against direct transient runs
4. **Damage:** the full EN 13445 fatigue procedure (multiaxial ranges, corrections, plasticity), creep, combined damage
5. **Complete dashboard and exports:** all charts, markers, time slider, validity flags, STEP and CSV exports

## Later (beyond the MVP)

- OpenFOAM (in WSL2 or Docker), offline, to improve the heat transfer at the nozzles and the tubesheet inlet zone where the sensitivity study shows it matters; the 1D model stays as the baseline
- Exponential (Prony series) fit of the step responses, so the convolution is updated recursively with a few operations per measurement; tested against the sliding window. Only needed if speed becomes a problem.
- Quantified uncertainty of stress and damage (for example ± MPa), from the sensitivity study and the validation errors
- A dedicated creep-fatigue interaction method, and creep stress relaxation
