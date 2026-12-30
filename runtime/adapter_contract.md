# MAPDL runtime adapter contract

The runtime adapter is a separately implemented Python component, not a prose promise of the Skill.

Required operations:
- `detect_environment()`: executable, release/build, platform, Python/package versions.
- `validate_capabilities(spec, release)`: return verified, unverified, unsupported features.
- `prepare_run(spec, deck, run_id)`: create isolated run directory and immutable inputs.
- `execute(run_dir, timeout, resources)`: invoke configured MAPDL and capture outputs.
- `inspect_run(run_dir)`: parse status, fatal errors, warnings, convergence and output files.
- `extract_results(run_dir, request)`: export requested quantities with units and metadata.

Normalized statuses:
`NOT_CONFIGURED`, `READY`, `RUNNING`, `COMPLETED`, `FAILED`, `TIMEOUT`, `CANCELLED`, `NOT_EXECUTED`.

Never return `COMPLETED` merely because the process returned zero. Inspect solver output and required result files. Never return `VERIFIED` without engineering checks.
