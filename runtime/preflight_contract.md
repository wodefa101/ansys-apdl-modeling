# Preflight validator contract

Input: canonical model specification plus target release capability registry.

Checks:
- schema validity and required fields;
- all member endpoint IDs exist;
- no zero-length or below-tolerance members;
- duplicate/coincident nodes and intended merge policy;
- connectivity components;
- element assignment coverage;
- material/section references;
- connection DOF compatibility;
- support sufficiency and potential rigid-body modes;
- unit consistency and dimensional plausibility;
- expected mass/load totals;
- analysis controls completeness.

Return:
`PASS`, `WARN`, or `BLOCK`, with check ID, entities, evidence, explanation, and suggested next action.

Do not claim a full structural stability proof from simple graph connectivity alone. Rigid-body mode assessment may require a DOF constraint matrix or a minimal solver diagnostic.
