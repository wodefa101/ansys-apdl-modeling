# Mechanical idealization and DOF compatibility

For each connection, list active DOFs on both sides and intended transfer:
- translation;
- rotation;
- axial force;
- shear;
- bending moment;
- torsion;
- slip/separation/contact;
- spring/damper force.

Check whether the chosen elements possess the DOFs needed to transfer the intended action. A node merge can unintentionally transmit moments or suppress slip. A constraint equation or coupling can overconstrain a model if applied without a physical interpretation.

Document section orientation for beams/shells and local axes for directional elements. For cable/truss systems, do not add bending stiffness unless physically intended.

Initial state:
- stress-free geometry;
- prescribed initial strain/stress;
- form-found/equilibrated geometry;
- gravity-loaded equilibrium;
must be distinguished. The chosen state affects static and modal results.
