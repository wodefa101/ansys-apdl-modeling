# Verification and validation hierarchy

1. Input verification: values, units, source traceability.
2. Geometry verification: coordinates, dimensions, topology.
3. Formulation verification: element DOFs, options, constitutive model.
4. Numerical verification: solver convergence, mesh/time-step sensitivity.
5. Equilibrium verification: force/moment balance, reaction balance.
6. Solution verification: compare with analytical or independent calculation.
7. Physical validation: compare with trusted experiment/literature/field data.
8. Reproducibility: same inputs and release reproduce results within declared tolerance.

Never use the word "validated" when only APDL syntax or solver convergence has been checked.
