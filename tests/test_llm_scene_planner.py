import json
import tempfile
import unittest
from pathlib import Path

from pxr import Usd, UsdGeom

from underwater_scene.llm_scene_planner import (
    build_system_prompt,
    extract_json_object,
    plan_scene_with_llm,
    validate_and_normalize_spec,
)
from underwater_scene.text_to_scene import (
    compose_scene_from_layout,
    load_asset_registry,
    solve_layout,
    verify_generated_scene,
)


ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = ROOT / 'assets/converted/polyhaven-pack-20261128-v1'


class LLMScenePlannerTest(unittest.TestCase):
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

    def test_system_prompt_lists_polyhaven_and_g1_assets(self):
        prompt = build_system_prompt(self.registry)
        for token in ('g1_culvert', 'g1_artificial_reef', 'g1_jacket', 'g1_suspended_lines',
                      'pipeline_chain', 'portal_frame', 'wooden_barrel_intact', 'bleach_bottle'):
            self.assertIn(token, prompt)

    def test_extract_json_from_markdown_fence(self):
        fenced = '好的，这是为你设计的场景：\n```json\n{"water_preset": "turbid", "items": []}\n```\n祝实验顺利！'
        obj = extract_json_object(fenced)
        self.assertEqual(obj['water_preset'], 'turbid')

    def test_mock_llm_long_chinese_prompt_to_verified_usd(self):
        long_prompt = (
            '我想模拟一片浑浊海域的海洋工程巡检任务：海底有起伏的沙丘，中央有一座水下涵洞方便ROV穿行测试，'
            '左前方放一座人工鱼礁并在它周围散落三个木桶作为生态与杂物干扰，右前方立一座海洋平台导管架，'
            '旁边整齐排成一排三个塑料周转箱，最后在涵洞后方放一个救生圈作为搜寻目标。'
        )
        fake_llm_reply = '```json\n' + json.dumps({
            'seabed': {'width_m': 20.0, 'depth_m': 16.0, 'terrain_mode': 'undulating', 'amplitude_m': 0.35},
            'water_preset': 'turbid',
            'items': [
                {'asset_id': 'g1_culvert', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure', 'rationale': 'central swim-through tunnel'},
                {'asset_id': 'g1_artificial_reef', 'count': 1, 'zone': 'left', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure', 'rationale': 'left habitat reef'},
                {'asset_id': 'wooden_barrel_intact', 'count': 3, 'zone': 'left', 'pattern': 'around', 'anchor_asset_id': 'g1_artificial_reef', 'role': 'structure', 'rationale': 'barrels around reef'},
                {'asset_id': 'g1_jacket', 'count': 1, 'zone': 'right', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure', 'rationale': 'offshore jacket'},
                {'asset_id': 'plastic_crate', 'count': 3, 'zone': 'right', 'pattern': 'in_row', 'anchor_asset_id': None, 'role': 'structure', 'rationale': 'aligned crates'},
                {'asset_id': 'lifebuoy', 'count': 1, 'zone': 'behind_portal', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target', 'rationale': 'rescue target behind culvert'},
            ],
        }, ensure_ascii=False) + '\n```'

        def mock_caller(sys_p, user_p, cfg, timeout_s=45):
            self.assertIn('g1_culvert', sys_p)
            self.assertEqual(user_p, long_prompt)
            return fake_llm_reply

        spec = plan_scene_with_llm(
            long_prompt,
            self.registry,
            seed=505,
            mode='llm',
            base_url='http://localhost:11434/v1',
            model='qwen2.5:7b',
            caller=mock_caller,
        )
        self.assertEqual(spec['planner_meta']['mode'], 'llm')
        self.assertEqual(spec['water_preset'], 'turbid')
        self.assertEqual(spec['seabed']['terrain_mode'], 'undulating')

        layout = solve_layout(spec, self.registry)
        scene = compose_scene_from_layout(self.root / 'llm_scene', self.robot, self.registry, layout)
        report = verify_generated_scene(scene, layout)
        self.assertEqual(report['cpu_composition'], 'passed')
        self.assertEqual(report['g1_assembly_count'], 3)
        self.assertTrue(report['reachability']['reachable'])

    def test_semantic_paraphrase_and_auto_fallback(self):
        # Even if LLM paraphrases an asset_id like "救生圈" instead of "lifebuoy", normalizer resolves it cleanly
        raw = {
            'seabed': {'width_m': 99.0, 'depth_m': 5.0, 'terrain_mode': 'flat'},
            'water_preset': 'clear',
            'items': [
                {'asset_id': '木桶', 'count': 2, 'zone': 'left', 'pattern': 'scattered', 'role': 'structure'},
                {'asset_id': '救生圈', 'count': 1, 'zone': 'far', 'pattern': 'single', 'role': 'target'},
            ],
        }
        spec = validate_and_normalize_spec(raw, 'test', self.registry, seed=11)
        self.assertEqual(spec['seabed']['width_m'], 32.0)  # clamped
        self.assertEqual(spec['seabed']['depth_m'], 10.0)  # clamped
        self.assertEqual([it['asset_id'] for it in spec['items']], ['wooden_barrel_intact', 'lifebuoy'])

        # Auto mode with failing caller gracefully falls back to rule parser
        def failing_caller(*args, **kwargs):
            raise ConnectionError('offline')

        fallback_spec = plan_scene_with_llm(
            '左侧有两个木桶，远处有一个目标救生圈',
            self.registry,
            seed=12,
            mode='auto',
            base_url='http://localhost:11434/v1',
            caller=failing_caller,
        )
        self.assertEqual(fallback_spec['planner_meta']['mode'], 'rule_fallback')


if __name__ == '__main__':
    unittest.main()
