This project will use the following technical stack.

## Calculation chain (live, every measurement)

```
inlet measurements (flow, pressure, temperature, both sides)
  -> 1D thermal-hydraulic model  -> fluid temperatures + heat transfer coefficients at each critical location
  -> stress ROM                  -> stresses at each critical location
  -> damage                      -> fatigue + creep damage per location (EN 13445)
  -> SQLite                      -> API -> dashboard
```

All steps run in Python, in timestamp order, and take milliseconds per measurement.

## Backend (`backend/`)

- Python 3.12, managed with `uv`
- FastAPI for the service endpoints (measurements, results, stored data, exports)
- Server-Sent Events to push new results to the dashboard
- NumPy / SciPy for all numerics
- CoolProp for fluid properties (density, viscosity, conductivity, heat capacity versus temperature and pressure)

### 1D thermal-hydraulic model

- A transient 1D model: tube side and shell side split into segments along the length, with a metal wall between them (energy balance per segment, SciPy ODE integration)
- Heat transfer formulas: Gnielinski (tube side, turbulent flow), with laminar and transitional ranges handled; Bell–Delaware (shell side)
- Pressure drop from the same formulas (for checking against design data)
- Correction factors on the heat transfer coefficients, set in `geometry.yaml` and calibrated against plant data when available

### Stress ROM

- Green's functions / Duhamel superposition. Unit-step responses are precomputed in CalculiX at each critical location, one per input: tube-side fluid temperature, shell-side fluid temperature, tube-side pressure, shell-side pressure. The live result is the sum of all of them.
- Responses are stored for all six stress tensor components (superposition is valid for components, not for von Mises or Tresca), plus the metal temperature at each location (needed for the EN 13445 temperature correction and for creep)
- Stress type per location as EN 13445 Clause 18 requires: structural stress (membrane + bending, by linearization through the wall) at welds; total stress at unwelded locations
- Step responses at several flow levels (heat transfer coefficients); the live model interpolates between them because the heat transfer changes with flow
- Sliding-window convolution: steps within the settling time (the window) are summed in full with the step response exactly as CalculiX gives it; older, settled steps are collapsed into one running sum (G∞ · ΣΔT). The cost per measurement is bounded by the window length and does not grow with the history.
- Window chosen per location and input from the step responses at the lowest flow level (where the response settles to within 1 % of its peak), with a 1.5× margin
- Pressure stresses scale linearly from a unit-pressure case (no window needed)
- At start-up the history is initialized as steady state at the first measurement
- Linear-elastic with constant material properties (evaluated at a reference temperature); the error from temperature-dependent properties is checked in the tests

### Damage

- Fatigue: rainflow cycle counting (incremental, keeping the open residue between measurements) on the equivalent stress range from the tensor components, with the EN 13445 Clause 18 fatigue curves and their corrections (temperature, thickness, weld class, mean stress for unwelded parts) and the plasticity correction when the elastic stress range exceeds 2 × Rp0.2/T
- Creep: time fraction rule using creep rupture strength data for the material, on the primary (membrane) stress and the metal temperature, only above the creep temperature range of the material
- Fatigue and creep damage combined per critical location (linear sum D_f + D_c as the MVP default; EN 13445 gives no detailed creep-fatigue interaction rule)
- Material data (Rp0.2/T, Rm/T, creep rupture strength, E(T), α(T)) in a `materials.yaml` file next to `geometry.yaml`, with the standard it comes from (for example EN 10028)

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
  - the stress ROM against direct CalculiX transient runs, including a run with a flow change (to measure the interpolation error) and a run with temperature-dependent properties
  - the sliding window against the window doubled (difference below 0.5 %)
  - rainflow counting and damage against hand calculations
  - restart: stopping and restarting the service gives the same results as an uninterrupted run
- Vitest for the frontend
- Run locally: a single user on a single instance, with no deployment target for the MVP

## Later (beyond the MVP)

- OpenFOAM (in WSL2 or Docker), offline, to improve the heat transfer at the nozzles and the tubesheet inlet zone where the sensitivity study shows it matters; the 1D model stays as the baseline
- Exponential (Prony series) fit of the step responses, so the convolution is updated recursively with a few operations per measurement; tested against the sliding window. Only needed if speed becomes a problem.
