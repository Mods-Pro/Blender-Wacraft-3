# Standard GLB exporter improvement — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax.

**Goal:** Export one self-contained standard glTF 2.0 GLB that keeps supported geometry, static materials, skin and sequence animations as faithfully as standard GLTF permits, while omitting unsupported WC3 effects and proprietary extras.

**Architecture:** Keep source import/preview behavior intact. Export uses ordinary Principled/PBR materials with explicit supported alpha policy and UV selection; unsupported framebuffer blend layers and PRE2/ribbon/event/collision-only markers are omitted. Animation stays in standard translation/rotation/scale channels, with exact imported clip endpoints and dense, temporary, reversible sampling before stock glTF serialization. Export postprocessing only filters animation names and writes aligned GLB chunks; it does not need WC3 extras.

**Tech Stack:** Blender Python 4.2+ APIs; bundled glTF exporter; headless Blender integration tests; project test/release tools.

**Spec:** Caller request in conversation: “just export the best standard GLB, omit anything that cannot be carried and do not package missing WC3 data; test the three named MDX models, then push and release.”

## Global Constraints

- Keep all implementation in the isolated `standard-glb-v1.11.0` worktree until tests/review pass.
- Preserve import and Blender preview semantics; do not mutate installed/live Blender or source release.
- Do not serialize `wc3_*` custom properties or PRE2 marker payload into GLB.
- Keep the GLB self-contained, no sidecars or engine adapter.
- Do not claim unsupported additive/modulate/ribbon/PRE2 playback.
- Keep dual version metadata synchronized; add no dependencies or game assets.
- Push/tag/publish only after actual tests and independent review; no token in source, argv, logs or artifact.

## Review Focus

- Alpha zero and cutoff: standard material factors must preserve fully transparent states and a documented mask cutoff.
- Multi-layer materials: supported layers keep their corresponding UV set and static tint; unsupported framebuffer layers are skipped explicitly.
- Animation: owned clips only, exact terminal fractional time, compatible Action slots, state restoration on exceptions.
- Export hygiene: no `wc3_*` extras, PRE2 markers, or mutation/leak of source scene data.
- Fixture complexity: 98 shader actions / long birth clip must not create unbounded work or cause regressions on `2.mdx`.

## File map

- `io_scene_warcraft_3/operators.py`: standard material and mesh flatten policy, no payload markers, safe GLB postprocess, transaction boundary.
- `io_scene_warcraft_3/importer.py`, `types.py`: persist exact sequence duration on owning action/sequence properties needed by the exporter.
- `io_scene_warcraft_3/glb_animation.py`: temporary reversible dense skeletal TRS sampling context/helper.
- `tests/test_standard_glb.py`: standard output contract, material factors/UV, animation endpoint and restoration checks; add explicitly to runner manifest.
- `tests/test_pipeline.py`, `tests/test_material_nodes.py`, `tests/test_release_tools.py`: replace old WC3-extras contract with standard GLB expectations and adjust suite count.
- `README.md`, `docs/releases/v1.11.0.md`, `docs/verification/README.md`: scope, unsupported features, tests and version notes.
- `io_scene_warcraft_3/__init__.py`, `blender_manifest.toml`: synchronized release version.

## Tasks

### Task 1 — Standard GLB tests and output policy
- [x] Add regression assertions for no WC3 extras/marker nodes, embedded images, supported alpha/UV/static tint, zero alpha and unsupported layer omission.
- [x] Run test against current code and verify expected failures.
- [x] Implement material preparation without metadata-dependent postprocessing; unsupported blend modes are omitted rather than emulated as ordinary alpha blend.
- [x] Enclose preparation, export and postprocessing in guaranteed cleanup/restoration. Final ruling: retain outline shells by default, keep the existing hidden-effect exclusion; do not promise material/visibility animation.
- [x] Run focused material/export tests.

