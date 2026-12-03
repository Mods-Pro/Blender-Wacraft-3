# BlenderMDX — Agent Guidelines

## Overview and evidence boundary

BlenderMDX imports Warcraft III `.mdx` / `.mdl` models, `.blp` textures, sequences and effect previews into Blender, and exports **one self-contained standard glTF 2.0 `.glb`** per model. The declared minimum is Blender 4.2; v1.11.0 testing covers **Blender 5.2.2 LTS, build `d13f752e3b9c` only**, not a retested 4.2–5.2 matrix. Read [current release notes](docs/releases/v1.11.0.md) and [verification scope](docs/verification/README.md); historical reports do not expand the contract.

## Directory structure

- `io_scene_warcraft_3/`: addon package.
  - `__init__.py`, `blender_manifest.toml`: registration and synchronized version metadata.
  - `parser.py`, `mdl.py`, `binary.py`: binary/text parsers and low-level reader. Both formats produce the same `WarCraft3Model`; `parser.load_mdx()` detects format from content.
  - `blp.py`: BLP decoding with the existing Pillow dependency and optional NumPy acceleration.
  - `importer.py`: scene, materials, actions, bone hierarchy, cameras/lights and exact sequence-duration metadata on new imports.
  - `operators.py`: UI operators, single GLB export, reversible temporary mesh/material preparation and `postprocess_wc3_glb()`.
  - **`glb_animation.py`**: required runtime module creating/restoring temporary dense quaternion TRS Actions for standard skeletal export.
  - **`particles.py`**, **`color_preview.py`**: required runtime modules for PRE2 and opt-in Standard preview.
  - `ui.py`: `VIEW_3D` → sidebar **WarCraft 3**; other data/helpers are in `classes.py`, `constants.py`, `types.py`, `utils.py`, `preferences.py`.
- `tests/`: Blender regression scripts and host release-tool checks.
- `tools/run_tests.py`, `tools/build_release.py`: isolated regression runner and addon-only ZIP builder.
- `tools/wc3_glb_viewer/`: optional stock Godot viewer utility, not a required export adapter, runtime reconstruction layer, addon ZIP member or engine-validation claim.
- `docs/`: release notes and verification documentation. Do not publish private game fixtures/screenshots or generated evidence.

## Verification and build commands

Run from the repository root, with legally available fixture resources:

```bash
python tools/run_tests.py --blender "/path/to/blender" --suite synthetic --output "/path/to/fresh-synthetic-output"
python tools/run_tests.py --blender "/path/to/blender" --suite full --work-dir "/path/to/Work" --resource-dir "/path/to/resources" --require-fixtures --output "/path/to/fresh-full-output"
python tests/test_release_tools.py
python tools/build_release.py
```

Registration smoke example (adjust the executable path):

```bash
"D:/Program Files/Blender Foundation/Blender 5.2/blender.exe" --background --factory-startup --disable-autoexec --python-exit-code 1 --python-expr "import sys; sys.path.insert(0, '.'); import io_scene_warcraft_3 as addon; addon.register(); addon.unregister()"
```

Recorded stable-source gates are full **33 PASS/0 SKIP/0 FAIL**, synthetic **21 PASS/0 SKIP/0 FAIL**, including standard GLB **14 tests** and animation **11 tests**; host release tools **6 tests**, **56 Python files compiled** and register/unregister passed. These are scoped source checks, not final ZIP/publication evidence. Missing fixtures are SKIP, never PASS, unless `--require-fixtures` makes them failures.

Build outputs: `dist/io_scene_warcraft_3.zip`, `dist/SHA256SUMS`, `dist/build-manifest.json`. ZIP inventory is package top-level Python files, manifest and copied root LICENSE. **Include `glb_animation.py`, `particles.py` and `color_preview.py`**. Verify integrity, exact source bytes and fresh extracted-ZIP registration. Exclude caches, tests, credentials, private models/screenshots, logs and generated evidence. Do not claim a final checksum/commit before the final build and downloaded-asset comparison.

## Architectural boundaries

### 1. Version and license metadata

Synchronize any authorized version change in both `__init__.py` (`bl_info['version']`) and `blender_manifest.toml` (`version`). Do not silently change licensing: root LICENSE is BSD-2-Clause while the existing manifest declares GPL-2.0-or-later. That inconsistency is unchanged, not a relicensing or Extensions-platform approval.

### 2. One standard GLB (`WARCRAFT_3_OT_export_glb`, `warcraft_3.export_glb`)

