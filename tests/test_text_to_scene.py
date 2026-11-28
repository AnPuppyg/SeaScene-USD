import math
import tempfile
import unittest
from pathlib import Path

from pxr import Usd, UsdGeom, UsdPhysics

from underwater_scene.text_to_scene import (
    compose_scene_from_layout,
    load_asset_registry,
    parse_scene_text,
    solve_layout,
    verify_generated_scene,
)


ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / 'assets/converted/polyhaven-pack-20261128-v1'


class TextToSceneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.registry = load_asset_registry(PACK_DIR)
        self.robot = self.root / 'robot.usda'
        stage = Usd.Stage.CreateNew(str(self.robot))
        UsdGeom.SetStageMetersPerUnit(stage, 1)
        UsdGeom.SetStageUpAxis(stage, 'Z')
        stage.SetDefaultPrim(UsdGeom.Xform.Define(stage, '/World').GetPrim())
        UsdGeom.Xform.Define(stage, '/World/base_link')
        stage.GetRootLayer().Save()

    def test_chinese_prompt_parse_and_end_to_end_usd(self):
        prompt = '一个14x12米海底沙地场景，左侧有一片礁石和一条海底管线，右侧有两个木桶和一个木箱，中间有一个穿行门架，门架后方放置一个目标塑料瓶。'
        spec = parse_scene_text(prompt, seed=101)
        asset_ids = [it['asset_id'] for it in spec['items']]
        self.assertIn('rock_outcrop_coastal', asset_ids)
        self.assertIn('pipeline_chain', asset_ids)
        self.assertIn('portal_frame', asset_ids)
        self.assertIn('bleach_bottle', asset_ids)
        layout = solve_layout(spec, self.registry)
        self.assertTrue(layout['reachability']['reachable'])
        scene = compose_scene_from_layout(self.root / 'scene1', self.robot, self.registry, layout)
        report = verify_generated_scene(scene, layout)
        self.assertEqual(report['cpu_composition'], 'passed')
        self.assertAlmostEqual(report['portal_opening_m'], 1.8, places=3)

    def test_g1_structures_spatial_patterns_and_undulating_terrain(self):
        prompt = (
            '一个20x16米地形起伏海底场景，中央有一个水下涵洞，左侧有一个人工鱼礁，'
            '围绕人工鱼礁散落三个木桶，右侧有一个导管架和成排三个塑料箱，'
            '涵洞后方放置一个目标救生圈。'
        )
        spec = parse_scene_text(prompt, seed=303)
        self.assertEqual(spec['seabed']['terrain_mode'], 'undulating')
        ids = {it['asset_id'] for it in spec['items']}
        self.assertTrue({'g1_culvert', 'g1_artificial_reef', 'g1_jacket', 'wooden_barrel_intact', 'plastic_crate', 'lifebuoy'} <= ids)

        barrel_spec = next(it for it in spec['items'] if it['asset_id'] == 'wooden_barrel_intact')
        self.assertEqual(barrel_spec['pattern'], 'around')
        self.assertEqual(barrel_spec['anchor_asset_id'], 'g1_artificial_reef')
        self.assertEqual(barrel_spec['count'], 3)

        crate_spec = next(it for it in spec['items'] if it['asset_id'] == 'plastic_crate')
        self.assertEqual(crate_spec['pattern'], 'in_row')
        self.assertEqual(crate_spec['count'], 3)

        layout = solve_layout(spec, self.registry)
        self.assertEqual(len(layout['g1_placements']), 3)
        # Verify the 3 in_row crates share the same Y coordinate
        crates = [p for p in layout['placements'] if p['asset_id'] == 'plastic_crate']
        self.assertEqual(len(crates), 3)
        self.assertAlmostEqual(crates[0]['position'][1], crates[1]['position'][1], places=3)
        self.assertAlmostEqual(crates[1]['position'][1], crates[2]['position'][1], places=3)

        # Verify the 3 barrels are actually arranged around the artificial reef
        reef = next(g for g in layout['g1_placements'] if g['asset_id'] == 'g1_artificial_reef')
        barrels = [p for p in layout['placements'] if p['asset_id'] == 'wooden_barrel_intact']
        for b in barrels:
            dist = math.hypot(b['position'][0] - reef['position'][0], b['position'][1] - reef['position'][1])
            self.assertGreater(dist, 1.5)
            self.assertLess(dist, 4.5)

        scene = compose_scene_from_layout(self.root / 'scene_g1', self.robot, self.registry, layout)
        report = verify_generated_scene(scene, layout)
        self.assertEqual(report['cpu_composition'], 'passed')
        self.assertEqual(report['terrain_mode'], 'undulating')
        self.assertEqual(report['g1_assembly_count'], 3)
        self.assertGreater(report['g1_member_count'], 30)
        self.assertTrue(report['reachability']['reachable'])

        # Confirm undulating seabed has mesh collision enabled
        stage = Usd.Stage.Open(str(scene))
        seabed = stage.GetPrimAtPath('/World/Seabed/SurfaceVisual')
        self.assertTrue(seabed.HasAPI(UsdPhysics.MeshCollisionAPI))

    def test_suspended_lines_and_scattered_pattern(self):
        prompt = '一个18x14米起伏沙地场景，中间有悬挂绳索，左侧散落三个旧木桶，远处有一个目标宝箱。'
        spec = parse_scene_text(prompt, seed=404)
        layout = solve_layout(spec, self.registry)
        self.assertEqual(layout['g1_placements'][0]['asset_id'], 'g1_suspended_lines')
        scene = compose_scene_from_layout(self.root / 'scene_lines', self.robot, self.registry, layout)
        report = verify_generated_scene(scene, layout)
        self.assertEqual(report['cpu_composition'], 'passed')
        self.assertTrue(report['reachability']['reachable'])

    def test_reject_empty_or_unknown_prompt(self):
        with self.assertRaises(ValueError):
            parse_scene_text('   ')
        with self.assertRaises(ValueError):
            parse_scene_text('这里没有任何水下物体关键词')


if __name__ == '__main__':
    unittest.main()
