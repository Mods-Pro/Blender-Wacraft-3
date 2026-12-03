"""Registered color profile operator is explicit, undoable and reversible."""
import os,sys,unittest
from pathlib import Path
import bpy
ROOT=Path(os.environ.get('WC3_ADDON_ROOT',Path(__file__).resolve().parents[1]));sys.path.insert(0,str(ROOT))
import io_scene_warcraft_3 as addon
from io_scene_warcraft_3 import classes,importer

class ColorOperatorTests(unittest.TestCase):
 def test_register_toggle_restore_unregister(self):
  addon.register()
  try:
   self.assertTrue(hasattr(bpy.types,'WARCRAFT_3_OT_color_preview'),'color preview is not registered')
   bpy.ops.mesh.primitive_plane_add();obj=bpy.context.object
   source=classes.WarCraft3Material();layer=classes.WarCraft3Layer();layer.filter_mode=0;layer.shading_flags=1;source.layers=[layer]
   img=bpy.data.images.new('ColorOperatorImage',2,2);obj.data.materials.append(importer.create_warcraft3_material(source,0,[img]))
   s=bpy.context.scene;before=(s.view_settings.view_transform,s.view_settings.exposure)
   self.assertIn('Standard',bpy.types.WARCRAFT_3_OT_color_preview.bl_label)
   self.assertEqual(bpy.ops.warcraft_3.color_preview(enabled=True),{'FINISHED'})
   self.assertEqual(s.view_settings.view_transform,'Standard');self.assertTrue(s.get('wc3_color_preview'))
   self.assertEqual(bpy.ops.warcraft_3.color_preview(enabled=False),{'FINISHED'})
   self.assertEqual((s.view_settings.view_transform,s.view_settings.exposure),before)
  finally:addon.unregister()
  self.assertFalse(hasattr(bpy.types,'WARCRAFT_3_OT_color_preview'))

if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ColorOperatorTests))
 if not result.wasSuccessful():raise SystemExit(1)
