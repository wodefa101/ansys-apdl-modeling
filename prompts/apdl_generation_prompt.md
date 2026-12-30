# APDL generation prompt

Generate a complete, modular APDL deck only from the approved canonical model specification and verified release capability registry.

Requirements:
- deterministic numbering;
- explicit units and parameter block;
- comments for physical assumptions;
- named components for supports and important regions;
- expected node/element counts;
- preflight checks;
- solution controls separated from geometry;
- post-processing exports for requested outputs;
- no undefined parameters or invented material/section values.

Flag every unverified command, element option, or release-specific feature. Do not claim the deck has run.
