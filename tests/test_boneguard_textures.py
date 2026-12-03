"""End-to-end BoneGuard texture-reference and material-binding regression.

Run with Blender 5.2:
  blender --background --factory-startup --python-exit-code 1 --python tests/test_boneguard_textures.py
Set WC3_WORK_DIR to use a fixture folder other than the local Work corpus.
"""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes, importer, parser

WORK = Path(os.environ.get('WC3_WORK_DIR', r'D:\Program Files\war3edit\Work'))
MDX = WORK/'boneguard.mdx'
EXPECTED_TEXTURES = (
    'BoneGuard.BLP',
    'BoneGuardGlow.BLP',
    r'ReplaceableTextures\TeamGlow\TeamGlow08.blp',
    'FrozenFire.blp',
    'RingSmoke.blp',
)


class BoneGuardTextureTests(unittest.TestCase):
    def test_all_referenced_blps_load_and_bind_to_the_authored_layers(self):
        self.assertTrue(MDX.is_file(), f'BoneGuard fixture not found: {MDX}')
        props = classes.MDXImportProperties()
        props.mdx_file_path = str(MDX)
        # Match the import operator default: blank custom search directory.
        # The MDX directory itself must resolve the authored relative path.
        props.texture_search_dir = ''
        props.import_particles = False
        props.calculate_frame_time()

        with patch.object(parser.importer, 'load_warcraft_3_model',
                          side_effect=lambda model, _props: model):
            model = parser.load_mdx(props)

        self.assertEqual([tex.image_file_name for tex in model.textures],
                         list(EXPECTED_TEXTURES))
        resolved = [importer.find_texture_file(tex.image_file_name, str(MDX), props)
                    for tex in model.textures]
        for ref, path in zip(EXPECTED_TEXTURES, resolved):
            self.assertIsNotNone(path, f'unresolved MDX texture: {ref}')
            self.assertTrue(Path(path).is_file(), f'resolved path is absent: {path}')
        self.assertEqual(Path(resolved[2]).resolve(),
                         (WORK/'ReplaceableTextures'/'TeamGlow'/'TeamGlow08.blp').resolve())

        self.assertEqual([[layer.texture_id for layer in mat.layers]
                          for mat in model.materials], [[0, 1], [2]])
        armature = importer.load_warcraft_3_model(model, props)
        self.assertIsNotNone(armature)
        self.assertEqual(len(model.bpy_images), len(EXPECTED_TEXTURES))
        self.assertTrue(all('_placeholder' not in image.name.lower()
                            for image in model.bpy_images),
                        [image.name for image in model.bpy_images])
        self.assertEqual([tuple(image.size) for image in model.bpy_images],
                         [(512, 512), (512, 512), (32, 32), (256, 256), (256, 256)])

        material_image_names = [
            [node.image.name for node in material.node_tree.nodes
             if node.type == 'TEX_IMAGE' and node.image is not None]
            for material in model.bpy_materials
        ]
        self.assertEqual(material_image_names,
                         [[model.bpy_images[0].name, model.bpy_images[1].name],
                          [model.bpy_images[2].name]])
        self.assertTrue(all(image.packed_file is not None for image in model.bpy_images))


if __name__ == '__main__':
    addon.register()
    unittest.main(argv=[sys.argv[0]], verbosity=2)
