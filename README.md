# BlenderMDX — Warcraft III Importer & GLB Exporter

[![Blender 4.2+](https://img.shields.io/badge/Blender-4.2%2B-orange.svg)](https://www.blender.org/)
[![License: BSD-2-Clause](https://img.shields.io/badge/License-BSD--2--Clause-green.svg)](LICENSE)
[![GitHub release](https://img.shields.io/github/v/release/Mods-Pro/Blender-Wacraft-3)](https://github.com/Mods-Pro/Blender-Wacraft-3/releases)

**English** | [Tiếng Việt](#tiếng-việt)

Import Warcraft III `.mdx` / `.mdl` models, `.blp` textures, animation sequences and PRE2 effects into Blender, then export a single standard glTF 2.0 `.glb` with `wc3_*` metadata. **v1.10.0** improves animation sampling, material isolation, particle previews and opt-in Standard color preview.

Designed for Blender 4.2+, with this release tested on **Blender 5.2.2 LTS**. Other Blender versions have not been revalidated for this release. Viewport shading and particle simulation are approximations, **not pixel-perfect Warcraft III / MPQMaster / D3D12 rendering**.

![BlenderMDX preview](docs/preview.png)

## Install

1. Download **`io_scene_warcraft_3.zip`** from the [latest release](https://github.com/Mods-Pro/Blender-Wacraft-3/releases/latest). Do not install GitHub's automatic source-code ZIP as the addon.
2. In Blender, open **Edit → Preferences → Add-ons → Install from Disk…**.
3. Select the downloaded ZIP and enable **WarCraft 3 .mdx Importer & Game Engine .glb Exporter**.
4. Restart Blender after replacing an older version. Save your work before updating.

For manual installation, copy only `io_scene_warcraft_3/` into:

```text
%APPDATA%\Blender Foundation\Blender\<version>\scripts\addons\
```

```bash
git clone https://github.com/Mods-Pro/Blender-Wacraft-3.git
```

No models, extracted game resources, tokens or pip-install scripts are bundled. The existing BLP decoder uses Pillow; the tested Blender distribution provides it, and optional NumPy acceleration is used when available. No new runtime dependencies are introduced by this release. Custom Blender builds may need these existing libraries available in their Python environment.

## Features

- **MDX and MDL:** common model representation for geometry, UVs, normals, bones/helpers, attachments, events, collision metadata, cameras and lights.
- **Classic / partial Reforged parsing:** MDX 800, 900 and 1000 layout handling, including shader/emissive/fresnel fields and LOD offsets. Unsupported Reforged chunks are skipped; HD skin weights/tangents and shader parity are not implemented.
- **Textures and materials:** BLP1 JPEG BGRA decoding, paletted textures and BLP2 handling; layer alpha, tint, FilterMode metadata, material priority and animated UV transforms. Source material indices stay associated with the original geosets.
- **Sequence isolation:** separate owned actions for armature, objects and shader node trees; local sequence bounds, global sequences, static defaults and non-looping clip handling.
- **PRE2 preview:** deterministic fixed-step camera-facing geometry with animated emission/speed/area, lifetime colors/alpha/size, atlas UV intervals, model-space behavior, visibility, head/tail and crossed Squirt events. Disabled native particle markers remain for compatibility. RIBB metadata is parsed but does not have full ribbon simulation.
- **One GLB exporter:** embedded textures, per-layer mesh primitives, model-owned animations and emitter markers with `wc3_*` extras. Preview meshes are excluded and particle updates are suspended during export.
- **Opt-in Standard preview (D):** original source materials and sRGB textures, without RGB-transfer nodes, image recoloring/baking or new preview-material copies.

## Use

### Import and animate

1. **File → Import → WarCraft 3 (.mdx, .mdl)**. Format is detected from file contents.
2. Select the texture search directory containing the model's resources. Missing resources cannot be reconstructed by the addon; supply your own legally obtained files.
3. Select the imported armature, press `N`, and open **WarCraft 3**.
4. Choose a sequence, then use **Play Animation**. **Convert Particles** requires the source model cache from the current import; after reopening a `.blend`, reimport into a new scene if rebuilding is needed.

### Standard color preview (D)

Use a **dedicated WC3 scene**: color management affects the whole scene.

- Press **WC3 Standard Preview (D)** in the WarCraft 3 sidebar.
- Applies `Standard`, look `None`, exposure `0`, gamma `1`, curve mapping off.
- Press **Restore Blender Colors** to restore the display settings saved on first enable.
- Enabling is explicit; loading/registering the addon does not migrate old scenes automatically.
- Older Raw-preview material slots are returned to their source material when that scene is toggled; legacy datablocks are not purged. Objects linked to multiple scenes are rejected before mutation.

### Export GLB

Use **Export GLB for Game Engines** in the sidebar or **File → Export → WarCraft 3 (.glb)**. Standard glTF cannot express additive framebuffer blending, so additive layers use emissive alpha-blend approximations; engines can read `extras.wc3_blend`. PRE2 markers carry parameters, not a portable particle simulation. Exact material animation parity is not guaranteed.

`tools/wc3_glb_viewer/` contains an optional Godot 4 viewer. Copy that folder into a Godot project and run `viewer.tscn`; open a GLB using `O`, change animations with arrows, pause with Space, and reframe with `F`. It is not part of the addon ZIP and does not provide a WC3 runtime.

## Important limits and data safety

**Save a separate `.blend` copy before importing, reimporting or exporting.**

- Import still runs the existing tagged-action cleanup. It can remove addon-created actions with missing owners or zero users; this release does not guarantee preservation of every orphan action. A live investigation observed a reduction in action count; only four backed-up shader-action datablocks were recovered, not a complete preimport inventory or their old bindings.
- Export restores temporary material/mesh swaps in its established cleanup path, including the legacy OBJECT-override case fixed here. Preparation exceptions are not fully transactional, and export can alter selection, parenting, extras and `#UNANIMATED` actions. Do not treat it as a universally non-destructive operation.
- `#UNANIMATED` shader channels may retain the previous clip; duplicate sequence display names can select the first matching shader/particle interval. Prefer uniquely named authored sequences.
- Layer blending/depth/culling, additive/modulate passes, lighting, cubic/tangent interpolation, KMTF image-index animation and Reforged HD rendering are not exact WC3 equivalents.
- Particle RNG/prewarming and the 4,096-live-particle cap are preview conventions. They do not prove WC3 timing/visual equivalence.

See [release notes](docs/releases/v1.10.0.md) and [verification guide](docs/verification/README.md) for scope and reproducible checks. Historical engineering reports describe their original intermediate snapshots, not additional release guarantees.

## Development and verification

```bash
python tools/run_tests.py --blender "/path/to/blender" --suite synthetic
python tools/run_tests.py --blender "/path/to/blender" --suite full --work-dir "/path/to/Work" --resource-dir "/path/to/extracted/resources"
python tools/build_release.py
```

The runner launches fresh factory-startup background Blender processes, records command paths and source hashes, and reports unavailable external fixtures separately. Full fixture coverage requires the private model corpus; game assets are not distributed. Build output goes to ignored `dist/` and contains only the addon package plus its license notice.

## Tiếng Việt

### Cài đặt và sử dụng

- Tải **`io_scene_warcraft_3.zip`** ở [Release mới nhất](https://github.com/Mods-Pro/Blender-Wacraft-3/releases/latest), cài qua **Preferences → Add-ons → Install from Disk…**, rồi bật addon. Không dùng ZIP source tự sinh của GitHub để cài addon.
- Import `.mdx` / `.mdl` qua **File → Import → WarCraft 3**; chọn thư mục texture của bạn.
- Chọn Armature, mở sidebar `N` → **WarCraft 3**, chọn sequence và phát animation.
- Hướng D: dùng **scene WC3 riêng**, bấm **WC3 Standard Preview (D)**. Preset giữ material/texture nguồn sRGB; chỉ đổi display sang Standard. **Restore Blender Colors** phục hồi thiết lập đã lưu. Không recolor, bake ảnh, đổi colorspace hay chèn RGB transfer.
- Export duy nhất một `.glb` chuẩn qua **Export GLB for Game Engines**. Engine cần tự đọc `wc3_*` extras nếu muốn khôi phục additive/particle chính xác hơn.

### Phạm vi v1.10.0

Sửa lấy mẫu sequence, cách ly action vật liệu, UV rotation và alpha mặc định, thứ tự material/geoset, giải mã BLP JPEG, preview PRE2 liên tục và Squirt qua các key bị vượt giữa hai bước. Bổ sung D opt-in có thể tắt/khôi phục, sửa export multilayer có OBJECT material override, và giữ các test hồi quy trong source.

**Luôn lưu bản `.blend` riêng trước import/export.** Cleanup action cũ vẫn tồn tại; không cam kết giữ mọi action mồ côi. Export chưa hoàn toàn transactional. `#UNANIMATED`, tên sequence trùng, Reforged HD, cubic/tangent và KMTF còn giới hạn như phần tiếng Anh. D/particle/shader preview **không pixel-perfect với Warcraft III hoặc MPQMaster**. Bản này được kiểm thử trên Blender **5.2.2 LTS**, không tái xác nhận toàn bộ các phiên bản 4.2+.

## License and credits

The repository [LICENSE](LICENSE) is BSD-2-Clause; original author credits and notices are retained. The historical Blender extension manifest declares GPL-2.0-or-later; this pre-existing metadata inconsistency is retained rather than silently relicensing the project. This release ZIP is provided as a legacy addon installation, not a claim of Blender Extensions platform approval. Review the notices before redistribution.

Original contributors: Pavel_Blend, Torenjk, Nekuromu and nphucduc203. Warcraft III assets belong to their respective owners and are not included.
