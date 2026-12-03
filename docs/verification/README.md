# Verification

Current export contract: [v1.11.0 release notes](../releases/v1.11.0.md). Older investigation reports and [v1.10.0 notes](../releases/v1.10.0.md) describe their original snapshots, not current export guarantees.

## Reproducible commands

Use Python 3.10+ for host tools and a Blender executable with the existing Pillow dependency available. No automatic pip installers run.

```bash
python tools/run_tests.py --blender "/path/to/blender" --suite synthetic --output "/path/to/fresh-synthetic-output"
python tools/run_tests.py --blender "/path/to/blender" --suite full --work-dir "/path/to/Work" --resource-dir "/path/to/resources" --require-fixtures --output "/path/to/fresh-full-output"
python tests/test_release_tools.py
python tools/build_release.py
```

- The source root is derived from the runner's location, not an installed addon or lab copy.
- Each regression script runs in a fresh `--background --factory-startup --disable-autoexec --python-exit-code 1` Blender process.
- Logs, commands, script/source hashes and results go under ignored `.test-artifacts/` or `--output`. Use a fresh output directory for each run. Extended-length Windows temporary paths are normalized for Blender's glTF exporter.
- `full` schedules **33 scripts**. `synthetic` schedules **21**, excluding named external-corpus checks while retaining the MDL synthetic subchecks. Missing private fixtures are **SKIP**, not PASS; `--require-fixtures` makes them fail. Check `results.json`, `summary.json` and source hashes, not just process exit status.
- `tests/test_standard_glb.py` and `tests/test_standard_animation.py` run inside Blender and are included in both suites. `tests/test_release_tools.py` is a separate host-side check.
- Additional `headless_import.py`, `verify_render_fixture.py` and `verify_particle_animation.py` remain separate debug/interactive tools. Generated GLBs/images are evidence, not source or package contents.

## External fixtures

Set `--work-dir` / `WC3_WORK_DIR` to your own `Work` folder with:

```text
2 (95).mdx
83.mdx
rifleman.mdx
chibang1.mdx
SalvationSpire.mdx
2.mdx
boneguard.mdx
chibang2.mdx
123.mdl
```

`123.mdl` is the truncated-MDL regression fixture. Supply associated BLP resources. Set `--resource-dir` / `WC3_RESOURCE_DIR` to extracted resources containing `Textures/Star8.blp` for the complete Chibang2 checks. Some historical standalone scripts retain old default machine paths when not overridden.

These game fixtures are private and are **not distributed or licensed by this repository**. Do not publish private models, generated model outputs or screenshots as release assets. Missing-fixture skips do not establish full coverage. Many parser/material/particle tests instead construct synthetic data.

## Recorded v1.11.0 source gates

Runtime **only**: Blender **5.2.2 LTS**, build **`d13f752e3b9c`**. Blender 4.2 was not retested; a declared minimum version is not a version-matrix test.

| Check | Recorded result |
|---|---|
| Stable `full-slot-final` | **33 PASS, 0 SKIP, 0 FAIL** |
| Stable `synthetic-slot-final` | **21 PASS, 0 SKIP, 0 FAIL** |
| Standard GLB/material script | **14 tests passed** |
| Standard skeletal-animation script | **11 tests passed** |
| Host release-tool checks | **6 tests passed** |
| Syntax / runtime smoke | **56 Python files compiled**; addon register/unregister passed |

The two standard scripts are part of the suite totals, not extra script passes. The final slot-guard suite supersedes earlier intermediate logs with only 10 animation tests or unresolved multi-slot findings. Pre-publication source checks are not by themselves proof of a finalized release ZIP or uploaded asset.

### Assertions exercised

