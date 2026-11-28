import tempfile
import unittest
from pathlib import Path

from underwater_scene.asset_resolver import resolve_unknown_term
from underwater_scene.llm_scene_planner import validate_and_normalize_spec
from underwater_scene.text_to_scene import (
    compose_scene_from_layout,
    load_asset_registry,
    parse_scene_text,
    solve_layout,
    verify_generated_scene,
)


ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / 'assets/converted/polyhaven-pack-20261128-v1'


class UniversalAssetResolverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.registry = load_asset_registry(PACK_DIR)

    def test_abstract_concept_underwater_trash_expands_and_generates(self):
        spec = parse_scene_text('给我生成一些水下垃圾，散落在海底沙地上', seed=88, registry=self.registry)
        ids = {it['asset_id'] for it in spec['items']}
        self.assertTrue({'bleach_bottle', 'plastic_crate', 'wooden_barrel_weathered'} <= ids)

        layout = solve_layout(spec, self.registry)
        scene = compose_scene_from_layout(self.root / 'trash_scene', None, self.registry, layout)
        report = verify_generated_scene(scene, layout)
        self.assertEqual(report['cpu_composition'], 'passed')
        self.assertTrue(report['reachability']['reachable'])

    def test_completely_absent_objects_fall_back_to_procedural_proxy(self):
        # None of 轮胎 (tire), 水雷 (sea mine), 黑匣子 (black box) exist in local Poly Haven pack!
        prompt = '左侧有两个轮胎和一颗水雷，远处放置一个目标黑匣子。'
        spec = parse_scene_text(prompt, seed=99, registry=self.registry)
        ids = [it['asset_id'] for it in spec['items']]
        self.assertTrue(all(aid.startswith('proxy_') for aid in ids))

        layout = solve_layout(spec, self.registry)
        scene = compose_scene_from_layout(self.root / 'oov_scene', None, self.registry, layout)
        report = verify_generated_scene(scene, layout)
        self.assertEqual(report['cpu_composition'], 'passed')
        self.assertEqual(report['placed_asset_count'], 4)  # 2 tires + 1 mine + 1 black box
        self.assertTrue(report['reachability']['reachable'])

    def test_llm_unknown_asset_auto_resolves_via_tier3_proxy(self):
        raw = {
            'seabed': {'width_m': 14.0, 'depth_m': 12.0, 'terrain_mode': 'flat'},
            'water_preset': 'coastal',
            'items': [
                {'asset_id': 'sunken_submarine_hatch', 'count': 1, 'zone': 'left', 'pattern': 'single', 'role': 'structure'},
                {'asset_id': 'acoustic_transponder', 'count': 1, 'zone': 'far', 'pattern': 'single', 'role': 'target'},
            ],
        }
        spec = validate_and_normalize_spec(raw, 'sunken hatch and transponder', self.registry, seed=55)
        ids = [it['asset_id'] for it in spec['items']]
        self.assertEqual(ids, ['proxy_sunken_submarine_hatch', 'proxy_acoustic_transponder'])


if __name__ == '__main__':
    unittest.main()