### Task 2 — Exact, denser skeletal sequence export
- [x] Add failing test for sequence exact duration (including 0.28s), active-only output, and dense pose samples at fractional frames.
- [x] Record exact source duration on imported sequence Action metadata and Blender sequence property group without sending it as GLB extras.
- [x] Implement reversible quarter-frame sampling for tagged skeletal TRS curves and exact terminal sample, preserving Action/slot, keyframes, modifiers, bone rotation mode, frame/subframe and scene state.
- [x] Fix active-only merge naming/filtering; verify foreign model and shader Actions are excluded.
- [x] Run focused tests plus real Hero/Spire/BoneGuard endpoint/pose comparison; measure runtime and file growth.

### Task 3 — Full gate and independent review
- [x] Update pipeline contract and runner counts; run focused tests, then all synthetic/full required fixtures.
- [x] Re-export the three requested MDXs in isolated factory-startup Blender; validate with Blender reimport and GLB core structural checks; inspect contact sheets and compare animation endpoints/midpoints.
- [x] Obtain independent read-only review, address objections, rerun affected tests.
- [x] Verify compilation, registration/unregistration, cleanliness of worktree and absence of WC3 extras in all three artifacts.

### Task 4 — Version and release
- [x] Update both version files and README/release notes/verification instructions.
- [x] Build deterministic release ZIP; verify contents, source byte parity, SHA-256, install/register test from extracted package.
- [ ] Commit and push the authorized new branch/tag without force; create new GitHub Release with ZIP/checksums/manifest (external publication gate after this source snapshot).
- [ ] Download public release assets and verify exact bytes/hashes before reporting completion (external publication gate after this source snapshot).

## Verification

Use Blender 5.2.2 background and existing fixture/resource paths. Final gate follows `tools/run_tests.py --suite full --require-fixtures` into a fresh evidence directory, `tests/test_release_tools.py`, `tools/build_release.py`, byte/hash checks and independent review. Blender 4.2 support remains unverified unless that runtime becomes available.


## Verified source/package snapshot before publication

- Actual runtime: Blender 5.2.2 LTS `d13f752e3b9c`; both version declarations 1.11.0. `full-v111`: 33 PASS/0 SKIP/0 FAIL; `synthetic-v111`: 21 PASS/0 SKIP/0 FAIL. Host release tools: 6; standard GLB: 14; skeletal: 11; compile: 56 Python files; registration/unregistration passed.
- Corrected collision-safe float32 sample selection with raw/full-operator/stock-reimport regressions. Boundaries > authored > grid; close times may be thinned; owned multi-slot Actions, constraints and bone drivers reject rather than silently corrupt.
- Three exact private fixtures exported/reimported; retained mesh/clip/image counts: Hero 17/11/5, Spire 7/7/8, BoneGuard 9/17/1. Recursive extras zero; embedded data; per-sampler endpoints/inventories checked. Selected raw and stock poses compare to addon source, not native WC3 or a continuous fidelity bound.
- Independent code finding resolved by explicit multi-slot rejection and independent rerun. Independent artifacts and local package/docs received scoped approval. Core checks are not full Khronos extension validation; no downstream-engine/version matrix claimed.
- Private render harness imported at factory 24 FPS before changing to 30 FPS. Two-line harness-only correction sets FPS before import, removing selected Hero/Bone pose discrepancy. Twelve final private images regenerated; static material/visibility differences remain deliberate limits. Game assets/evidence are not committed.
- ZIP built twice identically: 19 members (17 runtime Python + manifest + LICENSE), 74,223 bytes, SHA-256 `80516c182c276661df87f274f327a864f8fae21df55330932ef829d6cb2259f0`. Exact source bytes/member hashes, fresh extracted registration independently checked.
- Remaining external gate: non-force new branch + annotated tag, draft asset digests, public release and downloaded-byte verification. Preserve v1.10.0 and production main/live Blender; no installation/deployment is part of this release task.
