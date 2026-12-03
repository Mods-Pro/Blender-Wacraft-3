# WC3 fixture render verification — 2026-12-01

Fixture: `D:/Program Files/war3edit/Work/2 (95).mdx` (`HeroMoonPriestess`, MDX v800).
Blender: **5.2.2 LTS**, hash `d13f752e3b9c`. Godot MCP reports **4.7.2-stable**.

## Images and comparison limits

- `blender_stand.png`: EEVEE raster preview, 1152x648, Standard view transform, Stand action at local frame 0. Reproduce with:
  ```powershell
  & 'D:/Program Files/Blender Foundation/Blender 5.2/blender.exe' --background --python-exit-code 1 --python tests/verify_render_fixture.py -- --render
  ```
- `blender_stand_cycles.png`: earlier Cycles diagnostic with the same approximate camera, 16 samples. Cycles and EEVEE do **not** give equivalent closure/transparency results for this fixture. The Cycles picture must not stand in for the raster preview.
- `godot_stand_reference.png`: copied from the read-only MCP `editor_screenshot(source="game", max_resolution=1152)` capture at `.agentteam/mcp_images/godot_editor_screenshot_1796136638807_0.png`. UI identifies `HeroMoonPriestess (2 (95).mdx)` and `Stand`. MCP explicitly reported `stale_frame=true`; this is a previously rendered paused/background frame, not a synchronized new simulation frame.
- Godot runtime camera inspection: position `(185.8337097,161.934082,356.9291077)`, Euler rotation `(-.22,.55,0)`, vertical FOV 75 degrees. Blender conversion used `(-godot.x,godot.z,godot.y)*.03`, approximate focus `(0,82.08,0)`.

**Observed qualitative comparison:** EEVEE preserves the blue body detail, starry shield/cloth, bright cyan outline, tail and rider silhouette seen in Godot. Cycles instead shows a conspicuously flat cyan surface and is not a passing parity result. EEVEE remains darker, casts a strong ground shadow absent in the reference, and does not show the accumulated sparkles/foot particles in the paused Godot image. The animation pose and TXAN phase are not time-matched. Godot uses its generated shader's fixed ambient/diffuse lighting, whereas this Blender preview uses a sun and world. Per-layer depth/culling and additive/modulate blending remain single-surface approximations. **No pixel parity or image-error score is claimed.**

## Fresh verification results

All Blender invocations below used `--background --python-exit-code 1`.

| Command / script | Observed result |
| --- | --- |
| `python tests/test_render_semantics.py` | PASS (five semantic test functions) |
| `python tests/test_blp_decoder.py` | PASS framing/mocks; real JPEG explicitly SKIP because host Python lacks Pillow |
| Blender `--python tests/test_blp_decoder.py` | PASS, including actual Pillow JPEG decode and both component-ID families |
| Blender `--python tests/test_material_nodes.py` | 6 PASS: alpha-key cutoff, per-layer chains, all filter modes, multi-UV, opaque visibility/fade, global TXAN endpoint |
| `py_compile` over addon `*.py` | COMPILE_PASS 14 |
| Blender register then unregister | REGISTER_UNREGISTER_PASS |
| Blender `--python tests/headless_import.py -- 'D:/Program Files/war3edit/Work/2 (95).mdx'` | exit 0: objects 53, materials 26, images 14, armatures 1, actions 61, particle modifiers 17 |
| Blender `--python tests/verify_render_fixture.py -- --render` | exit 0, assertions and EEVEE image saved; clean scene has 52 mesh objects (no default Cube), 18 source geosets, 12 source layers |
| Blender `--python tests/test_mdl_parser.py` | PASS synthetic MDL and truncated fixture recovery |
| Blender pipeline command below | TOTAL 5, PASSED 5, FAILED 0, each import/export/re-import |

Pipeline command uses a normal absolute Windows temporary path because Blender's glTF exporter mishandles a `\\?\` temporary root:

```powershell
& 'D:/Program Files/Blender Foundation/Blender 5.2/blender.exe' --background --python-exit-code 1 --python-expr "import runpy,tempfile,os;tempfile.tempdir=os.path.abspath('tests/artifacts/wc3_render_parity');runpy.run_path('tests/test_pipeline.py',run_name='__main__')"
```

Fixtures: `hero_priestess`, `bladestorm_ribbons`, `rifleman_character`, `texture_anim_wing`, `split_normals_spire` — all PASSED. Existing suite checks basic GLB structure/additive metadata and roundtrip import; it does not validate a rendered GLB image or prove that all layer/UV animation is exported.

## Non-green checks (not concealed)

- Plain host `python tests/test_mdl_parser.py` cannot import `PIL`, already imported by the **HEAD** importer as well. Blender bundled Python runs it successfully. No package installation performed.
- `tests/test_mdx_reforged.py` fails for v900 with `chunk id "shad" not in "['LAYS']"` after a geoset layout warning. Reproduced in Blender and in host Python (PIL stubbed). Also independently reproduced with **HEAD parser source loaded in memory and importer entirely stubbed**, proving this failure predates the current importer/BLP diff. Parser/classes/binary were not changed. It remains an existing Reforged layout limitation, not a passing test.
- Blender 5.2 emits `use_nodes` deprecation warnings for Blender 6.0 and glTF animation-baking warnings; tested commands still exit 0.

