# Verification

## Reproducible commands

Use Python 3.10+ for the host tools and a Blender executable with the existing Pillow dependency available. No pip scripts run automatically.

```bash
python tools/run_tests.py --blender "/path/to/blender" --suite synthetic
python tools/run_tests.py --blender "/path/to/blender" --suite full --work-dir "/path/to/Work" --resource-dir "/path/to/resources"
python tools/build_release.py
```

- Source root is always derived from the runner's location, not an installed addon or lab.
- Each script runs in a fresh `--background --factory-startup --disable-autoexec --python-exit-code 1` process.
- Logs, commands, script/source hashes and results are written under ignored `.test-artifacts/` (or `--output`). Extended-length Windows temporary paths are normalized for Blender's glTF exporter.
- `synthetic` excludes named external-corpus checks. `full` schedules 31 scripts, including 5-model GLB roundtrip, SalvationSpire motion, BoneGuard effects/textures, Chibang/Chibang2 renders and actual GLB color-preview regressions. A missing external fixture is reported as SKIP, never PASS; `--require-fixtures` makes it fail.
- Additional interactive/debug scripts `headless_import.py`, `verify_render_fixture.py`, `verify_particle_animation.py` remain available separately. Generated images/GLBs are not source.

## External fixtures

Set `--work-dir` / `WC3_WORK_DIR` to your own folder containing `2 (95).mdx`, `83.mdx`, `rifleman.mdx`, `chibang1.mdx`, `SalvationSpire.mdx`, `2.mdx`, `boneguard.mdx`, `chibang2.mdx` 123.mdl (truncated MDL regression), and associated BLP files. Some historical tests retain their original default Windows paths when not overridden. Set `--resource-dir` / `WC3_RESOURCE_DIR` to extracted resources containing `Textures/Star8.blp` for complete Chibang2 texture coverage.

Game fixtures are not included or licensed by this repository. A suite with skipped private fixtures does not establish complete fixture/render coverage. Check `results.json`, not just exit status. Parser/layout fixtures and many materials/particle tests construct synthetic data.

## Release gates

1. All addon Python files compile; addon registers/unregisters in background Blender.
2. Full fixture suite has 31 script passes, no missing-fixture skips on the release workstation.
3. Both metadata versions agree.
4. ZIP contains only `io_scene_warcraft_3/*.py`, manifest and copied repository LICENSE; no bytecode, credentials, models, screenshots, logs or tests.
5. Fresh extracted-ZIP registration and source-byte comparisons pass.
6. Independent source/artifact review; downloaded GitHub asset hash matches local build after publication.

A pass proves only the assertions exercised. It does not establish pixel-perfect WC3, Blender-version coverage beyond the tested runtime, total action preservation, or transactional export in all exception paths.

## Historical investigation records

These reports preserve the original debugging rationale and intermediate observations. Their old machine-specific commands/evidence links are historical, not required build inputs or current release claims:

- [Material/render investigation](material-render-investigation.md)
- [Particle preview investigation](particle-preview-investigation.md)
- [Particle animation investigation](particle-animation-investigation.md)

The release notes supersede older broad parity claims. Source helper `verify_render_fixture.py` contains additional historical assertions that may target earlier graph naming/preview snapshots; it is not automatically counted among the 31 release scripts.
