import tempfile
import unittest
from pathlib import Path

import numpy as np
from pxr import Usd, UsdGeom, UsdPhysics

from underwater_scene.acoustic_mesh import decimate_mesh_voxel, write_acoustic_mesh
from underwater_scene.text_to_scene import (
    compose_scene_from_layout,
    load_asset_registry,
    parse_scene_text,
    solve_layout,
    verify_generated_scene,
)


ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / 'assets/converted/polyhaven-pack-20261128-v1'


class SeniorUpgradesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.registry = load_asset_registry(PACK_DIR)

    def test_voxel_decimation_reduces_heavy_mesh_cleanly(self):
        # Build a 120x120 undulating grid (~28,800 triangles) and decimate to ~4,000 triangles
        nx, ny = 121, 121
        xs = np.linspace(-2.0, 2.0, nx)
        ys = np.linspace(-2.0, 2.0, ny)
        XX, YY = np.meshgrid(xs, ys)
        ZZ = 0.25 * np.sin(2.5 * XX) * np.cos(2.5 * YY)
        pts = np.stack([XX, YY, ZZ], axis=-1).reshape(-1, 3)
        tris = []
        for iy in range(ny - 1):
            for ix in range(nx - 1):
                v0 = iy * nx + ix
                tris.append([v0, v0 + 1, v0 + nx + 1])
                tris.append([v0, v0 + nx + 1, v0 + nx])
        tris = np.asarray(tris, dtype=np.int32)
        self.assertEqual(len(tris), 28800)

        d_pts, d_tris = decimate_mesh_voxel(pts, tris, target_triangles=4000, max_triangles=6000)
        self.assertLess(len(d_tris), 7000)
        self.assertGreater(len(d_tris), 1500)

        stage = Usd.Stage.CreateNew(str(self.root / 'dual.usda'))
        UsdGeom.Xform.Define(stage, '/Asset')
        cnt = write_acoustic_mesh(stage, d_pts, d_tris, reflectivity=0.78)
        stage.GetRootLayer().Save()
        self.assertEqual(cnt, len(d_tris))
        mesh_prim = stage.GetPrimAtPath('/Asset/Acoustic/AcousticMesh')
        self.assertEqual(UsdGeom.Imageable(mesh_prim).GetPurposeAttr().Get(), UsdGeom.Tokens.proxy)

    def test_underwater_cave_and_dynamic_target(self):
        prompt = '一个20x14米起伏沙地场景，中央有一个水下洞穴，左侧有两个旧木桶，洞穴后方放置一个目标救生圈。'
        spec = parse_scene_text(prompt, seed=701, registry=self.registry)
        layout = solve_layout(spec, self.registry)
        self.assertEqual(layout['g1_placements'][0]['asset_id'], 'g1_underwater_cave')
        self.assertTrue(layout['reachability']['reachable'])

        scene = compose_scene_from_layout(self.root / 'cave_scene', None, self.registry, layout, dynamic_target=True)
        report = verify_generated_scene(scene, layout)
        self.assertEqual(report['cpu_composition'], 'passed')

        stage = Usd.Stage.Open(str(scene))
        cave_mesh = stage.GetPrimAtPath('/World/Structures/g1_underwater_cave_01/CaveRockArch')
        self.assertTrue(cave_mesh.IsA(UsdGeom.Mesh))
        self.assertTrue(cave_mesh.HasAPI(UsdPhysics.MeshCollisionAPI))
        self.assertGreater(len(UsdGeom.Mesh(cave_mesh).GetFaceVertexCountsAttr().Get()), 3000)

        tgt = stage.GetPrimAtPath('/World/Targets/Target001')
        self.assertTrue(tgt.HasAPI(UsdPhysics.RigidBodyAPI))
        self.assertTrue(tgt.HasAPI(UsdPhysics.MassAPI))

    def test_dam_sluice_piles_template(self):
        prompt = '一个20x16米起伏沙地场景，中央有一座大坝水闸，左侧有一条海底管线，水闸后方放置一个目标塑料瓶。'
        spec = parse_scene_text(prompt, seed=702, registry=self.registry)
        layout = solve_layout(spec, self.registry)
        self.assertEqual(layout['g1_placements'][0]['asset_id'], 'g1_dam_sluice')
        self.assertTrue(layout['reachability']['reachable'])

        scene = compose_scene_from_layout(self.root / 'dam_scene', None, self.registry, layout, dynamic_target=False)
        report = verify_generated_scene(scene, layout)
        self.assertEqual(report['cpu_composition'], 'passed')
        self.assertEqual(report['g1_member_count'], 7)  # 2 walls + 1 lintel + 4 piles
        self.assertTrue(report['clearance_3d']['passed'])
        stage = Usd.Stage.Open(str(scene))
        dam_root = stage.GetPrimAtPath('/World/Structures/g1_dam_sluice_01')
        self.assertGreater(dam_root.GetAttribute('asset:triangleCount').Get(), 1000)
        wall_prim = stage.GetPrimAtPath('/World/Structures/g1_dam_sluice_01/dam_wall_left')
        self.assertTrue(wall_prim.IsA(UsdGeom.Mesh))
        self.assertTrue(wall_prim.HasAPI(UsdPhysics.MeshCollisionAPI))


if __name__ == '__main__':
    unittest.main()
