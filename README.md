# BlenderMDX — Warcraft III Importer & Standard GLB Exporter

[![Blender 4.2+](https://img.shields.io/badge/Blender-4.2%2B-orange.svg)](https://www.blender.org/)
[![License: BSD-2-Clause](https://img.shields.io/badge/License-BSD--2--Clause-green.svg)](LICENSE)
[![GitHub release](https://img.shields.io/github/v/release/Mods-Pro/Blender-Wacraft-3)](https://github.com/Mods-Pro/Blender-Wacraft-3/releases)

**English** | [Tiếng Việt](#tiếng-việt)

Import Warcraft III `.mdx` / `.mdl` models, `.blp` textures, animation sequences and PRE2 previews into Blender. **v1.11.0** changes export to **one self-contained, standard glTF 2.0 `.glb`**: supported mesh geometry, rig/skin, embedded textures, static materials and skeletal clips. No WC3 runtime or consumer-specific adapter is required to read the standard asset; unsupported WC3 rendering features are omitted, not reconstructed.

The addon targets Blender 4.2+, but this release was tested **only on Blender 5.2.2 LTS, build `d13f752e3b9c`**. Blender 4.2 was not retested. Neither viewport preview nor export establishes native Warcraft III visual parity.

## Install

1. Download **`io_scene_warcraft_3.zip`** from the [latest release](https://github.com/Mods-Pro/Blender-Wacraft-3/releases/latest) or the [v1.11.0 release](https://github.com/Mods-Pro/Blender-Wacraft-3/releases/tag/v1.11.0). Do not install GitHub's automatic source-code ZIP as the addon.
2. In Blender, open **Edit → Preferences → Add-ons → Install from Disk…**.
3. Select the ZIP and enable **WarCraft 3 .mdx Importer & Game Engine .glb Exporter**.
4. Restart Blender after replacing an older version. Save a separate `.blend` backup before updating or importing/exporting.

For manual installation, copy only `io_scene_warcraft_3/` into:

```text
%APPDATA%\Blender Foundation\Blender\<version>\scripts\addons\
```

[Source repository](https://github.com/Mods-Pro/Blender-Wacraft-3). No game models, extracted resources, private screenshots, credentials or automatic pip installers are bundled. BLP decoding uses the existing Pillow dependency, with optional NumPy acceleration; no new runtime dependencies are introduced. Custom Blender distributions may need these existing libraries available in their Python environment.

## Import and preview

- **File → Import → WarCraft 3 (.mdx, .mdl)**; format is detected from contents. Choose your own legally obtained texture resources.
- Select the imported armature, open sidebar `N` → **WarCraft 3**, choose a sequence and use **Play Animation**.
- Geometry, UVs, bones/helpers, attachments, events, collision metadata, cameras/lights, layered materials and PRE2 preview remain import/preview features. Internal `wc3_*` properties still support those features; they are not exported as GLB metadata.
- Classic and partial Reforged layouts (MDX 800/900/1000) are parsed. Full Reforged HD skinning, tangents and shader parity are not implemented. RIBB metadata is not a full ribbon simulation.
- **Convert Particles** needs the current import's source-model cache. After reopening a `.blend`, reimport into a new scene if rebuilding is needed.

### Standard color preview (D)

Use a **dedicated WC3 scene** because display settings affect the whole scene. **WC3 Standard Preview (D)** uses original source materials and sRGB textures, with `Standard`, look `None`, exposure `0`, gamma `1` and curve mapping off. It does not recolor/bake images, change their colorspace or insert RGB-transfer nodes. **Restore Blender Colors** restores the settings saved on first enable. Registration/loading does not enable or migrate this preview automatically. Legacy Raw-preview slots return to source materials when toggled, without purging legacy datablocks; objects linked to multiple scenes are rejected before mutation.

## Export: one standard GLB

Use **Export GLB for Game Engines** in the sidebar or **File → Export → WarCraft 3 (.glb)**.

| WC3 layer FilterMode | v1.11.0 standard output |
|---|---|
| 0 | `OPAQUE` (standard opaque alpha semantics) |
| 1 | `MASK`, cutoff **75/255** |
| 2 | `BLEND` |
| 3–6 | **Omitted**: additive/modulate framebuffer operations have no supported standard equivalent; no fake alpha-blend fallback |

- Supported layers retain static texture/UV-set selection, current object tint, culling/two-sided state and unlit behavior (`KHR_materials_unlit` where applicable). MASK/BLEND alpha uses the **stored layer default × current object alpha**, including exact zero, multiplied by texture alpha. It is not a bake of the currently animated shader layer alpha. Unrelated ordinary Blender PBR materials are not coerced into the WC3 material policy.
- Supported secondary layers can remain even when a base layer is unsupported. Unsupported-only faces/meshes are omitted. Outline shells are retained by default; meshes tagged with `wc3_max_alpha < 0.02` are excluded by default as hidden effects.
- Images are embedded. There are **no `extras` anywhere in GLB JSON**, effect/emitter marker nodes, custom WC3 payloads, sidecars or engine adapters. Only standard `KHR_*` extensions may be used; this is not a portable WC3 particle/runtime export.
- Skeletal sequences use temporary quaternion translation/rotation/scale Actions: four samples per frame plus authored times and exact clip endpoints, with collision-safe **0.02-frame thinning**. Exact endpoints take priority over authored keys, then grid samples. Very short clips need a float32-effective duration **above 0.02 frame**. Dense sampling increases file size and export time; curve conversion remains an approximation between samples.
- Bone constraints **including muted constraints**, bone drivers and owned multi-slot Actions are explicitly rejected for skeletal export rather than silently approximated. Old `.blend` Actions without exact-duration metadata use their actual Action range, not guessed padding removal; **reimport the MDX for exact source duration**.
- **Material, UV, color and visibility animation are not preserved.** PRE2/RIBB effects, additive/modulate rendering and native WC3 lighting/depth behavior are not reproduced.

## Data safety and known limits

**Save a separate `.blend` copy before importing, reimporting or exporting.**

- Import still runs the existing tagged-action cleanup. It can remove addon-created actions with missing owners or zero users; preservation of every orphan action is not guaranteed. A historical investigation recovered only four backed-up shader Actions, not a complete preimport inventory or their old bindings.
- Exercised export preparation, serializer and postprocess failure tests restore temporary mesh/material swaps and Actions, selection/active object, Action/slot, NLA, pose and frame state. This is **not a universal non-destructive guarantee**, nor a promise that writing/replacing the destination GLB is atomic. A failed export may leave an incomplete destination file.
- Import/preview limitations remain: `#UNANIMATED` shader channels may retain a previous clip; duplicate sequence display names can select the first matching shader/particle interval. Prefer unique authored names. Cubic/tangent conversion, KMTF image-index animation, particle RNG/prewarming and the 4,096-live-particle preview cap do not establish WC3 equivalence.

See [v1.11.0 release notes](docs/releases/v1.11.0.md) and the [verification guide](docs/verification/README.md). [v1.10.0 notes](docs/releases/v1.10.0.md) are historical, not the current GLB contract.

## Development and verified scope

```bash
python tools/run_tests.py --blender "/path/to/blender" --suite synthetic
python tools/run_tests.py --blender "/path/to/blender" --suite full --work-dir "/path/to/Work" --resource-dir "/path/to/resources" --require-fixtures
python tests/test_release_tools.py
python tools/build_release.py
```

Recorded stable-source gates: **33 PASS / 0 SKIP / 0 FAIL** full-suite scripts; **21 PASS / 0 SKIP / 0 FAIL** synthetic scripts. The two standard-export scripts include **14 material/GLB tests** and **11 animation tests**. Host release tools: **6 tests**; syntax compilation: **56 Python files**, plus Blender register/unregister. Private fixtures are not distributed; missing fixtures are SKIP unless `--require-fixtures` makes them fail. Independent raw-glTF and stock-Blender reimport checks cover three model outputs and selected pose samples, **not a fidelity percentage**. There was no full Khronos validation, downstream-engine compatibility matrix, or native WC3 parity test. Final package checksums belong to the built release assets, not these source-gate results.

## Tiếng Việt

### Cài đặt và sử dụng

- Tải **`io_scene_warcraft_3.zip`** ở [Release mới nhất](https://github.com/Mods-Pro/Blender-Wacraft-3/releases/latest) hoặc [v1.11.0](https://github.com/Mods-Pro/Blender-Wacraft-3/releases/tag/v1.11.0); cài qua **Preferences → Add-ons → Install from Disk…** rồi bật addon. Không dùng ZIP source tự sinh của GitHub để cài addon.
- Import `.mdx` / `.mdl` qua **File → Import → WarCraft 3**, chọn thư mục texture hợp pháp của bạn. Chọn Armature, mở `N` → **WarCraft 3** để chọn/phát sequence.
- Hướng D: dùng **scene WC3 riêng**, bấm **WC3 Standard Preview (D)**. Giữ material/texture nguồn sRGB, chỉ đổi thiết lập hiển thị; không recolor, bake ảnh hay đổi colorspace. **Restore Blender Colors** khôi phục thiết lập đã lưu.

### Phạm vi v1.11.0

Export **một GLB chuẩn, tự chứa** gồm mesh, rig/skin, texture nhúng, material tĩnh được hỗ trợ và clip xương. Mode **0 → OPAQUE**, **1 → MASK (75/255)**, **2 → BLEND**; mode **3–6 bị bỏ**, không giả lập additive bằng alpha. Giữ tint/UV-set/culling/unlit tĩnh; alpha MASK/BLEND bằng mặc định layer đã lưu nhân alpha hiện tại của object (kể cả 0), rồi nhân alpha texture. Không bake alpha layer đang chạy animation; không ép material PBR Blender thông thường sang policy WC3. GLB không chứa `extras`, marker hiệu ứng, payload WC3, sidecar hay adapter riêng cho engine. Thuộc tính `wc3_*` nội bộ vẫn dùng cho import/preview, không bị xóa khỏi scene.

Clip xương dùng Action quaternion TRS tạm, bốn mẫu/frame cộng key tác giả và hai đầu clip, lọc thời điểm quá gần theo khoảng **0,02 frame**. Clip quá ngắn ở độ chính xác float32 bị từ chối; lấy mẫu dày tốn thời gian/dung lượng và vẫn chỉ xấp xỉ giữa các mẫu. Constraint xương (kể cả muted), driver xương và Action nhiều slot thuộc model bị từ chối. `.blend` cũ thiếu metadata thời lượng dùng range thật của Action: **import lại MDX nếu cần thời lượng nguồn chính xác**. Không giữ animation material/UV/màu/visibility, PRE2/RIBB hay rendering WC3 gốc. Outline giữ mặc định; mesh hiệu ứng có `wc3_max_alpha < 0.02` bị loại mặc định.

**Luôn lưu bản `.blend` riêng trước import/export.** Cleanup action cũ vẫn có thể xóa action addon mồ côi. Các đường lỗi chuẩn bị/serialize/postprocess đã thử có khôi phục mesh/material/Action tạm và selection/slot/NLA/pose/frame, nhưng không cam kết an toàn cho mọi lỗi hoặc ghi file đích nguyên tử. Bản này chỉ kiểm thử Blender **5.2.2 LTS (`d13f752e3b9c`)**, không tái kiểm thử 4.2, không kiểm định Khronos đầy đủ, không có ma trận engine hay cam kết giống WC3 từng pixel. Gate full **33 PASS**, synthetic **21 PASS**, đều không SKIP/FAIL; xem [giới hạn và bằng chứng](docs/verification/README.md).

## License and credits

The repository [LICENSE](LICENSE) is **BSD-2-Clause**; original credits/notices are retained. The historical [extension manifest](io_scene_warcraft_3/blender_manifest.toml) declares **GPL-2.0-or-later**. This pre-existing inconsistency is unchanged, not a silent relicensing. The ZIP is a legacy-addon installation, not a claim of Blender Extensions platform approval. Review the notices before redistribution.

Original contributors: Pavel_Blend, Torenjk, Nekuromu and nphucduc203. Warcraft III assets belong to their respective owners and are not included.
