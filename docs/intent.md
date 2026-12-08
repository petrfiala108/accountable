# Intent: Digital Twin MVP

## Problem

I would like to create a digital twin of a shell-and-tube heat exchanger. It should account for the loading from the transient temperature field that results from changes in operating mode, and therefore changes in flow. It should also account for pressure changes.

## Proposed outcome

The result will be a service with endpoints that accept measurements of flow rate, pressure and medium temperature at the inlets of both the tube side and the shell side. The service then recalculates the flow inside the heat exchanger and the stresses at the critical locations:

- the tubesheet-to-shell junction
- the tube-to-tubesheet joints
- the inlet and outlet nozzles
- the shell and channel body

It stores these stresses and uses them to continuously calculate fatigue and creep damage following EN 13445, which it also stores. The service also stores all the input data it receives. It also has endpoints that return the stored values and results.

A web dashboard shows charts over time of the inputs, the stresses at each critical location and the accumulated damage.

The dashboard also shows a 3D view of the exchanger that you can rotate, zoom and pan. The service exports the geometry in a web format (glTF or STL) for it. Each critical location has a marker coloured by its current stress or its accumulated damage, with a switch between the two, and clicking a marker opens its charts. A time slider replays the history so you can see how the colours changed during a transient.

Later, beyond the MVP: a full stress contour over the whole model, which needs a reduced-order model of the whole stress field rather than of the critical locations only.

### Scope details

- **Exchanger:** one fixed reference exchanger, defined in a single parametric geometry file (for example `geometry.yaml`). The file gives every dimension: shell diameter and thickness, tubesheet thickness, tube count, pitch and layout, tube diameter and wall, baffle spacing, nozzle sizes and positions, weld details at the critical locations, and the material. This file is the single source of truth, and the precomputed and reduced-order models are built from it.
- **CAD export:** the service turns the geometry file into a STEP file using an open-source CAD library (such as CadQuery), so it can be imported into ANSYS for validation. It can export the full geometry, or a simplified one with the perforated tubesheet modelled as an equivalent solid plate.
- **Validation exports:** endpoints return the geometry parameters, the STEP file, the stored measurements as CSV (for tabular boundary conditions in ANSYS) and the calculated stresses as CSV (for comparison), all for a chosen time range.
- **Input data rate:** about one measurement per second for each inlet.
- **Damage:** fatigue (stress cycle counting with EN 13445 fatigue curves) plus creep (time at temperature and stress), combined into an accumulated damage value for each critical location.
- **Outages:** the client buffers its measurements and resends them with their original timestamps. When the service is back, it processes them in timestamp order, so the damage history stays complete.

## Affected users and systems

The MVP will be minimal: a single user runs a single service instance.

## Constraints

- Use only open-source solvers.
- The service must be fast and must not need a lot of computing power. Keeping up with one measurement per second is the minimum.
- Precomputed results and reduced-order models are fine.

## Success criteria

- The service responds and keeps up with the input data rate.
- The stresses at the critical locations are within 5% of ANSYS results for the same transients.
- The fatigue and creep damage follow the EN 13445 procedure, so they can be checked by hand or against ANSYS-based assessments.

## Open questions

None at the moment.
