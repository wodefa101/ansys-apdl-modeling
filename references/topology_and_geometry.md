# Geometry and topology reconstruction

## Canonical distinction
- Geometric entities: points, curves, surfaces, volumes.
- Structural entities: joints, members, supports, releases, springs, contacts.
- FE entities: nodes, elements, sections, materials, components.

A geometric curve may map to multiple FE elements. A physical member may be split into multiple elements. Do not conflate these levels.

## Node creation
Assign stable semantic IDs first (e.g., SUPPORT_A, MIDSPAN_01), then map to numeric MAPDL node numbers. Merge nodes only when physical continuity is established.

## Connectivity
Represent each member as an explicit incidence relation: member ID, start node, end node, role, orientation, and connection semantics at each end.

## Geometric validation
- distance and angle checks;
- collinearity and alignment;
- symmetry checks only where declared;
- dimension-chain closure;
- duplicate/near-duplicate coordinate detection with tolerance tied to model scale;
- intersections and projected intersections;
- support elevation and span length checks.

## Image measurement
Pixel measurements are provisional. Convert pixels to engineering dimensions only with a known calibration dimension in the same view and a documented perspective assumption. Perspective/isometric images generally require multi-view reconstruction or explicit dimensions.
