Intent: Digital Twin MVP
Problem

I would like to create a digital twin of a heat exchanger. It should account for loading from the transient temperature field that results from changes in operating mode, and therefore changes in flow. It should also account for pressure changes.

Proposed outcome

The result will be a service with endpoints that accept measurements of flow rate, pressure and medium temperature at the heat exchanger inlet. The service then recalculates the flow inside the heat exchanger and the stresses at critical locations. It stores these stresses and uses them to continuously calculate damage, which it also stores. The service also stores all the input data it receives. It also has endpoints that return the stored values and results.

Affected users and systems

The MVP will be minimal: a single user can run a single service instance.

Constraints

Use only open-source solvers. The service must be fast and must not need a lot of computing power. Precomputed results and reduced-order models are fine.

Success criteria

The service responds and gives correct results that can be checked against a commercial solver.

Open questions

How should we handle a service outage while the client keeps sending flow, temperature and pressure data?