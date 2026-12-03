"""Host-side release-tool checks; independent of Blender and private game assets."""
import importlib.util
from pathlib import Path
import tempfile
import contextlib
import io
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]


def load(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'tools'/f'{name}.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


class ReleaseToolTests(unittest.TestCase):
    def test_full_manifest_and_synthetic_subset(self):
        runner=load('run_tests')
        self.assertEqual(len(runner.TESTS),33)
        self.assertIn('test_standard_glb.py',runner.selected_tests('synthetic'))
        self.assertIn('test_standard_animation.py',runner.selected_tests('synthetic'))
        self.assertEqual(len(runner.TESTS),len(set(runner.TESTS)))
        self.assertIn('test_color_preview_legacy_export.py',runner.TESTS)
        self.assertNotIn('test_pipeline.py',runner.selected_tests('synthetic'))
        self.assertIn('test_squirt_events.py',runner.selected_tests('synthetic'))

    def test_missing_fixture_is_reported_not_silently_passed(self):
        runner=load('run_tests')
        with tempfile.TemporaryDirectory() as folder:
            missing=runner.missing_fixtures('test_color_preview_export.py',Path(folder),Path(folder))
            self.assertTrue(any('chibang2.mdx' in p for p in missing))
            self.assertTrue(any('Star8.blp' in p for p in missing))
            self.assertEqual(runner.missing_fixtures('test_squirt_events.py',Path(folder),Path(folder)),[])

    def test_lowercase_skip_and_strict_classification(self):
        runner=load('run_tests')
        output='skip  123.mdl not present\nPASS\n'
        self.assertEqual(runner.classify_result(0,output,False),'SKIP')
        self.assertEqual(runner.classify_result(0,output,True),'FAIL')
        self.assertEqual(runner.classify_result(0,'Ran 1 test\nOK\n',True),'PASS')
        self.assertEqual(runner.classify_result(1,'PASS',False),'FAIL')

    def test_mdl_external_fixture_and_synthetic_manifest(self):
        runner=load('run_tests')
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(runner.missing_fixtures('test_mdl_parser.py',Path(folder),Path(folder)),
                             [str(Path(folder)/'123.mdl')])
        self.assertIn('test_mdl_parser.py',runner.selected_tests('synthetic'))

    def test_build_exact_current_members_and_repeatable_bytes(self):
        builder=load('build_release')
        import zipfile
        with tempfile.TemporaryDirectory() as folder:
            output=Path(folder)
            with contextlib.redirect_stdout(io.StringIO()):
                archive=builder.build(output);first=archive.read_bytes()
                builder.build(output)
            self.assertEqual(first,archive.read_bytes())
            with zipfile.ZipFile(archive) as z:
                names=set(z.namelist())
                expected={f'io_scene_warcraft_3/{p.name}' for p in (ROOT/'io_scene_warcraft_3').glob('*.py')}
                expected|={'io_scene_warcraft_3/blender_manifest.toml','io_scene_warcraft_3/LICENSE'}
                self.assertEqual(names,expected)
                self.assertIn('io_scene_warcraft_3/particles.py',names)
                self.assertIn('io_scene_warcraft_3/color_preview.py',names)
                self.assertEqual(z.read('io_scene_warcraft_3/LICENSE'),(ROOT/'LICENSE').read_bytes())
                self.assertIsNone(z.testzip())

    def test_version_mismatch_fails(self):
        builder=load('build_release')
        with tempfile.TemporaryDirectory() as folder:
            package=Path(folder)
            (package/'__init__.py').write_text("bl_info={'version':(1,2,3)}\n")
            (package/'blender_manifest.toml').write_text('version = "9.9.9"\n')
            with self.assertRaisesRegex(ValueError,'versions do not agree'):
                builder.package_version(package)


if __name__=='__main__':
    unittest.main()
