# Multi-release compatibility

Maintain a capability registry with:
feature, element/command, MAPDL release/build, syntax source, test deck, test date, result, limitations.

At runtime:
1. detect actual MAPDL release;
2. detect Python and PyMAPDL versions if used;
3. choose only verified features;
4. isolate release-specific code in adapters;
5. run a minimal smoke deck before production analysis.

A command being available in one release does not establish compatibility in another. Check local help and official release documentation. Record whether result extraction uses MAPDL POST1 exports, PyMAPDL APIs, DPF, or a direct result reader.
