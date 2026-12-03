# Glow / stars verification evidence

## Observed result
`2 (95).mdx` imported into live Blender 5.2.2 LTS through `legacy:blender` MCP. Current scene: **WC3 Review - Glow and Stars FIX**, Stand, frame24. Original scenes (`Scene`3 objects, old review55) preserved; new review56 objects. Live material viewport screenshot `.agentteam/mcp_images/blender_look_1796148169208_0.png` visibly includes blue/white halo patches and orange/white star sprites.

## Causes and fixes
* `_11.blp`: image and material existed; EEVEE DITHERED discarded zero-coverage Transparent+Emission radiance. Set additive-base material surface to BLENDED. Real linear-EXR red pixel regression: before RGB(.1,.1,.1) identical to backdrop; after(.6001,.1,.1) for alpha.5. No artificial glow strength/alpha boost or compositor bloom.
* `_7.blp`: five PRE2 emitters; old FACE emission on one-vertex mesh, width/length used as sprite dimensions, missing segment size curve, clamped count on default200frame interval, no camera-facing quads. Retain native Blender PARTICLE_SYSTEM modifiers, supply authored source rectangle, density/FPS/lifetime and render evaluated particles as camera-facing mesh quads with per-corner source color/alpha and authored UV intervals.
* PRE2 enum mapped separately: 0Blend,1Additive,2Modulate,3Modulate2x,4AlphaKey. Reference MPQMaster embeds WhiteoutFlakes; actual mapping `C:/Users/admin/Downloads/WhiteoutFlakes-master/src/io/mdx_model_adapter.cpp:528-543`. Native curves/geometry references in same project's `src/renderer/particle/base/particle_adapters_wc3_m2.cpp` and `output/particle_geometry.cpp`. Godot reference `wc3_particles.gd:235-279` agrees size is square with half-side segment scale, not spawn width/length.

## Reproducible commands and outcomes
Executable for every Blender command: `D:/Program Files/Blender Foundation/Blender 5.2/blender.exe --background --python-exit-code 1`.
* `--python tests/test_particles.py`: **7/7**, including MDX+MDL UV retention, camera-facing geometry, source density/size, zero rate, 24FPS and scene isolation.
* `--python tests/test_effects_render.py`: **1/1**, real EEVEE linear-EXR additive pixel assertions.
* `--python tests/test_material_nodes.py`: **11/11** prior layer/UV/TXAN/export regressions.
* `--python tests/test_blp_decoder.py`: PASS including real Pillow JPEG cases inside Blender.
* `--python tests/test_mdl_parser.py`: PASS synthetic and truncated fixture. System Python lacks pre-existing Pillow dependency, so full MDL runs in Blender.
* `--python tests/verify_effects_fixture.py`: PASS actual source fixture ablation. Glow removal changes **28,763 pixels**; removal of only `_7` stars changes **5,923 pixels** (threshold2/255 at768²). 17 emitter modifiers,5 star emitters,249 total quads,54 star quads at Stand24. See `effects_report.json`, full/without-glow/without-stars PNGs.
* `--python-expr "import runpy,tempfile,os; tempfile.tempdir=os.path.abspath('tests/artifacts/wc3_particles'); runpy.run_path('tests/test_pipeline.py',run_name='__main__')"`: **5/5 PASS**, import→GLB→re-import. `pipeline.log`. First240second attempt timed out on fifth large Spire export; full rerun with600second limit passed all five. Do not mistake first timeout for test failure or skip.
* Repeated registration, reload/unregistration: one WC3 frame handler then zero; PASS.
* Compile all15 production modules and11 test scripts (26files); `git diff --check`: PASS.

## Live deployment and rollback
All live operations through Blender MCP. Backup before replacement:
`C:/Users/admin/AppData/Roaming/BlenderMDX_Backups/20261202_010153_glow_stars/`
contains old addon package and `before_glow_stars.blend` (1,480,416bytes). Save-copy kept current unnamed file path unchanged. Original scenes untouched.

Installed folder: `C:/Users/admin/AppData/Roaming/Blender Foundation/Blender/5.2/scripts/addons/io_scene_warcraft_3`. Disabled old addon, removed stale bytecode/modules, copied source, re-enabled and saved preferences. Version remains1.9.0; path and SHA256 equality, not version, prove deployment. Active new `particles.py` loaded from installed folder; timer registered and exactly one handler for frame/render lifecycle. Eight key source file hashes verified equal (full details in live install JSON/tool evidence). No missing fixture images; old12 plus new12 images intentionally retained with old scene. Star preview54quads visible; glow alpha still.3000000119.

## Limits / non-claims
Native Blender Newton trajectories remain an approximation (cone/line/XYQuad/model-space behavior, exact squirt and animated emission not implemented as Whiteout simulation). Blender native lifetime minimum is one frame; source seconds retained in metadata. Tail geometry is a velocity-stretch approximation. Multi-viewport billboarding follows first active scene viewport, render follows scene camera. glTF retains emitter markers/parameters, not an engine particle runtime. No framebuffer/pixel parity claim, no fix claimed for pre-existing Reforged900 parser baseline. Addon source stays intentionally uncommitted alongside prior parity work.

Independent technical review status recorded separately; subagent completion by itself is NOT verification or app-task approval. Formal room review requires an authorized independent room member (none listed during this turn).

## Final review / live checks
Independent reviewer30 returned no findings; reviewer35 timed out after600seconds and produced no artifact. Their results were collected, not treated as approval. Formal shared task remains open for independent authorized review. Owner independently reran7particle+1pixel tests, compilation26files, diff check, Convert17-to17 and Toggle smoke. Live camera change aligns all star normals >=.9999999776. Saved copy live_review.blend1952175bytes includes current review and preserved original scenes. Timer update measured10.59-59.89ms on this fixture (period.15s); native preview is not a performance-parity claim.
