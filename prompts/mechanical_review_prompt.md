# Mechanical review prompt

Given the approved geometry/topology and project requirements, develop a finite-element idealization.

For every element family state:
- intended physical behavior;
- active DOFs;
- formulation assumptions and limitations;
- section/material requirements;
- orientation requirements;
- nonlinear and dynamic capabilities to verify for the target release.

For every connection state transferred DOFs/actions and whether it is merged, released, coupled, sprung, or contact-based.

Identify missing information that blocks a defensible model. Separate facts from assumptions. Do not write APDL until the review gate is passed.
