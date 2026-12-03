# Continuous stars and purple smoke — verification record

## Scope and result

Fixture: `D:/Program Files/war3edit/Work/2 (95).mdx` (HeroMoonPriestess), Stand sequence, Blender **5.2.2 LTS**, hash `d13f752e3b9c`, 30 FPS. This is an animation-continuity repair, not a claim of full WC3 renderer parity.

The earlier native Newton point-cache preview lost its history at timeline restart. The independent pre-repair reproduction is recorded in `.agentteam/particle_animation_reproduction_review.txt`. Its source hash differs from the repaired version and it must not be interpreted as a review of the final code.

The current preview in `io_scene_warcraft_3/particles.py` uses a deterministic fixed-120-Hz PRE2 simulation, per-emitter RNG, a continuous live-playback clock, and one-lifespan idle prewarm. Disabled native particle modifiers remain as compatibility markers, not the source of the visible preview. Rectangle dimensions, cone angle/variation, gravity, lifetime, color/alpha/scaling/atlas data are preserved. ModelSpace flag `0x80000` keeps the corresponding smoke in the current emitter's local space. Blend smoke uses BLENDED and per-emitter back-to-front face sorting. No authored opacity/rate/brightness was boosted to conceal a timing failure.

## Fresh verification commands and observed results

Run from the repository root in PowerShell, with:

```powershell
$b = 'D:/Program Files/Blender Foundation/Blender 5.2/blender.exe'
& $b --background --python-exit-code 1 --python tests/test_particle_animation.py
& $b --background --python-exit-code 1 --python tests/test_particles.py
& $b --background --python-exit-code 1 --python tests/test_effects_render.py
& $b --background --python-exit-code 1 --python tests/verify_particle_animation.py
```

Observed exit 0 for each:

- Time-domain animation tests: **6/6**.
- PRE2 regression tests: **7/7**.
- EEVEE additive/background linear pixel test: **1/1**, red channel `0.60009765625` versus background `0.0999755859375`; green/blue background preserved.
- HeroMoonPriestess continuity fixture: **124 sampled frames, 3 wraps**. Stars **54–54** visible quads, smoke **135–138**. At the wraps, **238 / 237 / 228** particle IDs survive; maximum surviving-particle world displacement is **0.09228 / 0.09476 / 0.09654** Blender units. This tests history retention and movement, not counts alone. Mean evaluation approximately **7.64 ms** in this run; not a universal performance guarantee.
- `continuity_report.json`, six PNG captures, and `continuity_contact_sheet.png` contain the numerical/render evidence. The background fixture forces PlaybackClock's playing argument because headless Blender has no live-playing window; the live check below separately exercises the real UI clock.

Additional Blender test commands, each with `--background --python-exit-code 1 --python`:

- `tests/test_blp_decoder.py`: PASS.
- `tests/test_material_nodes.py`: **11/11**, PASS.
- `tests/test_mdl_parser.py`: PASS (synthetic and truncated input cases).
- `tests/test_render_semantics.py`: PASS.
- Repeated addon registration leaves exactly one particle callback in each of `frame_change_post`, `render_pre`, `render_complete`, `render_cancel`, `load_post`, `undo_post`; unregister leaves zero in all six.
- Paused rewind probe, frame 0 → 20 → 0: max vertex-coordinate difference **0.0**. A suspected stale rewind issue was not reproduced; no additional fix was applied.
- Python source compilation: **28 files**, PASS. `git diff --check`: exit 0.

### GLB pipeline rerun and harness limitation

An ordinary pipeline run first timed out after 420 s. A second ordinary invocation failed with `WinError 123`: the host's extended Windows temporary directory (`\\?\...`) was combined with a forward trailing slash by the glTF exporter. This is a path/harness failure, not a passing export result.

The full suite was rerun with a normal temporary root, without changing production code:

```powershell
& $b --background --python-exit-code 1 --python-expr "import tempfile,runpy;tempfile.tempdir='D:/Program Files/war3edit/BlenderMDX/tests/artifacts/wc3_particle_animation';runpy.run_path('D:/Program Files/war3edit/BlenderMDX/tests/test_pipeline.py',run_name='__main__')"
```

Observed **exit 0, 5 passed / 0 failed**: hero_priestess, bladestorm_ribbons, rifleman_character, texture_anim_wing, split_normals_spire. Full output: `pipeline_recheck.log`. The extended-temp-path compatibility problem is not repaired by this change.

