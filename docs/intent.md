# Intent: Digital Twin MVP

## Problem

I would like to create a digital twin of a shell-and-tube heat exchanger. It should account for the loading from the transient temperature field that results from changes in operating mode, and therefore changes in flow. It should also account for pressure changes.

## Proposed outcome

The result will be a service with endpoints that accept measurements of flow rate, pressure and medium temperature at the inlets of both the tube side and the shell side. The service then recalculates the flow inside the heat exchanger and the stresses at the critical locations:

- the tubesheet-to-shell junction
- the tube-to-tubesheet joints
- the inlet and outlet nozzles
- the shell and channel body

The flow is recalculated with a 1D thermal-hydraulic model (segments along the exchanger, standard heat transfer formulas), which is fast enough for one measurement per second.

It stores these stresses and uses them to continuously calculate fatigue and creep damage following EN 13445, which it also stores. The service also stores all the input data it receives. It also has endpoints that return the stored values and results.

A web dashboard shows charts over time of the inputs, the stresses at each critical location and the accumulated damage.

The dashboard also shows a 3D view of the exchanger that you can rotate, zoom and pan. The service exports the geometry in a web format (glTF or STL) for it. Each critical location has a marker coloured by its current stress or its accumulated damage, with a switch between the two, and clicking a marker opens its charts. A time slider replays the history so you can see how the colours changed during a transient.

Later, beyond the MVP: a full stress contour over the whole model, which needs a reduced-order model of the whole stress field rather than of the critical locations only. Also later: OpenFOAM CFD runs (offline) to improve the heat transfer at the nozzles and the tubesheet, where the 1D flow model is weakest.

### Scope details

- **Exchanger:** one fixed reference exchanger, defined in a single parametric geometry file (for example `geometry.yaml`). The file gives every dimension: shell diameter and thickness, tubesheet thickness, tube count, pitch and layout, tube diameter and wall, baffle spacing, nozzle sizes and positions, weld details at the critical locations, and the material. This file is the single source of truth, and the precomputed and reduced-order models are built from it.
- **CAD export:** the service turns the geometry file into a STEP file using an open-source CAD library (such as CadQuery), so it can be imported into ANSYS for validation. It can export the full geometry, or a simplified one with the perforated tubesheet modelled as an equivalent solid plate.
- **Validation exports:** endpoints return the geometry parameters, the STEP file, the stored measurements, and the fluid temperatures and heat transfer coefficients at each location, as CSV (for tabular boundary conditions in ANSYS, so that ANSYS uses the same heat transfer as the service) and the calculated stresses as CSV (for comparison), all for a chosen time range.
- **Input data rate:** about one measurement per second for each inlet.
- **Damage:** fatigue (stress cycle counting with EN 13445 fatigue curves) plus creep (time at temperature and stress), combined into an accumulated damage value for each critical location.
- **Outages:** the client buffers its measurements and resends them with their original timestamps. When the service is back, it processes them in timestamp order, so the damage history stays complete.
- **Measurement quality:** the service checks every measurement (physical ranges, unrealistic jumps, frozen sensors, gaps). Suspicious measurements are stored and flagged but do not add damage, so a faulty sensor cannot create damage.
- **Initial state:** when the service starts, the user can supply a known initial state or a previous operating record. Otherwise the service assumes steady state at the first measurement and flags the results until enough measured history exists.
- **Validity of results:** every result shows whether it lies inside the precomputed and calibrated operating range. Calibration factors are kept in a separate `calibration.yaml` file with their version and valid range.
- **Purpose:** the MVP is an operational monitoring twin (current temperatures, stresses and accumulated damage). Remaining-life prediction comes later, after validation.

## Affected users and systems

The MVP will be minimal: a single user runs a single service instance.

## Constraints

- Use only open-source solvers.
- The service must be fast and must not need a lot of computing power. Keeping up with one measurement per second is the minimum.
- Precomputed results and reduced-order models are fine.
- Until the whole calculation chain is validated against reference calculations and plant data, its results must not be used for safety decisions or to demonstrate compliance with EN 13445.
- The combined creep-fatigue damage (a linear sum) is an MVP approximation and is labelled as such, not as a validated EN 13445 assessment.

## Success criteria

- The service responds and keeps up with the input data rate.
- The stresses at the critical locations are within 5% of ANSYS results for the same transients.
- The fatigue and creep damage follow the EN 13445 procedure, so they can be checked by hand or against ANSYS-based assessments.

## Open questions

- **Fluids:** which media flow on the tube side and the shell side (water, steam, oil, gas), and can either boil or condense? This decides the fluid properties and the heat transfer formulas.
- **Outlet measurements:** are outlet temperatures (and pressures) measured as well? Without them the 1D model cannot be calibrated against plant data.
