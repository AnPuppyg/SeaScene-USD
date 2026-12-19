"""Unit & REST API integration tests for Underwater USD Scene Studio and continuous environment parameters."""

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from pxr import Usd, UsdLux

from underwater_scene.studio_server import (
    DEFAULT_PACK_DIR,
    StudioHTTPServer,
    StudioService,
    build_template_spec,
    normalize_studio_spec,
)
from underwater_scene.underwater_environment import resolve_environment_params


class TestUnderwaterEnvironmentParams(unittest.TestCase):
    def test_turbidity_monotonic_optics_and_visibility(self):
        clear = resolve_environment_params('clear', {'turbidity': 0.05})
        mid = resolve_environment_params('coastal', {'turbidity': 0.50})
        murky = resolve_environment_params('turbid', {'turbidity': 0.95})

        self.assertLess(clear['atten_coeff'][0], mid['atten_coeff'][0])
        self.assertLess(mid['atten_coeff'][0], murky['atten_coeff'][0])
        self.assertGreater(clear['estimated_visibility_m'], mid['estimated_visibility_m'])
        self.assertGreater(mid['estimated_visibility_m'], murky['estimated_visibility_m'])

    def test_custom_lighting_and_ecology_overrides(self):
        env = resolve_environment_params('coastal', {
            'turbidity': 0.7,
            'sun_intensity': 4100.0,
            'dome_intensity': 950.0,
            'sun_elevation_deg': 35.0,
            'sun_azimuth_deg': 45.0,
            'water_tint': '#208090',
            'ecology_enabled': False,
            'ecology_density': 1.5,
        })
        self.assertEqual(env['sun_intensity'], 4100.0)
        self.assertEqual(env['dome_intensity'], 950.0)
        self.assertEqual(env['sun_elevation_deg'], 35.0)
        self.assertEqual(env['sun_azimuth_deg'], 45.0)
        self.assertFalse(env['ecology_enabled'])
        self.assertEqual(env['ecology_density'], 0.0)


class TestSceneStudioServerEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix='uw_studio_test_')
        cls.outputs_dir = Path(cls._tmp.name) / 'outputs'
        cls.service = StudioService(pack_dir=DEFAULT_PACK_DIR, outputs_dir=cls.outputs_dir)
        cls.server = StudioHTTPServer(('127.0.0.1', 0), cls.service)
        host, port = cls.server.server_address[:2]
        cls.base_url = f'http://{host}:{port}'
        cls._thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls._thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls._tmp.cleanup()

    def _request(self, method, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=30) as resp:
            ctype = resp.headers.get('Content-Type', '')
            raw = resp.read()
            if 'application/json' in ctype:
                return resp.status, json.loads(raw.decode('utf-8'))
            return resp.status, raw

    def test_01_ui_and_meta_endpoints(self):
        status, html = self._request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn('水下场景生成器'.encode('utf-8'), html)

        status, meta = self._request('GET', '/api/meta')
        self.assertEqual(status, 200)
        self.assertEqual(len(meta['templates']), 8)
        self.assertGreaterEqual(len(meta['assets']), 18)
        self.assertIn('coastal', meta['water_presets'])

    def test_02_template_spec_and_2d_preview(self):
        status, res = self._request('POST', '/api/template-spec', {
            'template': 'underwater_cave',
            'difficulty': 'medium',
            'water_preset': 'turbid',
            'seed': 77,
            'environment': {'turbidity': 0.72, 'sun_intensity': 2150},
        })
        self.assertEqual(status, 200)
        spec = res['spec']
        self.assertEqual(spec['template'], 'underwater_cave')
        self.assertAlmostEqual(spec['environment']['turbidity'], 0.72, places=2)

        # Resize seabed & preview
        spec['seabed']['width_m'] = 22.0
        spec['seabed']['depth_m'] = 16.0
        status, prev = self._request('POST', '/api/preview', {'spec': spec})
        self.assertEqual(status, 200)
        self.assertTrue(prev['kpis']['reachable'])
        self.assertGreater(prev['kpis']['path_length_m'], 4.0)
        self.assertEqual(prev['terrain_grid']['mode'], 'undulating')

    def test_03_text_to_scene_roundtrip_and_export(self):
        status, planned = self._request('POST', '/api/plan-text', {
            'prompt': '在浑浊水域的起伏海床上放置一个水下涵洞，左侧两个旧木桶，涵洞后方放一个救生圈作为目标',
            'planner': 'rule',
            'seed': 55,
        })
        self.assertEqual(status, 200)
        spec = planned['spec']
        asset_ids = [it['asset_id'] for it in spec['items']]
        self.assertIn('g1_culvert', asset_ids)
        self.assertIn('lifebuoy', asset_ids)

        # Customize continuous environment & disable local robot for portable USD test
        spec['include_robot'] = False
        spec['dynamic_target'] = True
        spec['environment']['turbidity'] = 0.82
        spec['environment']['sun_intensity'] = 1850.0
        spec['environment']['ecology_density'] = 0.6

        status, gen = self._request('POST', '/api/generate', {'spec': spec, 'name': 'unit-culvert'})
        self.assertEqual(status, 200)
        scene_info = gen['scene']
        scene_path = Path(scene_info['scene_path'])
        self.assertTrue(scene_path.is_file())

        # Check oceansim_water.yaml & seabed light attributes
        water_yaml = scene_path.parent / 'oceansim_water.yaml'
        self.assertTrue(water_yaml.is_file())
        self.assertIn('atten_coeff:', water_yaml.read_text())

        seabed_stage = Usd.Stage.Open(str(scene_path.parent / 'seabed.usda'))
        env_prim = seabed_stage.GetPrimAtPath('/World/Seabed/UnderwaterEnv')
        self.assertAlmostEqual(env_prim.GetAttribute('uw:turbidity').Get(), 0.82, places=2)
        sun = UsdLux.DistantLight(seabed_stage.GetPrimAtPath('/World/Seabed/UnderwaterEnv/SurfaceSunlight'))
        self.assertAlmostEqual(sun.GetIntensityAttr().Get(), 1850.0, places=1)

        # Check history & preview image serving
        status, hist = self._request('GET', '/api/history')
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(hist['items']), 1)
        self.assertEqual(hist['items'][0]['dir_name'], scene_info['dir_name'])

        status, png_bytes = self._request('GET', scene_info['preview_url'])
        self.assertEqual(status, 200)
        self.assertTrue(png_bytes.startswith(b'\x89PNG'))

    def test_04_batch_generation_job(self):
        status, res = self._request('POST', '/api/generate-batch', {
            'templates': ['debris_field'],
            'difficulties': ['easy', 'hard'],
            'seed_start': 200,
            'seeds_per_combo': 1,
            'water_preset': 'coastal',
            'include_robot': False,
        })
        self.assertEqual(status, 202)
        job_id = res['job']['id']

        final_job = None
        for _ in range(60):
            _, job = self._request('GET', f'/api/jobs/{job_id}')
            if job['status'] in ('completed', 'failed'):
                final_job = job
                break
            time.sleep(0.25)

        self.assertIsNotNone(final_job)
        self.assertEqual(final_job['status'], 'completed', msg=str(final_job))
        self.assertEqual(final_job['result']['passed'], 2)

    def test_05_path_traversal_blocked(self):
        req = urllib.request.Request(self.base_url + '/api/files/..%2F..%2Fetc%2Fpasswd', method='GET')
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertIn(ctx.exception.code, (403, 404))

    def test_06_manual_drag_episode_meta_trio_and_custom_templates(self):
        # 1. Build template & apply manual drag overrides on ROV and target
        _, res = self._request('POST', '/api/template-spec', {
            'template': 'wreck_search',
            'difficulty': 'easy',
            'water_preset': 'coastal',
            'seed': 88,
        })
        spec = res['spec']
        spec['include_robot'] = False
        spec['manual_overrides'] = {
            'rov_xy': [-7.8, -4.0],
            'placements': {'/World/Targets/Target001': [7.6, 4.2]},
        }
        status, prev = self._request('POST', '/api/preview', {'spec': spec})
        self.assertEqual(status, 200)
        self.assertAlmostEqual(prev['layout']['rov_start_m'][0], -7.8, places=2)
        self.assertAlmostEqual(prev['layout']['target']['position'][0], 7.6, places=2)
        self.assertAlmostEqual(prev['layout']['target']['position'][1], 4.2, places=2)
        self.assertTrue(prev['kpis']['reachable'])

        # 2. Export same-layout 3-water contrast trio & verify episode_meta.json
        status, trio_res = self._request('POST', '/api/generate', {
            'spec': spec,
            'name': 'trio-drag',
            'export_water_trio': True,
        })
        self.assertEqual(status, 200)
        trio = trio_res['trio_scenes']
        self.assertEqual(len(trio), 3)
        presets = [s['water_preset'] for s in trio]
        self.assertEqual(presets, ['clear', 'coastal', 'turbid'])

        # Confirm identical target coordinates across all 3 water conditions & valid episode_meta.json
        ep_positions = []
        for s in trio:
            ep_file = Path(s['scene_path']).parent / 'episode_meta.json'
            self.assertTrue(ep_file.is_file())
            ep = json.loads(ep_file.read_text())
            ep_positions.append(ep['target']['position_m'])
            self.assertGreater(len(ep['reference_route']['waypoints_xyz_m']), 2)
        self.assertEqual(ep_positions[0], ep_positions[1])
        self.assertEqual(ep_positions[1], ep_positions[2])

        # 3. Save & delete custom template
        status, saved = self._request('POST', '/api/custom-templates', {'name': '我的测试模板', 'spec': spec})
        self.assertEqual(status, 200)
        tpl_id = saved['template']['id']
        self.assertTrue(tpl_id.startswith('custom_'))

        status, built = self._request('POST', '/api/template-spec', {'template': tpl_id, 'seed': 99})
        self.assertEqual(status, 200)
        self.assertEqual(built['spec']['template'], tpl_id)

        status, deleted = self._request('POST', '/api/custom-templates/delete', {'id': tpl_id})
        self.assertEqual(status, 200)
        self.assertEqual(deleted['deleted'], tpl_id)

    def test_07_subsea_pipeline_shipwreck_and_asset_library(self):
        # 1. Verify overhauled pipeline_inspection (DN650 trunkline) & wreck_search (shipwreck hull)
        for tpl, expected_g1 in (('pipeline_inspection', 'g1_subsea_pipeline'), ('wreck_search', 'g1_shipwreck'), ('offshore_jacket', 'g1_jacket')):
            _, res = self._request('POST', '/api/template-spec', {'template': tpl, 'difficulty': 'medium', 'seed': 42})
            spec = res['spec']
            spec['include_robot'] = False
            status, gen = self._request('POST', '/api/generate', {'spec': spec, 'name': f'check-{tpl}'})
            self.assertEqual(status, 200)
            self.assertGreaterEqual(gen['scene']['g1_assembly_count'], 1)
            layout = json.loads((Path(gen['scene']['scene_path']).parent / 'scene_layout.json').read_text())
            g1_ids = [g['asset_id'] for g in layout['g1_placements']]
            self.assertIn(expected_g1, g1_ids)

        # 2. Verify /api/assets catalog endpoint
        status, cat = self._request('GET', '/api/assets')
        self.assertEqual(status, 200)
        ids = {it['id'] for it in cat['items']}
        self.assertIn('g1_subsea_pipeline', ids)
        self.assertIn('g1_shipwreck', ids)

        # 3. Verify custom OBJ asset import with target_max_size_m auto-calibration on isolated temp pack copy
        import base64
        import shutil
        from underwater_scene.asset_manager import import_custom_asset, delete_custom_asset

        tmp_pack = Path(self._tmp.name) / 'pack_copy'
        tmp_pack.mkdir(exist_ok=True)
        shutil.copy2(DEFAULT_PACK_DIR / 'catalog.json', tmp_pack / 'catalog.json')

        # 100x100x200 millimeter cube OBJ -> calibrated to 0.60m max dimension
        obj_txt = '\n'.join([
            'v 0 0 0', 'v 100 0 0', 'v 100 100 0', 'v 0 100 0',
            'v 0 0 200', 'v 100 0 200', 'v 100 100 200', 'v 0 100 200',
            'f 1 2 3 4', 'f 5 8 7 6', 'f 1 5 6 2', 'f 2 6 7 3', 'f 3 7 8 4', 'f 4 8 5 1',
        ])
        entry = import_custom_asset(tmp_pack, {
            'asset_id': 'unit_test_valve_box',
            'name_zh': '测试阀门箱',
            'file_name': 'valve.obj',
            'file_base64': base64.b64encode(obj_txt.encode('utf-8')).decode('ascii'),
            'target_max_size_m': 0.60,
            'material_type': 'metal',
            'collider_type': 'box',
        })
        self.assertAlmostEqual(max(entry['size_m']), 0.60, places=2)
        self.assertAlmostEqual(entry['acoustic_reflectivity'], 0.92, places=2)
        del_res = delete_custom_asset(tmp_pack, 'unit_test_valve_box')
        self.assertEqual(del_res['removed'], 1)

    def test_08_text_to_scene_harness_and_presets(self):
        # 1. Verify /api/meta exposes free & local LLM presets
        status, meta = self._request('GET', '/api/meta')
        self.assertEqual(status, 200)
        preset_ids = {p['id'] for p in meta.get('llm_presets', [])}
        self.assertTrue({'rule', 'ollama', 'zhipu', 'siliconflow', 'deepseek'} <= preset_ids)

        # 2. Verify /api/plan-text returns 5-gate verification checklist in rule mode
        status, planned = self._request('POST', '/api/plan-text', {
            'prompt': '在近岸起伏海床中央布置一条重型海底主干管线，两侧散落礁石，远处放海洋浮标作为巡检目标',
            'planner': 'rule',
            'seed': 77,
        })
        self.assertEqual(status, 200)
        self.assertEqual(planned['gates_total'], 5)
        self.assertEqual(planned['gates_passed'], 5)
        self.assertTrue(planned['all_passed'])
        self.assertTrue(planned['summary_zh'])

        # 3. Verify LLM Harness with mocked caller (validates structured JSON + environment + 5/5 gates)
        from underwater_scene.llm_scene_planner import plan_scene_with_harness
        from underwater_scene.text_to_scene import load_asset_registry

        registry = load_asset_registry(DEFAULT_PACK_DIR)

        def mock_caller(sys_prompt, user_prompt, cfg, timeout_s=45):
            return json.dumps({
                'summary_zh': '20×14m 近岸起伏海床重型主干海管巡检场景，目标为远处海洋浮标。',
                'seabed': {'width_m': 20.0, 'depth_m': 14.0, 'terrain_mode': 'undulating', 'amplitude_m': 0.32},
                'water_preset': 'coastal',
                'environment': {'turbidity': 0.55, 'brightness_pct': 95, 'ecology_enabled': True},
                'items': [
                    {'asset_id': 'g1_subsea_pipeline', 'count': 1, 'zone': 'center', 'pattern': 'single', 'role': 'structure'},
                    {'asset_id': 'rock_outcrop_coastal', 'count': 2, 'zone': 'any', 'pattern': 'scattered', 'role': 'structure'},
                    {'asset_id': 'ocean_buoy', 'count': 1, 'zone': 'far', 'pattern': 'single', 'role': 'target'},
                ],
            }, ensure_ascii=False)

        res = plan_scene_with_harness(
            '海底主干管线巡检',
            registry,
            seed=88,
            mode='llm',
            base_url='http://127.0.0.1:11434/v1',
            model='qwen2.5:3b',
            caller=mock_caller,
        )
        self.assertEqual(res['planner_meta']['mode'], 'llm')
        self.assertTrue(res['all_passed'])
        self.assertEqual(res['gates_passed'], 5)
        self.assertAlmostEqual(res['spec']['environment']['turbidity'], 0.55, places=2)
        aids = [it['asset_id'] for it in res['spec']['items']]
        self.assertIn('g1_subsea_pipeline', aids)
        self.assertIn('ocean_buoy', aids)


if __name__ == '__main__':
    unittest.main()