### Known unrelated failed parser test

`tests/test_mdx_reforged.py` exits 1 on synthetic version 900, `chunk id "shad" not in "['LAYS']"`. The repository guide already documents missing Reforged shader/header fields. This animation change does **not** fix or claim support for that case. No “all repository tests pass” claim is made. Blender 6.0 `use_nodes` deprecation warnings remain.

## Live Blender MCP verification and deployment

All edits to the live application used `legacy:blender` MCP. Before deployment, both the installed addon and a copy of the user's Blender state were saved under:

`C:/Users/admin/AppData/Roaming/BlenderMDX_Backups/20261202_014038_continuous_particles/`

- `io_scene_warcraft_3/`: pre-deployment addon rollback.
- `before_continuous_particles.blend`: **1,821,622 bytes**.
- `continuous_review.blend`: repaired review copy, **2,223,166 bytes**.

The deployed installed addon was verified by SHA-256 against all **15** repository Python source files. Final `particles.py` SHA-256: `70962b8550c053e3b4bfa617f03a9b13f50cc9d7b8fddbbdcdb887b67fce5f55`.

Active review scene: **WC3 Review - Continuous Effects FIX**, Stand, range **0..40**, 30 FPS, 17 emitters. Final check: frame 24, 54 star quads, 135 smoke quads, playback stopped. The current unsaved file path stays empty because save operations used `copy=True`.

Preserved scenes: `Scene` (3 objects), `WC3 Review - 2 (95) - New Addon` (55), `WC3 Review - Glow and Stars FIX` (56). The new review scene has 56 objects. No old scene was deleted or overwritten.

Actual UI playback was recorded for **6.000554 seconds**, **179 frame callbacks**, approximately 29.83 callbacks/sec at requested 30 FPS, **5 timeline wraps**. Star quads remain 54; smoke remains 135–138. The unwrapped particle clock advances by 1/30 s across ordinary 40→0 wraps and 2/30 s across a dropped-frame 39→0 wrap. `live_playback_report.json` records every row. Callback rate is not a GPU presentation/FPS benchmark.

Live viewport evidence:

- `.agentteam/mcp_images/blender_look_1796151950499_0.png` — material viewport.
- `.agentteam/mcp_images/blender_look_1796152641246_0.png` — frames 38,39,40,0,1,2. A strip is visual supplemental evidence, not proof of continuous clock behavior by itself.

## Independent review status — not approved

A substantive **pre-repair reproduction** exists in `.agentteam/particle_animation_reproduction_review.txt`. A previous partial final-review note at `.agentteam/particle_animation_independent_review.txt` only records a then-current five-test run and explicitly leaves source findings unfinished; it is **not final approval**.

A fresh independent final-code reviewer, `sub-17660-5-45`, was asked to inspect final sources and run tests without MCP or shared writes. Collection returned **failed: subagent timed out after 600 s**, with no substantive final findings. Earlier research/reproduction child IDs from the prior runtime cannot be re-collected in this runtime (`unknown subagent id for this runtime generation`). Room roster contains only the owner. No independent room-member approval has been obtained; formal task `task-18ed30b669d3556c` must remain open. Local verification and an attempted review are not substituted for approval.

## Remaining limits / accepted bounded scope

- The deterministic RNG, 120-Hz step and steady idle prewarm are preview conventions, not WC3's exact particle history or random stream.
- Only this fixture's Stand looping is numerically/live verified here. No synchronized WC3/D3D12 reference video or framebuffer comparison was performed for the purple smoke shape.
- Sparse seeks/reopens rebuild from current emitter placement rather than reconstructing the full historical animated bone trajectory. Source bone interpolation itself is not made exact by this particle repair.
- Curved scalar-track tangents, repeated/animated Squirt behavior, exact head/tail/XYQuad semantics, multiple-model sequence clocks and multi-viewport billboard parity are not claimed complete.
- Alpha sorting is within each emitter; intersecting transparent emitters/materials can still have ordering differences from the native renderer.
- GLB export retains emitter metadata, not an engine particle runtime. Standard glTF has no native additive particle simulation.
- No production source changed during this final verification continuation. No version bump, clean/reset or unrelated dirty-source revert was performed.
