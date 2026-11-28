import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from pxr import Gf, Usd, UsdGeom, UsdPhysics

from underwater_scene.text_to_scene import (
    compose_scene_from_layout,
    load_asset_registry,
    parse_scene_text,
    solve_layout,
)


ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / 'assets/converted/polyhaven-pack-20261128-v1'


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PORTABLE = _load_script('export_portable_bundle')
INGEST = _load_script('ingest_asset')


class P0PortabilityAndIngestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_robot_free_environment_and_portable_bundle_relocation(self):
        registry = load_asset_registry(PACK_DIR)
        spec = parse_scene_text('左侧有一个木桶，右侧有一个塑料箱，远处有一个目标救生圈', seed=77)
        layout = solve_layout(spec, registry)

        # Build with robot_asset=None (portable lab mode!)
        scene_dir = self.root / 'raw_scene'
        compose_scene_from_layout(scene_dir, None, registry, layout)
        env_only = scene_dir / 'environment_only.usda'
        self.assertTrue(env_only.is_file())

        # Export self-contained portable bundle
        bundle_dir = self.root / 'portable_bundle'
        manifest = PORTABLE.export_portable_bundle(env_only, bundle_dir)
        self.assertEqual(manifest['status'], 'portable_bundle_verified')
        self.assertEqual(manifest['known_runtime_mdl_gaps'], [])

        # Simulate copying the bundle to another machine (different path) and deleting original raw_scene!
        shutil.rmtree(scene_dir)
        moved_dir = self.root / 'other_lab_pc' / 'scene_bundle'
        shutil.copytree(bundle_dir, moved_dir)
        shutil.rmtree(bundle_dir)

        reopened = Usd.Stage.Open(str(moved_dir / 'environment_only.usda'))
        self.assertIsNotNone(reopened)
        for prim in Usd.PrimRange.Stage(reopened, Usd.TraverseInstanceProxies()):
            self.assertFalse(prim.GetPrimIndex().localErrors)

    def test_generic_usd_ingestor_y_up_cm_to_z_up_m(self):
        # Create an external Y-up centimeter USD asset (like a Blender/Maya export)
        ext_usd = self.root / 'external_cone.usda'
        st = Usd.Stage.CreateNew(str(ext_usd))
        UsdGeom.SetStageUpAxis(st, 'Y')
        UsdGeom.SetStageMetersPerUnit(st, 0.01)  # centimeters!
        root = UsdGeom.Xform.Define(st, '/Prop')
        st.SetDefaultPrim(root.GetPrim())
        cube = UsdGeom.Cube.Define(st, '/Prop/Body')
        cube.CreateSizeAttr(100.0)  # 100 cm = 1.0 m
        cube.AddTranslateOp().Set(Gf.Vec3d(50.0, 200.0, 0.0))  # offset in Y-up cm
        st.GetRootLayer().Save()

        pack = self.root / 'custom_pack'
        pack.mkdir()
        entry = INGEST.ingest_usd_asset(
            ext_usd,
            'lab_sonar_beacon',
            pack,
            tags_zh=['声呐信标'],
            tags_en=['sonar_beacon'],
            reflectivity=0.92,
        )
        cat_path = INGEST.register_in_catalog(pack, entry)
        self.assertTrue(cat_path.is_file())
        self.assertAlmostEqual(entry['size_m'][2], 1.0, places=4)
        self.assertAlmostEqual(entry['bounds_m'][0][2], 0.0, places=4)
        self.assertAlmostEqual(entry['acoustic_reflectivity'], 0.92, places=4)

        reopened = Usd.Stage.Open(entry['usd_path'])
        coll = reopened.GetPrimAtPath('/Asset/Collision')
        self.assertTrue(coll.HasAPI(UsdPhysics.CollisionAPI))
        self.assertTrue(UsdPhysics.CollisionAPI(coll).GetCollisionEnabledAttr().Get())


if __name__ == '__main__':
    unittest.main()