- Export supported mesh geometry, rig/skin, embedded textures, static materials and owned skeletal clips. No second compatibility tier, required sidecar or consumer-specific engine adapter.
- WC3 FilterMode **0 → OPAQUE**, **1 → MASK** with cutoff **75/255**, **2 → BLEND**. Modes **3–6 are omitted**, never mapped to fake alpha blending, luminance-alpha textures or additive metadata. Keep supported secondary layers even if the base is unsupported; omit unsupported-only faces/meshes.
- Flatten only WC3 materials. Unrelated ordinary Blender PBR materials must reach the stock serializer without WC3 coercion. Keep per-layer static UV-set selection, current object tint, culling/two-sided state and standard unlit behavior. MASK/BLEND alpha uses **stored layer default × current object alpha**, then texture alpha, including exact zero; it is not a bake of animated layer nodes. OPAQUE uses standard opaque alpha semantics.
- Outline shells stay **included by default**. Hidden-effect meshes with `wc3_max_alpha < 0.02` are excluded by default. Exclude PRE2/RIBB preview/effect/emitter markers; do not serialize runtime payloads.
- `export_extras=False` plus recursive postprocess removal means **no `extras` anywhere in GLB JSON**. Use only standard `KHR_*` extensions (unlit where applicable), never custom WC3 extensions. Source `wc3_*` properties remain internal import/preview data; do not purge them from the user's scene.
- Material/UV/color/visibility animation, WC3 framebuffer additive/modulate operations, native particle simulation and full native render parity are outside the contract.
- `postprocess_wc3_glb()` uses an **in-memory material policy**, not serialized WC3 properties, filters/renames owned skeletal clips and writes four-byte-aligned GLB chunks. Its legacy name is not a WC3-payload promise.

### 3. Skeletal export and restoration

- Use `glb_animation.sampled_skeletal_actions()`: temporary quaternion TRS Actions, **four samples/frame** plus authored times and exact endpoints. Collision-safe **0.02-frame thinning** prioritizes boundaries, then authored keys, then the grid; evaluate values at retained times. Float32-effective clip duration must be **above 0.02 frame**. Dense sampling costs time/space and approximates curves between samples.
- The stock glTF path uses `ACTIONS`, with force sampling, single-armature merging, frame-range cropping and animation-size optimization disabled. Filter to owned skeletal clips; do not serialize foreign, child/shader or `#UNANIMATED` Actions as skeletal clips.
- Reject bone constraints **including muted ones**, bone drivers and owned multi-slot Actions explicitly. Do not merge arbitrary channelbags or silently fall back to integer-frame sampling.
- New imports store `glb_sequence_duration_frames`. Old Actions without it use actual `action.frame_range`, not inferred padding removal. Reimport MDX for exact source duration.
- Never edit source FCurves/handles/modifiers for export. Restore temporary mesh/material/Action state, original selection/active object, Action/slot, NLA, pose and frame using cleanup paths, including preparation failures. Current failure tests exercise preparation, serializer and postprocess paths; do not generalize them into universal non-destructive or atomic-destination guarantees. Failed export can leave an incomplete destination. Advise separate `.blend` backups.

### 4. Import/preview remains separate

- Tagged Actions use `_new_tagged_action` ownership. `purge_orphaned_wc3_actions()` must not delete untagged user Actions; existing cleanup can still remove addon-created missing-owner/zero-user Actions. Do not promise all orphan Actions survive import.
- Layer alpha nodes use `LayerAlpha_Mat{material}_L{layer}` and runtime `model.alpha_node_map`. Team-color merging can move layer 1 alpha to `_L0`; do not guess indices. Keep `_iter_action_fcurves`/`make_action_cyclic` for legacy versus layered Blender Action traversal, but respect the skeletal export multi-slot rejection.
- Preview/display and effect approximations are not native WC3 equivalence. Preserve opt-in Standard preview and existing source sRGB textures; do not add RGB-transfer/recolor/bake migrations to solve export concerns.

### 5. Geometry, parsing and dependencies

- Guard custom split normals against zero vectors/invalid loops, especially on Blender 5.x.
- MDX 800/900/1000 layouts are version-gated; shader/emissive/fresnel and geoset LOD fields are parsed. TANG/SKIN and unsupported `CORN`/`BORN`/`FAFX` chunks are skipped; full Reforged HD skinning/shaders remain incomplete. Tested MODL layout is 80-byte name plus 260-byte animation filename.
- Keep MDL/MDX importer representation shared. MDL color literals are BGR; MDX GEOA static color is RGB and KGAC tracks are BGR.
- Use Blender APIs/standard library plus existing Pillow/optional NumPy. **No new third-party pip dependencies or automatic installers** in the addon. Prefer minimal complete changes and existing helpers; identify intentional shortcuts with `shortcut:`.

## Claim discipline

Independent three-model raw-glTF/stock-reimport checks compare selected vertices/poses against addon-imported source, not a fidelity percentage or native WC3 reference. No full Khronos validation (including complete extension validation), downstream-engine matrix or untested Blender-version coverage is established. Keep historical release notes unchanged as historical records; document current limitations explicitly.