Full fixture assertions and decoded JPEG samples are in `fixture_report.json`. The report is generated, not a substitute for watching the commands or images.


## Step 6 ? independent review dispositions and fresh verification

- **Global TXAN period (confirmed, fixed):** keys at 1000/4000 ms with GLBS duration 6000 ms previously evaluated differently at 1000 and 7000 ms (0 versus 0.333333). Missing 0/duration endpoints now use the last-to-first wrap bracket from `wc3_tracks.gd:44-57`; CYCLES spans the full duration. Keys outside the global window are excluded, existing authored endpoint keys are preserved. Added LINEAR, STEP, single-key and out-of-window regressions. Curved tangents/quaternion-to-Euler fidelity remain an explicit approximation, not a newly claimed exact evaluator.
- **Pillow tile representation (confirmed, fixed):** ordinary tuple tiles failed the previous namedtuple-only `_replace` path with `AttributeError`. Current tests exercise both forms. Blender bundled Pillow is 13.0.0 with namedtuple `_Tile`; older Blender/Pillow versions were not installed/run here. Compatibility coverage for ordinary tuples is a focused simulated API check.
- **APP14/YCCK (confirmed, fixed):** a real 8x8 four-component JPEG with unchanged compressed data but Adobe transform=2 decoded to `(0,33,86,255)` instead of raw BGRA `(95,175,215,255)`. Removing Adobe APP14 interpretation for four-plane BLP JPEG fixes it. Tests cover absent/0/2 metadata, SOF/SOS component IDs 0..3 and 1..4, and opaque alpha. Unrelated metadata and bytes after SOS are retained; this is raw-plane WC3 behavior, not a generic CMYK/YCCK color conversion. Cache schema is now **bgra3** (supersedes step-5 bgra2).
- **GLB material classification (confirmed, fixed):** opaque unshaded base plus additive overlay was rewritten from FilterMode 0 to 3 by an old AddShader/no-Principled heuristic. Explicit `wc3_filter_mode` is now authoritative; the heuristic remains only for legacy scenes without this metadata. Regression checks every mode 0..6 and the legacy fallback. Imported outline tags remain recognized; no new outline misclassification was reproduced, so that heuristic was not broadened.
- Independent exporter reviewer reproduced `0 -> 3`, `DITHERED -> BLENDED`, and an unwanted `_addmask` replacement on the old classification path. Parent independently reproduced the filter-mode change, added a failing regression and verified the bounded fix. One earlier exporter child returned empty, and the dedicated TXAN-reference child timed out; neither is counted as a successful review.

Fresh post-fix runs on Blender 5.2.2 LTS:

| Check | Observed result |
|---|---|
| `tests/test_material_nodes.py` | **11/11 pass** (all FilterModes, UV sets, alpha, global TXAN boundary/period, export classification/tag) |
| `tests/test_blp_decoder.py` in Blender | **pass**, real Pillow JPEG paths exercised (not skipped) |
| Host `tests/test_blp_decoder.py` | pass for framing/tile tests; real JPEG explicitly skipped because host lacks Pillow |
| Host `tests/test_render_semantics.py` | pass |
| `tests/test_pipeline.py` in Blender, normal artifact tempfile root | **5/5 pass** import/export/re-import fixtures |
| Addon register/unregister | pass |
| `tests/test_mdl_parser.py` in Blender | pass, synthetic and truncated fixtures |
| Compile all addon modules | **14/14 pass** |
| `git diff --check` | pass |
| Fresh `tests/verify_render_fixture.py -- --render` | pass, **52 mesh objects, 26 materials, 14 images, 1 armature, 61 actions, 17 particle modifiers**, 18 source geosets and 12 source layers |
| `tests/test_mdx_reforged.py` | still fails v900 at `shad` vs `LAYS`; also reproduced from `git show HEAD:.../parser.py` with importer fully stubbed; unchanged parser/classes/binary/test |

The regenerated `blender_stand.png` and `fixture_report.json` use bgra3. Removed throwaway `_review_*` probes and stale/other-fixture cache copies; kept the 12 main-fixture bgra3 texture cache files. No new dependencies, parser changes, version bump, ZIP build, commit, interactive Blender scene edits, or Godot project changes.


### Final independent review and task-board status

Read-only verifier `sub-17660-5-18` independently ran the exact material and decoder Blender commands above. Observed **exit 0 / 11 PASS** material tests and **exit 0 / PASS BLP decoder**. It inspected the global TXAN window/boundary code, Adobe raw-plane handling and explicit FilterMode priority. No additional blocking finding was reported; this focused review did not independently run the broader pipeline or certify visual equality. Parent also repeated material/decoder/compile/diff checks after final whitespace cleanup; all passed.

The earlier final-review child reported no blocking finding but omitted its detailed command evidence; the focused verifier above provides the concrete independent evidence instead. Shared task objection-1 is resolved. Task-board nomination of the subagent was rejected because it is not a room member; only Blender is registered in this room. Technical step 6 is complete, but the shared task remains unapproved/uncompleted until an authorized independent room member can review it. No self-approval was used.