- Recursive absence of GLB `extras`, excluded effect/emitter markers, embedded textures and model-owned skeletal clip filtering/naming.
- Static mode 0 `OPAQUE`, mode 1 `MASK` cutoff **75/255**, mode 2 `BLEND`, including zero alpha, tint, per-layer UV-set selection, culling and unlit policy. Alpha is stored layer default × current object alpha (and texture alpha), not animated-layer baking. Unrelated ordinary PBR material graphs are not coerced.
- Omission of modes **3–6**, including unsupported-only geometry and a supported secondary layer on an unsupported base. Outline-shell exclusion is opt-in; hidden effects tagged with maximum alpha below **0.02** are excluded by default.
- Temporary quaternion TRS Actions at four samples/frame plus authored times/exact boundaries, collision-safe **0.02-frame** thinning, close-key/long-clip cases, exact imported duration and actual-Action-range fallback for old blends. Float32-effective duration must exceed **0.02 frame**; reimport MDX to obtain exact duration metadata for old blends.
- Explicit rejection in source of bone constraints (even muted), bone drivers and owned multi-slot Actions rather than silent fallback; dedicated regressions exercise muted constraints and multi-slot rejection. Dense sampling/curve conversion remains approximate and can increase time/file size.
- Restoration on exercised preparation, serializer and postprocess failures: temporary mesh/material/Actions, selection/active object, Action/slot, NLA, pose and frame state. **Not** a universal non-destructive or atomic-destination guarantee; failed writes may leave incomplete output. Import's old tagged orphan-action cleanup remains and can delete addon-created Actions. Save separate `.blend` backups.

Material/UV/color/visibility animation, particle simulation, additive/modulate framebuffer blending and native WC3 render parity are outside the export contract. Import/preview still uses internal `wc3_*` properties; recursive export stripping does not remove them from the scene.

### Independent three-model artifact checks

The release workstation's external `PARENT-GATE-VERIFIED.json` records stable-suite summaries/source-hash matches, output hashes and checked errors, cross-referencing independent raw-glTF and stock-Blender evaluations. It is not a runtime payload or a file required by the public test runner.

| Exact fixture | Retained mesh nodes / clips / embedded images | Largest checked raw/source distance | Largest checked stock-reimport/source distance |
|---|---:|---:|---:|
| `Work/2 (95).mdx` | 17 / 11 / 5 | 0.00170913 | 0.0017073 |
| `Work/2.mdx` | 7 / 7 / 8 | 0.0000725143 | 0.00006066 |
| `Work/boneguard.mdx` | 9 / 17 / 1 | 0.00823681 | 0.00851085 |

Independent raw checks decode accessors, evaluate local TRS/quaternion SLERP and skinning; stock Blender glTF reimport is a separate cross-check. Distances are bidirectional nearest-vertex diagnostics in Blender world units at selected poses against the **addon-imported source**, not all surfaces/times, native WC3 reference renders or fidelity percentages. Artifact checks also verified retained/omitted inventories, clip names and exact durations within float precision, embedded buffers/images, and no recursive `extras` or effect markers.

The focused structure auditor reported core checks passing with no errors/warnings, but did not fully validate `KHR_materials_specular` or `KHR_materials_unlit`. **This is not a full Khronos validator result.** Only standard `KHR_*` extensions are permitted; there was no downstream-engine test matrix or native WC3 parity test. Model artifacts were generated before the final multi-slot rejection guard; their imported source clips were single-slot, so that guard does not change their sampling. This does not substitute for final package checks.

## Packaging and publication gates

1. Compile source and register/unregister the addon in the tested Blender runtime.
2. Require the full fixture suite with no skips; inspect output records and confirm hashes match the intended source snapshot.
3. Check `bl_info` and `blender_manifest.toml` versions agree.
4. Build the addon-only ZIP: top-level package Python files, manifest and copied root LICENSE only. Required runtime files include **`particles.py`, `color_preview.py` and `glb_animation.py`**. Exclude caches, tests, credentials, private models/screenshots, logs and generated evidence.
5. Check ZIP integrity, source-byte/member inventory and registration from a fresh extracted ZIP.
6. Perform independent source/artifact review; after publication compare the downloaded GitHub asset hash to the local build's `SHA256SUMS` and `build-manifest.json`.

No finalized ZIP hash or release commit is asserted here. Output files are `dist/io_scene_warcraft_3.zip`, `dist/SHA256SUMS` and `dist/build-manifest.json`; their final values depend on the actual publication build. The root BSD-2-Clause license versus GPL-2.0-or-later manifest inconsistency remains unchanged; do not interpret packaging as relicensing or Blender Extensions approval.

## Historical investigation records

- [Material/render investigation](material-render-investigation.md)
- [Particle preview investigation](particle-preview-investigation.md)
- [Particle animation investigation](particle-animation-investigation.md)

These preserve original rationale and intermediate observations. Their machine-specific commands/evidence links are historical, not required build inputs or added release guarantees. `verify_render_fixture.py` contains historical assertions that may target earlier graph/preview naming; it is not counted automatically among the 33 release scripts.
