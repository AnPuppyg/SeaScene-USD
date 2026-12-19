"""Local Web Visual Studio backend for Underwater USD Scene Generation (stdlib HTTP + GPU-serialized job queue)."""

import atexit
import copy
import datetime
import hashlib
import http.server
import json
import mimetypes
import os
import re
import shutil
import socketserver
import subprocess
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from pxr import Usd, UsdGeom

from .asset_manager import (
    delete_custom_asset,
    download_polyhaven_and_ingest,
    import_custom_asset,
    list_full_asset_catalog,
)
from .g1_parametric_assets import G1_FAMILIES
from .llm_scene_planner import (
    LLM_PROVIDER_PRESETS,
    SPECIAL_ASSETS,
    available_asset_summaries,
    plan_scene_with_harness,
    test_llm_connection,
)
from .text_to_scene import (
    VERSION as SCENE_VERSION,
    compose_scene_from_layout,
    load_asset_registry,
    seabed_height,
    solve_layout,
    verify_generated_scene,
)
from .underwater_environment import WATER_LIGHTING, resolve_environment_params


STUDIO_VERSION = 'underwater-usd-studio-0.1.0'
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PACK_DIR = ROOT / 'assets/converted/polyhaven-pack-20261128-v1'
UI_DIR = Path(__file__).resolve().parent / 'studio_ui'

STUDIO_TEMPLATES = (
    {
        'id': 'pipeline_inspection',
        'name_zh': '海底管线巡检',
        'name_en': 'Subsea Pipeline Inspection',
        'badge': '主干海管',
        'description': 'DN650 粗主干海底管线（含混凝土鞍座、悬空巡检段、黄色阳极环与末端阀门歧管），配合海底礁石进行沿线巡检。',
        'core_assets': ['g1_subsea_pipeline', 'rock_outcrop_coastal', 'ocean_buoy'],
    },
    {
        'id': 'offshore_jacket',
        'name_zh': '海洋导管架',
        'name_en': 'Offshore Jacket Inspection',
        'badge': '平台巡检',
        'description': '海上平台钢制导管架桁架结构与海底管线衔接，用于水下结构焊缝检测与绕行巡检。',
        'core_assets': ['g1_jacket', 'g1_subsea_pipeline', 'rock_outcrop_coastal', 'ocean_buoy'],
    },
    {
        'id': 'wreck_search',
        'name_zh': '沉船遗迹搜寻',
        'name_en': 'Shipwreck Search',
        'badge': '残骸搜寻',
        'description': '7.8 米倾斜沉船船体残骸（含驾驶室与断桅），周围分布礁石与散落旧木桶，搜寻沉船宝箱目标。',
        'core_assets': ['g1_shipwreck', 'rock_outcrop_coastal', 'wooden_barrel_weathered', 'treasure_chest'],
    },
    {
        'id': 'underwater_cave',
        'name_zh': '水下溶洞穿行',
        'name_en': 'Underwater Cave Passage',
        'badge': '受限空间',
        'description': '7.2 米参数化岩石溶洞隧道居中，洞口两侧分布自然礁石障碍，穿越溶洞抵达搜救目标。',
        'core_assets': ['g1_underwater_cave', 'rock_outcrop_coastal', 'lifebuoy'],
    },
    {
        'id': 'dam_sluice_piles',
        'name_zh': '大坝水闸与桩群',
        'name_en': 'Dam Sluice & Piles',
        'badge': '水工建筑',
        'description': '混凝土大坝水闸通道与防撞桩基群，下游分布冲刷礁石，穿闸巡检后方监测浮标。',
        'core_assets': ['g1_dam_sluice', 'rock_outcrop_coastal', 'ocean_buoy'],
    },
    {
        'id': 'aquaculture_lines',
        'name_zh': '水产养殖挂架',
        'name_en': 'Aquaculture Longlines',
        'badge': '养殖巡检',
        'description': '带顶部醒目浮球的水下养殖挂绳阵列与航标浮标，适合柔性窄通道穿行与设施巡检。',
        'core_assets': ['g1_suspended_lines', 'ocean_buoy', 'lifebuoy'],
    },
    {
        'id': 'culvert_reef',
        'name_zh': '涵洞与人工鱼礁',
        'name_en': 'Culvert & Artificial Reef',
        'badge': '生态与通道',
        'description': '中央可穿行混凝土水下涵洞，两侧布置镂空人工鱼礁与自然礁石，穿越涵洞抵达目标。',
        'core_assets': ['g1_culvert', 'g1_artificial_reef', 'rock_outcrop_coastal', 'lifebuoy'],
    },
    {
        'id': 'debris_field',
        'name_zh': '高密度杂物场',
        'name_en': 'Underwater Debris Field',
        'badge': '避障压力',
        'description': '多尺度散落的沉底桶箱与海底礁石群，随难度递增显著拉高避障与绕行复杂度。',
        'core_assets': ['wooden_barrel_weathered', 'wooden_crate', 'rock_outcrop_coastal', 'lifebuoy'],
    },
)

TEMPLATE_IDS = tuple(t['id'] for t in STUDIO_TEMPLATES)
DIFFICULTIES = ('easy', 'medium', 'hard')
WATER_PRESETS = ('clear', 'coastal', 'turbid')
ALLOWED_ZONES = ('any', 'center', 'left', 'right', 'near', 'far', 'behind_portal', 'corridor')
ALLOWED_PATTERNS = ('single', 'in_row', 'around', 'scattered')

EXAMPLE_PROMPTS = (
    '在近岸起伏海床中央布置一条重型海底主干管线，两侧散落礁石和两个旧木桶，远处放一个海洋浮标作为巡检目标',
    '清澈深海起伏海床，中央放置倾斜沉船残骸，周围散落三个旧木桶与两块礁石，远处放置宝箱作为搜寻目标',
    '高浑浊水域起伏海床，中央放一个水下溶洞，洞口两侧分布礁石，穿过溶洞后方放置救生圈作为搜救目标',
    '近岸水域22x16米起伏海床，左侧放海洋导管架，右侧布置海底主干管线，远处放一个海洋浮标作为巡检目标',
)


def build_template_spec(template, difficulty='medium', water_preset='coastal', seed=42, env_overrides=None):
    """Build a parameterized, theme-coherent SceneSpec for one of the 8 underwater templates."""
    if template not in TEMPLATE_IDS:
        raise ValueError(f'未知模板: {template}')
    if difficulty not in DIFFICULTIES:
        raise ValueError(f'未知难度: {difficulty}')
    if water_preset not in WATER_PRESETS:
        raise ValueError(f'未知水体预设: {water_preset}')

    diff_idx = DIFFICULTIES.index(difficulty)
    amp = (0.16, 0.30, 0.44)[diff_idx]

    if template == 'pipeline_inspection':
        w, d, terrain_mode = 20.0, 14.0, 'flat' if diff_idx == 0 else 'undulating'
        items = [
            {'asset_id': 'g1_subsea_pipeline', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'rock_outcrop_coastal', 'count': 1 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.55, 0.85]},
            {'asset_id': 'ocean_buoy', 'count': 1, 'zone': 'far', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
        if diff_idx >= 1:
            items.append({'asset_id': 'wooden_barrel_weathered', 'count': diff_idx, 'zone': 'corridor', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'})
    elif template == 'offshore_jacket':
        w, d, terrain_mode = 22.0, 16.0, 'undulating'
        items = [
            {'asset_id': 'g1_jacket', 'count': 1, 'zone': 'left', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'g1_subsea_pipeline', 'count': 1, 'zone': 'right', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'rock_outcrop_coastal', 'count': 1 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.55, 0.85]},
            {'asset_id': 'ocean_buoy', 'count': 1, 'zone': 'far', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    elif template == 'wreck_search':
        w, d, terrain_mode = 20.0, 14.0, 'undulating'
        items = [
            {'asset_id': 'g1_shipwreck', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'rock_outcrop_coastal', 'count': 1 + (1 if diff_idx >= 1 else 0), 'zone': 'left', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.55, 0.85]},
            {'asset_id': 'wooden_barrel_weathered', 'count': 2 + diff_idx, 'zone': 'any', 'pattern': 'around', 'anchor_asset_id': 'g1_shipwreck', 'role': 'structure'},
            {'asset_id': 'wooden_crate', 'count': 1 + diff_idx, 'zone': 'right', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'treasure_chest', 'count': 1, 'zone': 'far', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    elif template == 'underwater_cave':
        w, d, terrain_mode = 20.0, 14.0, 'undulating'
        items = [
            {'asset_id': 'g1_underwater_cave', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'rock_outcrop_coastal', 'count': 1 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.50, 0.82]},
            {'asset_id': 'lifebuoy', 'count': 1, 'zone': 'behind_portal', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
        if diff_idx >= 1:
            items.append({'asset_id': 'wooden_barrel_weathered', 'count': diff_idx, 'zone': 'corridor', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'})
    elif template == 'dam_sluice_piles':
        w, d, terrain_mode = 20.0, 16.0, 'undulating'
        items = [
            {'asset_id': 'g1_dam_sluice', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'rock_outcrop_coastal', 'count': 1 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.55, 0.85]},
            {'asset_id': 'ocean_buoy', 'count': 1, 'zone': 'behind_portal', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
        if diff_idx >= 1:
            items.append({'asset_id': 'wooden_barrel_intact', 'count': diff_idx, 'zone': 'corridor', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'})
    elif template == 'aquaculture_lines':
        w, d, terrain_mode = 18.0, 14.0, 'undulating'
        items = [
            {'asset_id': 'g1_suspended_lines', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'ocean_buoy', 'count': 1 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_barrel_intact', 'count': 1 + diff_idx, 'zone': 'left', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'lifebuoy', 'count': 1, 'zone': 'far', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    elif template == 'culvert_reef':
        w, d, terrain_mode = 20.0, 16.0, 'undulating'
        items = [
            {'asset_id': 'g1_culvert', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'g1_artificial_reef', 'count': 1 + (1 if diff_idx >= 1 else 0), 'zone': 'any', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'rock_outcrop_coastal', 'count': 1 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.50, 0.80]},
            {'asset_id': 'lifebuoy', 'count': 1, 'zone': 'behind_portal', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    else:  # debris_field
        w, d, terrain_mode = 18.0, 12.0, 'flat' if diff_idx == 0 else 'undulating'
        items = [
            {'asset_id': 'rock_outcrop_coastal', 'count': 1 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.45, 0.72]},
            {'asset_id': 'wooden_barrel_weathered', 'count': 2 + diff_idx * 2, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.9, 1.2]},
            {'asset_id': 'wooden_crate', 'count': 2 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.9, 1.2]},
            {'asset_id': 'lifebuoy', 'count': 1, 'zone': 'far', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]

    seed_int = int(seed)
    seabed_cfg = {
        'width_m': w,
        'depth_m': d,
        'thickness_m': 0.2,
        'material_id': 'seabed_coast_sand_03',
        'terrain_mode': terrain_mode,
        'amplitude_m': amp if terrain_mode == 'undulating' else 0.0,
        'phase_rad': round((seed_int % 100) * 0.0628, 3),
    }
    rov_x = round(-0.5 * w + 2.2, 2)
    rov_z = round(max(1.5, seabed_height(rov_x, 0.0, seabed_cfg) + 1.3), 3)
    env_resolved = resolve_environment_params(water_preset, env_overrides)

    return {
        'version': STUDIO_VERSION,
        'source_mode': 'template',
        'template': template,
        'difficulty': difficulty,
        'seed': seed_int,
        'water_preset': env_resolved['water_preset'],
        'environment': env_resolved,
        'seabed': seabed_cfg,
        'rov_start_m': [rov_x, 0.0, rov_z],
        'include_robot': True,
        'dynamic_target': False,
        'items': items,
    }


def normalize_studio_spec(raw_spec, registry):
    """Validate and normalize any user-edited SceneSpec from the Web Studio."""
    if not isinstance(raw_spec, dict):
        raise ValueError('SceneSpec 必须是 JSON 对象')

    valid_assets = set(registry['assets'].keys()) | set(registry.get('g1_assets', G1_FAMILIES).keys()) | set(SPECIAL_ASSETS.keys())
    non_target_assets = set(registry.get('g1_assets', G1_FAMILIES).keys()) | set(SPECIAL_ASSETS.keys())

    seed = int(raw_spec.get('seed', 42))
    seabed_in = dict(raw_spec.get('seabed') or {})
    width_m = round(max(10.0, min(36.0, float(seabed_in.get('width_m', 16.0)))), 2)
    depth_m = round(max(10.0, min(36.0, float(seabed_in.get('depth_m', 12.0)))), 2)
    terrain_mode = str(seabed_in.get('terrain_mode', 'flat')).lower()
    if terrain_mode not in ('flat', 'undulating'):
        terrain_mode = 'flat'
    amp_default = 0.32 if terrain_mode == 'undulating' else 0.0
    amplitude_m = round(max(0.0, min(0.65, float(seabed_in.get('amplitude_m', amp_default)))), 3)
    if terrain_mode == 'flat':
        amplitude_m = 0.0
    elif amplitude_m < 0.02:
        terrain_mode = 'flat'
        amplitude_m = 0.0

    material_id = str(seabed_in.get('material_id', 'seabed_coast_sand_03'))
    if material_id not in registry['materials']:
        material_id = next(iter(registry['materials'].keys()))

    seabed_cfg = {
        'width_m': width_m,
        'depth_m': depth_m,
        'thickness_m': 0.2,
        'material_id': material_id,
        'terrain_mode': terrain_mode,
        'amplitude_m': amplitude_m,
        'phase_rad': round((seed % 100) * 0.0628, 3),
    }

    water_preset = str(raw_spec.get('water_preset', 'coastal')).lower()
    if water_preset not in WATER_PRESETS:
        water_preset = 'coastal'
    env_resolved = resolve_environment_params(water_preset, raw_spec.get('environment'))

    raw_items = raw_spec.get('items')
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError('资产清单不能为空，请至少保留 1 个目标资产')

    items = []
    target_indices = []
    for raw_it in raw_items:
        if not isinstance(raw_it, dict):
            continue
        aid = str(raw_it.get('asset_id', '')).strip()
        if aid not in valid_assets:
            raise ValueError(f'未注册的资产 ID: {aid}')
        count = max(1, min(12, int(raw_it.get('count', 1))))
        zone = str(raw_it.get('zone', 'any')).lower()
        if zone not in ALLOWED_ZONES:
            zone = 'any'
        pattern = str(raw_it.get('pattern', 'single')).lower()
        if pattern not in ALLOWED_PATTERNS:
            pattern = 'single'
        role = str(raw_it.get('role', 'structure')).lower()
        if role not in ('structure', 'target') or aid in non_target_assets:
            role = 'structure'
        if aid in ('portal_frame', 'pipeline_chain') or aid in G1_FAMILIES:
            count = min(count, 2)
            if aid == 'portal_frame':
                count = 1
        sr = raw_it.get('scale_range', [1.0, 1.0])
        if isinstance(sr, (list, tuple)) and len(sr) == 2:
            s_lo = round(max(0.5, min(2.0, float(sr[0]))), 2)
            s_hi = round(max(s_lo, min(2.0, float(sr[1]))), 2)
        else:
            s_lo, s_hi = 1.0, 1.0

        anchor_id = raw_it.get('anchor_asset_id')
        if pattern != 'around':
            anchor_id = None

        entry = {
            'asset_id': aid,
            'count': 1 if role == 'target' else count,
            'zone': zone,
            'pattern': 'single' if role == 'target' else pattern,
            'anchor_asset_id': anchor_id,
            'role': role,
            'scale_range': [s_lo, s_hi],
        }
        if role == 'target':
            target_indices.append(len(items))
        items.append(entry)

    if not items:
        raise ValueError('资产清单中没有有效资产')

    # Ensure exactly one small/medium target item exists for A* reachability & GroundTruth contract
    if len(target_indices) > 1:
        for idx in target_indices[1:]:
            items[idx]['role'] = 'structure'
    elif len(target_indices) == 0:
        promoted = False
        for idx in range(len(items) - 1, -1, -1):
            if items[idx]['asset_id'] not in non_target_assets:
                if items[idx]['count'] > 1:
                    items[idx]['count'] -= 1
                    clone = dict(items[idx], count=1, role='target', pattern='single', anchor_asset_id=None)
                    items.append(clone)
                else:
                    items[idx]['role'] = 'target'
                    items[idx]['pattern'] = 'single'
                    items[idx]['anchor_asset_id'] = None
                promoted = True
                break
        if not promoted:
            items.append({
                'asset_id': 'lifebuoy',
                'count': 1,
                'zone': 'far',
                'pattern': 'single',
                'anchor_asset_id': None,
                'role': 'target',
                'scale_range': [1.0, 1.0],
            })

    placed_ids = {it['asset_id'] for it in items}
    for it in items:
        if it['pattern'] == 'around' and (not it['anchor_asset_id'] or it['anchor_asset_id'] not in placed_ids):
            it['pattern'] = 'scattered'
            it['anchor_asset_id'] = None

    rov_x = round(-0.5 * width_m + 2.2, 2)
    rov_z = round(max(1.5, seabed_height(rov_x, 0.0, seabed_cfg) + 1.3), 3)

    raw_manual = raw_spec.get('manual_overrides')
    clean_manual = {}
    if isinstance(raw_manual, dict):
        rxy = raw_manual.get('rov_xy')
        if isinstance(rxy, (list, tuple)) and len(rxy) == 2:
            clean_manual['rov_xy'] = [round(float(rxy[0]), 4), round(float(rxy[1]), 4)]
        pmap = raw_manual.get('placements')
        if isinstance(pmap, dict) and pmap:
            clean_pmap = {}
            for pk, pv in pmap.items():
                if isinstance(pv, (list, tuple)) and len(pv) == 2:
                    clean_pmap[str(pk)] = [round(float(pv[0]), 4), round(float(pv[1]), 4)]
            if clean_pmap:
                clean_manual['placements'] = clean_pmap

    return {
        'version': raw_spec.get('version', STUDIO_VERSION),
        'source_mode': raw_spec.get('source_mode', 'custom'),
        'template': raw_spec.get('template'),
        'difficulty': raw_spec.get('difficulty'),
        'prompt': raw_spec.get('prompt'),
        'planner_meta': raw_spec.get('planner_meta'),
        'seed': seed,
        'water_preset': env_resolved['water_preset'],
        'environment': env_resolved,
        'seabed': seabed_cfg,
        'rov_start_m': [rov_x, 0.0, rov_z],
        'include_robot': bool(raw_spec.get('include_robot', True)),
        'dynamic_target': bool(raw_spec.get('dynamic_target', False)),
        'manual_overrides': clean_manual,
        'items': items,
    }


def build_episode_meta(out_dir, scene_path, layout, spec):
    """Build a training/evaluation-ready episode_meta.json for RL / ACT / SmolVLA pipelines."""
    seabed_cfg = layout['seabed']
    path_xy = layout['reachability'].get('path_xy', [])
    waypoints_xyz = [
        [round(float(pt[0]), 4), round(float(pt[1]), 4), round(max(1.4, seabed_height(pt[0], pt[1], seabed_cfg) + 1.2), 4)]
        for pt in path_xy
    ]
    tgt = layout['target']
    return {
        'schema_version': 'episode-meta-0.1.0',
        'scene_dir': str(Path(out_dir).resolve()),
        'scene_usd': str(Path(scene_path).resolve()),
        'environment_only_usd': str((Path(out_dir) / 'environment_only.usda').resolve()),
        'oceansim_water_yaml': str((Path(out_dir) / 'oceansim_water.yaml').resolve()),
        'seed': int(layout['seed']),
        'template': spec.get('template'),
        'difficulty': spec.get('difficulty'),
        'rov_spawn': {
            'prim_path': '/World/ROV',
            'position_m': list(layout['rov_start_m']),
            'orientation_wxyz': [1.0, 0.0, 0.0, 0.0],
            'camera_prim': '/World/ROV/Model/base_link/SensorMount/Camera',
        },
        'target': {
            'prim_path': tgt['prim_path'],
            'asset_id': tgt['asset_id'],
            'position_m': list(tgt['position']),
            'yaw_deg': float(tgt.get('yaw_deg', 0.0)),
            'box_xy_m': list(tgt['box_xy']),
            'dynamic_rigid_body': bool(spec.get('dynamic_target', False)),
        },
        'reference_route': {
            'reachable': bool(layout['reachability']['reachable']),
            'path_length_m': layout['reachability'].get('path_length_m', 0.0),
            'direct_distance_m': layout['reachability'].get('direct_distance_m', 0.0),
            'detour_ratio': layout['reachability'].get('detour_ratio', 1.0),
            'waypoints_xy_m': path_xy,
            'waypoints_xyz_m': waypoints_xyz,
        },
        'seabed': seabed_cfg,
        'environment': layout['environment'],
    }


def render_layout_preview_png(scene_path, layout, preview_path):
    """Render CPU 2D top-down layout & A* path PNG thumbnail."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.patches import Rectangle

    stage = Usd.Stage.Open(str(scene_path))
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render', 'proxy', 'guide'], False, True)

    seabed_cfg = layout['seabed']
    w = float(seabed_cfg['width_m'])
    d = float(seabed_cfg['depth_m'])
    hx, hy = 0.5 * w, 0.5 * d

    fig, ax = plt.subplots(figsize=(9.0, 6.4), dpi=125)
    mode = seabed_cfg.get('terrain_mode', 'flat')
    env = layout.get('environment', {})
    turb = env.get('turbidity', 0.45)
    ax.set_title(f"Underwater USD Scene ({w}x{d}m, {mode}, turbidity={turb:.2f})", fontsize=11)

    if mode == 'undulating':
        xs = np.linspace(-hx, hx, 56)
        ys = np.linspace(-hy, hy, 44)
        xx, yy = np.meshgrid(xs, ys)
        zz = np.vectorize(lambda x, y: seabed_height(x, y, seabed_cfg))(xx, yy)
        try:
            cs = ax.contourf(xx, yy, zz, levels=12, cmap='YlGnBu_r', alpha=0.38)
            ax.contour(xx, yy, zz, levels=8, colors='#52796f', linewidths=0.5, alpha=0.5)
        except ImportError:
            cs = ax.imshow(
                zz,
                extent=[-hx, hx, -hy, hy],
                origin='lower',
                cmap='YlGnBu_r',
                alpha=0.38,
                aspect='auto',
                interpolation='bilinear',
            )
        fig.colorbar(cs, ax=ax, shrink=0.75, label='Seabed Z (m)')
    else:
        ax.add_patch(Rectangle((-hx, -hy), w, d, facecolor='#e6f2f5', edgecolor='#6c8ead', lw=1.5))

    for g1 in layout.get('g1_placements', []):
        fx0, fy0, fx1, fy1 = g1['footprint_box_xy']
        ax.add_patch(Rectangle((fx0, fy0), fx1 - fx0, fy1 - fy0,
                               facecolor='none', edgecolor='#7c3aed', lw=1.4, linestyle=':'))
        for ox0, oy0, ox1, oy1 in g1['obstacle_boxes_xy']:
            ax.add_patch(Rectangle((ox0, oy0), ox1 - ox0, oy1 - oy0,
                                   facecolor='#7c3aed', alpha=0.65, edgecolor='#1e1b4b', lw=0.8))
        ax.text(0.5 * (fx0 + fx1), fy1 + 0.22, g1['asset_id'], ha='center', va='bottom',
                fontsize=7.5, fontweight='bold', color='#4c1d95')

    for prim in stage.Traverse():
        p = str(prim.GetPath())
        if p.endswith('/Collision') and (p.startswith('/World/Structures/') or p.startswith('/World/Targets/')):
            label = prim.GetParent().GetName()
            b = cache.ComputeWorldBound(prim).ComputeAlignedRange()
            mn, mx = b.GetMin(), b.GetMax()
            color = '#ef4444' if p.startswith('/World/Targets/') else (
                '#0ea5e9' if '/Pipeline' in p else ('#f59e0b' if '/Frame/' in p else '#10b981')
            )
            ax.add_patch(Rectangle((mn[0], mn[1]), mx[0] - mn[0], mx[1] - mn[1],
                                   facecolor=color, alpha=0.72, edgecolor='#0f172a', lw=0.9))
            ax.text(0.5 * (mn[0] + mx[0]), 0.5 * (mn[1] + mx[1]), label,
                    ha='center', va='center', fontsize=6.5, color='#0f172a')

    path_xy = layout['reachability'].get('path_xy', [])
    if path_xy:
        ax.plot([pt[0] for pt in path_xy], [pt[1] for pt in path_xy],
                color='#0284c7', lw=2.0, linestyle='--',
                label=f"A* Path ({layout['reachability']['path_length_m']}m, detour {layout['reachability']['detour_ratio']}x)")

    rov = layout['rov_start_m']
    ax.plot(rov[0], rov[1], marker='>', color='#0284c7', markersize=11, label='ROV Start')
    ax.set_xlim(-hx - 0.6, hx + 0.6)
    ax.set_ylim(-hy - 0.6, hy + 0.6)
    ax.set_aspect('equal')
    ax.set_xlabel('X (m)')
    ax.set_ylabel('Y (m)')
    ax.grid(True, linestyle='--', alpha=0.3)
    ax.legend(loc='upper left', fontsize=8)
    plt.tight_layout()
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(preview_path)
    plt.close(fig)


def _sample_terrain_grid(seabed_cfg, nx=32, ny=24):
    w = float(seabed_cfg['width_m'])
    d = float(seabed_cfg['depth_m'])
    hx, hy = 0.5 * w, 0.5 * d
    if seabed_cfg.get('terrain_mode') != 'undulating':
        return {'mode': 'flat', 'nx': 2, 'ny': 2, 'min_z': 0.0, 'max_z': 0.0, 'values': [[0.0, 0.0], [0.0, 0.0]]}
    rows = []
    min_z, max_z = 1e9, -1e9
    for iy in range(ny):
        y = -hy + (iy / max(1, ny - 1)) * d
        row = []
        for ix in range(nx):
            x = -hx + (ix / max(1, nx - 1)) * w
            z = round(float(seabed_height(x, y, seabed_cfg)), 4)
            min_z = min(min_z, z)
            max_z = max(max_z, z)
            row.append(z)
        rows.append(row)
    return {'mode': 'undulating', 'nx': nx, 'ny': ny, 'min_z': min_z, 'max_z': max_z, 'values': rows}


class StudioService:
    """Core business service & thread-safe job manager for Underwater USD Scene Studio."""

    def __init__(self, pack_dir=DEFAULT_PACK_DIR, outputs_dir=None):
        self.pack_dir = Path(pack_dir).resolve()
        self.outputs_dir = Path(outputs_dir or (ROOT / 'outputs')).resolve()
        self.outputs_dir.mkdir(parents=True, exist_ok=True)
        self.custom_templates_path = self.outputs_dir / 'studio_custom_templates.json'
        self.registry = load_asset_registry(self.pack_dir)
        self._jobs = {}
        self._jobs_lock = threading.Lock()
        self._gpu_lock = threading.Lock()
        self._dir_lock = threading.Lock()
        self._rtx_proc = None
        self._rtx_port = None
        atexit.register(self.stop_rtx_worker)

    def list_custom_templates(self):
        if not self.custom_templates_path.is_file():
            return []
        try:
            items = json.loads(self.custom_templates_path.read_text())
            return items if isinstance(items, list) else []
        except Exception:
            return []

    def save_custom_template(self, payload):
        name = str(payload.get('name') or '').strip()
        if not name:
            raise ValueError('请输入自定义模板名称')
        raw_spec = payload.get('spec')
        if not isinstance(raw_spec, dict):
            raise ValueError('缺少有效的场景参数')
        spec = normalize_studio_spec(raw_spec, self.registry)
        spec.pop('manual_overrides', None)
        tpl_id = 'custom_' + uuid.uuid4().hex[:8]
        spec['template'] = tpl_id

        entry = {
            'id': tpl_id,
            'name_zh': name[:18],
            'name_en': name[:18],
            'badge': '自定义',
            'description': f"自定义模板 · {spec['seabed']['width_m']}×{spec['seabed']['depth_m']}m · 浑浊度 {spec['environment']['turbidity']:.2f} · {len(spec['items'])} 类资产",
            'is_custom': True,
            'spec': spec,
        }
        items = self.list_custom_templates()
        items.append(entry)
        self.custom_templates_path.write_text(json.dumps(items, indent=2, ensure_ascii=False) + '\n')
        return entry

    def delete_custom_template(self, payload):
        tpl_id = str(payload.get('id') or '').strip()
        items = [x for x in self.list_custom_templates() if x.get('id') != tpl_id]
        self.custom_templates_path.write_text(json.dumps(items, indent=2, ensure_ascii=False) + '\n')
        return {'deleted': tpl_id, 'remaining': len(items)}

    def resolve_robot_usd(self):
        audit_path = ROOT / 'reports/local-rov-static-20261126-v1.json'
        if audit_path.is_file():
            try:
                audit = json.loads(audit_path.read_text())
                heavy = audit['assets'][1]
                if Path(heavy['asset']).is_file():
                    return str(Path(heavy['asset']).resolve())
            except Exception:
                return None
        return None

    def get_meta(self):
        assets = available_asset_summaries(self.registry)
        env_llm_configured = any(
            bool(os.environ.get(k))
            for k in ('LLM_API_KEY', 'DEEPSEEK_API_KEY', 'OPENAI_API_KEY', 'QWEN_API_KEY', 'LLM_BASE_URL', 'OPENAI_BASE_URL')
        )
        water_presets = {
            key: resolve_environment_params(key)
            for key in WATER_PRESETS
        }
        return {
            'version': STUDIO_VERSION,
            'scene_version': SCENE_VERSION,
            'templates': list(STUDIO_TEMPLATES),
            'custom_templates': self.list_custom_templates(),
            'difficulties': list(DIFFICULTIES),
            'water_presets': water_presets,
            'zones': list(ALLOWED_ZONES),
            'patterns': list(ALLOWED_PATTERNS),
            'assets': assets,
            'example_prompts': list(EXAMPLE_PROMPTS),
            'llm_presets': list(LLM_PROVIDER_PRESETS),
            'env_llm_configured': env_llm_configured,
            'robot_available': self.resolve_robot_usd() is not None,
            'display_available': bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')),
            'rtx_worker_warm': bool(self._rtx_proc is not None and self._rtx_proc.poll() is None),
        }

    def build_template(self, payload):
        template = payload.get('template', 'pipeline_inspection')
        difficulty = payload.get('difficulty', 'medium')
        water_preset = payload.get('water_preset', 'coastal')
        seed = int(payload.get('seed', 42))
        env_overrides = payload.get('environment')
        for ct in self.list_custom_templates():
            if ct.get('id') == template and isinstance(ct.get('spec'), dict):
                saved = copy.deepcopy(ct['spec'])
                saved['seed'] = seed
                saved['template'] = template
                return normalize_studio_spec(saved, self.registry)
        spec = build_template_spec(template, difficulty, water_preset, seed, env_overrides=env_overrides)
        return normalize_studio_spec(spec, self.registry)

    def plan_from_text(self, payload):
        prompt = str(payload.get('prompt') or '').strip()
        if not prompt:
            raise ValueError('请输入水下场景描述文本')
        seed = int(payload.get('seed', 42))
        mode = str(payload.get('planner', 'auto')).lower()
        if mode not in ('auto', 'llm', 'rule'):
            mode = 'auto'
        base_url = (payload.get('base_url') or '').strip() or None
        model = (payload.get('model') or '').strip() or None
        api_key = (payload.get('api_key') or '').strip() or None

        res = plan_scene_with_harness(
            prompt,
            self.registry,
            seed=seed,
            mode=mode,
            base_url=base_url,
            model=model,
            api_key=api_key,
        )
        planned = res['spec']
        planned['source_mode'] = 'text'
        planned['prompt'] = prompt
        spec = normalize_studio_spec(planned, self.registry)
        return {
            'spec': spec,
            'planner_meta': res['planner_meta'],
            'summary_zh': res['summary_zh'],
            'gates': res['gates'],
            'gates_passed': res['gates_passed'],
            'gates_total': res['gates_total'],
            'all_passed': res['all_passed'],
            'repairs': res['repairs'],
        }

    def test_llm(self, payload):
        base_url = (payload.get('base_url') or '').strip() or None
        model = (payload.get('model') or '').strip() or None
        api_key = (payload.get('api_key') or '').strip() or None
        return test_llm_connection(base_url=base_url, model=model, api_key=api_key)

    def preview_layout(self, payload):
        raw_spec = payload.get('spec') if 'spec' in payload else payload
        spec = normalize_studio_spec(raw_spec, self.registry)
        layout = solve_layout(spec, self.registry, allow_unreachable=True)
        terrain_grid = _sample_terrain_grid(layout['seabed'])
        total_objects = len(layout['placements']) + len(layout.get('g1_placements', [])) + (1 if layout['portal_pillars'] else 0)
        return {
            'spec': spec,
            'layout': layout,
            'terrain_grid': terrain_grid,
            'kpis': {
                'reachable': layout['reachability']['reachable'],
                'path_length_m': layout['reachability'].get('path_length_m', 0.0),
                'direct_distance_m': layout['reachability'].get('direct_distance_m', 0.0),
                'detour_ratio': layout['reachability'].get('detour_ratio', 1.0),
                'total_objects': total_objects,
                'placed_assets': len(layout['placements']),
                'g1_structures': len(layout.get('g1_placements', [])),
                'has_portal': bool(layout['portal_pillars']),
                'turbidity': layout['environment']['turbidity'],
                'estimated_visibility_m': layout['environment']['estimated_visibility_m'],
            },
        }

    def _allocate_output_dir(self, prefix='studio', slug=None):
        with self._dir_lock:
            stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
            clean_slug = ''
            if slug:
                clean_slug = re.sub(r'[^a-zA-Z0-9_\-]+', '-', str(slug)).strip('-')[:32]
            base_name = f'{prefix}-{clean_slug}-{stamp}' if clean_slug else f'{prefix}-{stamp}'
            out_dir = self.outputs_dir / base_name
            suffix = 1
            while out_dir.exists():
                out_dir = self.outputs_dir / f'{base_name}-{suffix}'
                suffix += 1
            return out_dir

    def _rel_output_url(self, path):
        p = Path(path).resolve()
        rel = p.relative_to(self.outputs_dir)
        return '/api/files/' + urllib.parse.quote(rel.as_posix())

    def _export_solved_bundle(self, out_dir, spec, layout, robot_usd):
        scene_path = compose_scene_from_layout(
            out_dir,
            robot_usd,
            self.registry,
            layout,
            dynamic_target=bool(spec.get('dynamic_target', False)),
        )
        verification = verify_generated_scene(scene_path, layout)
        verification['water_preset'] = layout['water_preset']
        verification['environment'] = layout['environment']

        preview_png = out_dir / 'layout_preview.png'
        render_layout_preview_png(scene_path, layout, preview_png)
        episode_meta = build_episode_meta(out_dir, scene_path, layout, spec)

        (out_dir / 'scene_spec.json').write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n')
        (out_dir / 'scene_layout.json').write_text(json.dumps(layout, indent=2, ensure_ascii=False) + '\n')
        (out_dir / 'verification.json').write_text(json.dumps(verification, indent=2, ensure_ascii=False) + '\n')
        (out_dir / 'episode_meta.json').write_text(json.dumps(episode_meta, indent=2, ensure_ascii=False) + '\n')

        manifest = {
            'studio_version': STUDIO_VERSION,
            'created_at': datetime.datetime.now().isoformat(timespec='seconds'),
            'dir_name': out_dir.name,
            'scene_path': str(scene_path.resolve()),
            'environment_only_path': str((out_dir / 'environment_only.usda').resolve()),
            'oceansim_water_yaml': str((out_dir / 'oceansim_water.yaml').resolve()),
            'episode_meta_path': str((out_dir / 'episode_meta.json').resolve()),
            'source_mode': spec.get('source_mode', 'custom'),
            'template': spec.get('template'),
            'difficulty': spec.get('difficulty'),
            'prompt': spec.get('prompt'),
            'seed': spec['seed'],
            'water_preset': layout['water_preset'],
            'environment': layout['environment'],
            'seabed': layout['seabed'],
            'include_robot': bool(robot_usd is not None),
            'dynamic_target': bool(spec.get('dynamic_target', False)),
            'reachability': verification['reachability'],
            'placed_asset_count': verification['placed_asset_count'],
            'g1_assembly_count': verification['g1_assembly_count'],
            'preview_url': self._rel_output_url(preview_png),
        }
        (out_dir / 'studio_manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
        return self._inspect_scene_dir(out_dir)

    def generate_single(self, payload):
        raw_spec = payload.get('spec') if 'spec' in payload else payload
        spec = normalize_studio_spec(raw_spec, self.registry)
        slug = payload.get('name') or spec.get('template') or spec.get('source_mode') or 'scene'
        base_layout = solve_layout(spec, self.registry)
        robot_usd = self.resolve_robot_usd() if spec.get('include_robot', True) else None

        if bool(payload.get('export_water_trio', False)):
            trio_scenes = []
            eco_cfg = {
                'ecology_enabled': spec['environment'].get('ecology_enabled', True),
                'ecology_density': spec['environment'].get('ecology_density', 1.0),
            }
            for wp in ('clear', 'coastal', 'turbid'):
                wp_layout = copy.deepcopy(base_layout)
                wp_env = resolve_environment_params(wp, eco_cfg)
                wp_layout['water_preset'] = wp
                wp_layout['environment'] = wp_env
                wp_spec = copy.deepcopy(spec)
                wp_spec['water_preset'] = wp
                wp_spec['environment'] = wp_env
                out_dir = self._allocate_output_dir('studio-trio', f'{slug}-{wp}')
                trio_scenes.append(self._export_solved_bundle(out_dir, wp_spec, wp_layout, robot_usd))
            primary = next((s for s in trio_scenes if s['water_preset'] == spec['water_preset']), trio_scenes[1])
            return {'scene': primary, 'trio_scenes': trio_scenes}

        out_dir = self._allocate_output_dir('studio', slug)
        return {'scene': self._export_solved_bundle(out_dir, spec, base_layout, robot_usd)}

    def _create_job(self, kind, title, meta=None):
        job_id = uuid.uuid4().hex[:10]
        job = {
            'id': job_id,
            'kind': kind,
            'title': title,
            'status': 'queued',
            'progress': 0.0,
            'message': '排队中...',
            'created_at': datetime.datetime.now().isoformat(timespec='seconds'),
            'updated_at': datetime.datetime.now().isoformat(timespec='seconds'),
            'meta': meta or {},
            'logs': [],
            'result': None,
            'error': None,
        }
        with self._jobs_lock:
            self._jobs[job_id] = job
        return job

    def _update_job(self, job_id, **kwargs):
        with self._jobs_lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            log_line = kwargs.pop('log_line', None)
            if log_line:
                job['logs'].append(str(log_line))
                if len(job['logs']) > 120:
                    job['logs'] = job['logs'][-120:]
            job.update(kwargs)
            job['updated_at'] = datetime.datetime.now().isoformat(timespec='seconds')

    def list_jobs(self):
        with self._jobs_lock:
            items = [dict(j, logs=list(j['logs'][-30:])) for j in self._jobs.values()]
        items.sort(key=lambda x: x['created_at'], reverse=True)
        return items[:25]

    def get_job(self, job_id):
        with self._jobs_lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError(f'任务不存在: {job_id}')
            return dict(job, logs=list(job['logs']))

    def start_batch_generation(self, payload):
        custom_ids = {c['id'] for c in self.list_custom_templates()}
        allowed_tpls = set(TEMPLATE_IDS) | custom_ids
        templates = [t for t in payload.get('templates', ['pipeline_inspection']) if t in allowed_tpls]
        difficulties = [d for d in payload.get('difficulties', ['easy', 'medium', 'hard']) if d in DIFFICULTIES]
        if not templates:
            raise ValueError('请至少选择 1 个场景模板')
        if not difficulties:
            raise ValueError('请至少选择 1 个难度等级')
        seed_start = int(payload.get('seed_start', 100))
        seeds_per_combo = max(1, min(20, int(payload.get('seeds_per_combo', 2))))
        water_preset = str(payload.get('water_preset', 'coastal')).lower()
        if water_preset not in WATER_PRESETS:
            water_preset = 'coastal'
        env_overrides = payload.get('environment')
        include_robot = bool(payload.get('include_robot', True))
        dynamic_target = bool(payload.get('dynamic_target', False))

        total = len(templates) * len(difficulties) * seeds_per_combo
        batch_dir = self._allocate_output_dir('studio-batch', f'{len(templates)}tpl-{total}scenes')
        batch_dir.mkdir(parents=True, exist_ok=False)

        job = self._create_job(
            'batch_generate',
            f'批量生成 ({total} 个场景)',
            meta={'batch_dir': str(batch_dir), 'total': total},
        )

        def worker():
            self._update_job(job['id'], status='running', message=f'准备生成 {total} 个场景...')
            robot_usd = self.resolve_robot_usd() if include_robot else None
            records = []
            done = 0
            passed = 0
            try:
                for tpl in templates:
                    for diff in difficulties:
                        for s_idx in range(seeds_per_combo):
                            base_seed = seed_start + s_idx
                            sub_name = f'{tpl}_{diff}_s{base_seed:04d}'
                            sub_dir = batch_dir / 'scenes' / sub_name
                            placed_ok = False
                            last_err = None
                            for retry in range(6):
                                eff_seed = base_seed + retry * 97
                                try:
                                    spec = self.build_template({
                                        'template': tpl,
                                        'difficulty': diff,
                                        'water_preset': water_preset,
                                        'seed': eff_seed,
                                        'environment': env_overrides,
                                    })
                                    spec['include_robot'] = include_robot
                                    spec['dynamic_target'] = dynamic_target
                                    spec = normalize_studio_spec(spec, self.registry)
                                    layout = solve_layout(spec, self.registry)
                                    scene_path = compose_scene_from_layout(
                                        sub_dir, robot_usd, self.registry, layout, dynamic_target=dynamic_target
                                    )
                                    ver = verify_generated_scene(scene_path, layout)
                                    ep_meta = build_episode_meta(sub_dir, scene_path, layout, spec)
                                    (sub_dir / 'scene_spec.json').write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n')
                                    (sub_dir / 'verification.json').write_text(json.dumps(ver, indent=2, ensure_ascii=False) + '\n')
                                    (sub_dir / 'episode_meta.json').write_text(json.dumps(ep_meta, indent=2, ensure_ascii=False) + '\n')
                                    records.append({
                                        'scene_id': sub_name,
                                        'template': tpl,
                                        'difficulty': diff,
                                        'seed': eff_seed,
                                        'status': 'passed',
                                        'scene_path': str(scene_path),
                                        'path_length_m': ver['reachability']['path_length_m'],
                                        'detour_ratio': ver['reachability']['detour_ratio'],
                                        'placed_asset_count': ver['placed_asset_count'],
                                    })
                                    passed += 1
                                    placed_ok = True
                                    break
                                except Exception as exc:
                                    last_err = str(exc)
                            if not placed_ok:
                                records.append({
                                    'scene_id': sub_name,
                                    'template': tpl,
                                    'difficulty': diff,
                                    'seed': base_seed,
                                    'status': 'failed',
                                    'error': last_err,
                                })
                            done += 1
                            self._update_job(
                                job['id'],
                                progress=round(done / max(1, total), 3),
                                message=f'已完成 {done}/{total} ({sub_name})',
                                log_line=f'[{done}/{total}] {sub_name}: {"通过" if placed_ok else "失败: " + str(last_err)}',
                            )

                summary = {
                    'studio_version': STUDIO_VERSION,
                    'created_at': datetime.datetime.now().isoformat(timespec='seconds'),
                    'batch_dir': str(batch_dir),
                    'total': total,
                    'passed': passed,
                    'failed': total - passed,
                    'templates': templates,
                    'difficulties': difficulties,
                    'water_preset': water_preset,
                    'records': records,
                }
                summary_path = batch_dir / 'batch_summary.json'
                summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n')
                self._update_job(
                    job['id'],
                    status='completed',
                    progress=1.0,
                    message=f'批量生成完成: {passed}/{total} 通过 ({batch_dir.name})',
                    result={
                        'batch_dir': str(batch_dir),
                        'dir_name': batch_dir.name,
                        'passed': passed,
                        'total': total,
                        'summary_url': self._rel_output_url(summary_path),
                    },
                )
            except Exception as exc:
                self._update_job(
                    job['id'],
                    status='failed',
                    error=str(exc),
                    message=f'批量任务异常: {exc}',
                    log_line=traceback.format_exc(),
                )

        threading.Thread(target=worker, daemon=True).start()
        return self.get_job(job['id'])

    def _stop_rtx_worker_locked(self):
        proc = self._rtx_proc
        port = self._rtx_port
        self._rtx_proc = None
        self._rtx_port = None
        if proc is None:
            return
        if proc.poll() is None:
            if port:
                try:
                    req = urllib.request.Request(f'http://127.0.0.1:{port}/shutdown', data=b'{}', method='POST')
                    urllib.request.urlopen(req, timeout=2.5).read()
                except Exception:
                    pass
            try:
                proc.wait(timeout=4.0)
            except Exception:
                proc.kill()

    def stop_rtx_worker(self):
        with self._gpu_lock:
            self._stop_rtx_worker_locked()
        return {'stopped': True}

    def _ensure_rtx_worker_locked(self):
        if self._rtx_proc is not None and self._rtx_proc.poll() is None and self._rtx_port:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{self._rtx_port}/health', timeout=2.0) as resp:
                    if resp.status == 200:
                        return self._rtx_port, True
            except Exception:
                self._stop_rtx_worker_locked()

        cmd = [
            'bash',
            str(ROOT / 'scripts/run_python.sh'),
            str(ROOT / 'scripts/studio_rtx_worker.py'),
            '--idle-timeout',
            '600',
        ]
        proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        port_holder = {'port': None, 'tail': []}
        ready_evt = threading.Event()

        def _drain_stdout():
            for line in proc.stdout:
                clean = line.rstrip()
                if clean:
                    port_holder['tail'].append(clean)
                    if len(port_holder['tail']) > 40:
                        port_holder['tail'] = port_holder['tail'][-40:]
                if '@@STUDIO_RTX_PORT@@' in clean and port_holder['port'] is None:
                    m = re.search(r'@@STUDIO_RTX_PORT@@\s+(\d+)', clean)
                    if m:
                        port_holder['port'] = int(m.group(1))
                        ready_evt.set()
            ready_evt.set()

        threading.Thread(target=_drain_stdout, daemon=True).start()
        ready_evt.wait(timeout=95.0)

        if port_holder['port'] is None or proc.poll() is not None:
            try:
                proc.kill()
            except Exception:
                pass
            tail_txt = '\n'.join(port_holder['tail'][-8:])
            raise RuntimeError(f'启动无头 Isaac Sim 3D 渲染器失败:\n{tail_txt}')

        self._rtx_proc = proc
        self._rtx_port = port_holder['port']
        return self._rtx_port, False

    def preview_3d(self, payload):
        """Render instant 3D RTX underwater preview via keep-warm headless Isaac Sim worker."""
        raw_spec = payload.get('spec') if 'spec' in payload else payload
        spec = normalize_studio_spec(raw_spec, self.registry)
        layout = solve_layout(spec, self.registry, allow_unreachable=True)
        robot_usd = self.resolve_robot_usd() if spec.get('include_robot', True) else None

        cache_root = self.outputs_dir / '.preview_3d_cache'
        cache_root.mkdir(parents=True, exist_ok=True)
        # Prune older cached preview directories so disk stays clean
        existing = sorted(
            (p for p in cache_root.glob('p3d_*') if p.is_dir()),
            key=lambda p: p.stat().st_mtime,
        )
        for old_dir in existing[:-3]:
            shutil.rmtree(old_dir, ignore_errors=True)

        run_tag = f"p3d_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        stage_dir = cache_root / run_tag
        renders_dir = stage_dir / 'renders'
        scene_path = compose_scene_from_layout(
            stage_dir,
            robot_usd,
            self.registry,
            layout,
            dynamic_target=bool(spec.get('dynamic_target', False)),
        )

        with self._gpu_lock:
            port, was_warm = self._ensure_rtx_worker_locked()
            req_body = json.dumps({
                'scene_path': str(scene_path),
                'output_dir': str(renders_dir),
                'width': int(payload.get('width', 960)),
                'height': int(payload.get('height', 540)),
                'subframes': int(payload.get('subframes', 14)),
            }).encode('utf-8')
            req = urllib.request.Request(
                f'http://127.0.0.1:{port}/render',
                data=req_body,
                headers={'Content-Type': 'application/json'},
                method='POST',
            )
            try:
                with urllib.request.urlopen(req, timeout=120.0) as resp:
                    res = json.loads(resp.read().decode('utf-8'))
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode('utf-8', errors='replace')
                raise RuntimeError(f'3D 渲染异常: {err_body}') from exc

        images = [
            {
                'view': item['view'],
                'label': item['label'],
                'url': self._rel_output_url(item['path']),
            }
            for item in res.get('images', [])
        ]
        return {
            'was_warm': was_warm,
            'worker_warm': True,
            'elapsed_s': res.get('elapsed_s', 0.0),
            'turbidity': res.get('turbidity'),
            'images': images,
        }

    def _resolve_output_scene_path(self, scene_ref):
        if not scene_ref:
            raise ValueError('缺少场景路径参数')
        cand = Path(scene_ref)
        if not cand.is_absolute():
            cand = (self.outputs_dir / cand).resolve()
        else:
            cand = cand.resolve()
        if cand.is_dir():
            cand = (cand / 'scene_standard.usda').resolve()
        if not cand.is_relative_to(self.outputs_dir):
            raise PermissionError('仅允许操作 outputs/ 目录下的场景文件')
        if not cand.is_file():
            raise FileNotFoundError(f'场景文件不存在: {cand}')
        return cand

    def open_in_isaac_gui(self, payload):
        scene_path = self._resolve_output_scene_path(payload.get('scene'))
        view = str(payload.get('view', 'overview'))
        if view not in ('overview', 'rov'):
            view = 'overview'
        show_colliders = bool(payload.get('show_colliders', False))

        if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            raise RuntimeError('当前服务端未检测到桌面 DISPLAY/WAYLAND_DISPLAY，请在本地桌面终端运行后再启动 GUI')

        log_path = scene_path.parent / 'isaac_gui.log'
        cmd = [
            'bash',
            str(ROOT / 'scripts/run_python.sh'),
            str(ROOT / 'scripts/open_scene_gui.py'),
            str(scene_path),
            '--view',
            view,
        ]
        if show_colliders:
            cmd.append('--show-colliders')
        stream = log_path.open('a', encoding='utf-8')
        proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            stdout=stream,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        return {
            'status': 'launched',
            'pid': proc.pid,
            'scene': str(scene_path),
            'view': view,
            'log_path': str(log_path),
        }

    def start_gpu_render(self, payload, mode='rtx'):
        scene_path = self._resolve_output_scene_path(payload.get('scene'))
        scene_dir = scene_path.parent
        stamp = datetime.datetime.now().strftime('%H%M%S')

        if mode == 'rtx':
            out_dir = scene_dir / f'rtx_renders_{stamp}'
            title = f'RTX 三视图渲染 ({scene_dir.name})'
            cmd = [
                'bash',
                str(ROOT / 'scripts/run_python.sh'),
                str(ROOT / 'scripts/render_standard_scene_isaac.py'),
                '--scene',
                str(scene_path),
                '--output',
                str(out_dir),
            ]
        elif mode == 'oceansim':
            out_dir = scene_dir / f'oceansim_capture_{stamp}'
            title = f'OceanSim 相机与声呐采样 ({scene_dir.name})'
            cmd = [
                'bash',
                str(ROOT / 'scripts/run_python.sh'),
                str(ROOT / 'scripts/capture_oceansim_sensors.py'),
                '--scene',
                str(scene_path),
                '--output',
                str(out_dir),
            ]
        else:
            raise ValueError(f'未知渲染模式: {mode}')

        job = self._create_job(f'gpu_{mode}', title, meta={'scene': str(scene_path), 'output_dir': str(out_dir)})

        def worker():
            self._update_job(job['id'], message='等待 GPU 渲染锁...')
            with self._gpu_lock:
                self._stop_rtx_worker_locked()
                self._update_job(job['id'], status='running', progress=0.15, message=f'正在运行 {title}...')
                try:
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(ROOT),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1,
                    )
                    for line in proc.stdout:
                        clean = line.rstrip()
                        if clean:
                            self._update_job(job['id'], log_line=clean)
                    rc = proc.wait(timeout=420)
                    if rc != 0:
                        raise RuntimeError(f'子进程退出码 {rc}，请查看任务日志')
                    images = sorted(
                        self._rel_output_url(p)
                        for p in out_dir.rglob('*.png')
                    )
                    self._update_job(
                        job['id'],
                        status='completed',
                        progress=1.0,
                        message=f'{title} 完成 ({len(images)} 张图像)',
                        result={
                            'scene_dir': scene_dir.name,
                            'output_dir': str(out_dir),
                            'images': images,
                        },
                    )
                except Exception as exc:
                    self._update_job(
                        job['id'],
                        status='failed',
                        error=str(exc),
                        message=f'{title} 失败: {exc}',
                    )

        threading.Thread(target=worker, daemon=True).start()
        return self.get_job(job['id'])

    def _inspect_scene_dir(self, d):
        d = Path(d).resolve()
        scene_file = d / 'scene_standard.usda'
        manifest_file = d / 'studio_manifest.json'
        spec_file = d / 'scene_spec.json'
        ver_file = d / 'verification.json'
        layout_file = d / 'scene_layout.json'

        manifest = json.loads(manifest_file.read_text()) if manifest_file.is_file() else {}
        spec = json.loads(spec_file.read_text()) if spec_file.is_file() else None
        ver = json.loads(ver_file.read_text()) if ver_file.is_file() else {}
        layout = json.loads(layout_file.read_text()) if (not manifest and layout_file.is_file()) else {}

        preview_png = None
        for cand_name in ('layout_preview.png', 'preview_2d.png', 'layout.png'):
            if (d / cand_name).is_file():
                preview_png = self._rel_output_url(d / cand_name)
                break

        rtx_images = []
        oceansim_images = []
        for sub in sorted(d.glob('rtx_renders*'), reverse=True):
            if sub.is_dir():
                rtx_images.extend(self._rel_output_url(p) for p in sorted(sub.glob('*.png')))
        for sub in sorted(d.glob('oceansim*'), reverse=True):
            if sub.is_dir():
                oceansim_images.extend(self._rel_output_url(p) for p in sorted(sub.rglob('*.png')))

        mtime = scene_file.stat().st_mtime
        created_at = manifest.get('created_at') or datetime.datetime.fromtimestamp(mtime).isoformat(timespec='seconds')
        seabed = manifest.get('seabed') or layout.get('seabed') or (spec.get('seabed') if spec else {})
        env = manifest.get('environment') or ver.get('environment') or (spec.get('environment') if spec else {})
        reach = manifest.get('reachability') or ver.get('reachability') or layout.get('reachability') or {}

        return {
            'dir_name': d.name,
            'created_at': created_at,
            'mtime': mtime,
            'scene_path': str(scene_file),
            'environment_only_path': str(d / 'environment_only.usda') if (d / 'environment_only.usda').is_file() else None,
            'oceansim_water_yaml_url': self._rel_output_url(d / 'oceansim_water.yaml') if (d / 'oceansim_water.yaml').is_file() else None,
            'episode_meta_url': self._rel_output_url(d / 'episode_meta.json') if (d / 'episode_meta.json').is_file() else None,
            'source_mode': manifest.get('source_mode') or (spec.get('source_mode') if spec else 'legacy'),
            'template': manifest.get('template') or (spec.get('template') if spec else None),
            'difficulty': manifest.get('difficulty') or (spec.get('difficulty') if spec else None),
            'prompt': manifest.get('prompt') or (spec.get('prompt') if spec else None),
            'seed': manifest.get('seed') or (spec.get('seed') if spec else layout.get('seed')),
            'water_preset': manifest.get('water_preset') or ver.get('water_preset') or 'coastal',
            'environment': env,
            'seabed': seabed,
            'reachability': {
                'reachable': reach.get('reachable', True),
                'path_length_m': reach.get('path_length_m'),
                'detour_ratio': reach.get('detour_ratio'),
            },
            'placed_asset_count': manifest.get('placed_asset_count') or ver.get('placed_asset_count'),
            'g1_assembly_count': manifest.get('g1_assembly_count') or ver.get('g1_assembly_count'),
            'preview_url': preview_png,
            'rtx_images': rtx_images,
            'oceansim_images': oceansim_images,
            'spec': spec,
        }

    def list_history(self, limit=36):
        entries = []
        # Prioritize studio-* and scene-* directories, plus any top-level scene dir with scene_standard.usda
        candidates = []
        for child in self.outputs_dir.iterdir():
            if child.name.startswith('.'):
                continue
            if child.is_dir() and (child / 'scene_standard.usda').is_file():
                try:
                    candidates.append((child.stat().st_mtime, child))
                except OSError:
                    continue
        candidates.sort(key=lambda pair: pair[0], reverse=True)
        for _, d in candidates[:limit]:
            try:
                entries.append(self._inspect_scene_dir(d))
            except Exception:
                continue
        return entries

    def resolve_safe_output_file(self, rel_url_path):
        decoded = urllib.parse.unquote(rel_url_path).lstrip('/')
        target = (self.outputs_dir / decoded).resolve()
        if not target.is_relative_to(self.outputs_dir):
            raise PermissionError('非法文件路径访问')
        if not target.is_file():
            raise FileNotFoundError(f'文件不存在: {decoded}')
        return target

    def delete_history_scene(self, payload):
        dir_name = str(payload.get('dir_name') or '').strip()
        if not dir_name or '/' in dir_name or '\\' in dir_name or '..' in dir_name:
            raise ValueError('无效的场景目录名')
        if not dir_name.startswith('studio-'):
            raise PermissionError('仅允许清理通过工作室生成的 studio-* 目录，保护冻结实验数据不被误删')
        target = (self.outputs_dir / dir_name).resolve()
        if not target.is_relative_to(self.outputs_dir) or not target.is_dir():
            raise FileNotFoundError(f'目录不存在: {dir_name}')
        shutil.rmtree(target)
        return {'deleted': dir_name}

    def reload_registry(self):
        with self._dir_lock:
            self.registry = load_asset_registry(self.pack_dir)
        return self.registry

    def get_assets_catalog(self):
        return list_full_asset_catalog(self.registry)

    def import_asset(self, payload):
        with self._dir_lock:
            entry = import_custom_asset(self.pack_dir, payload)
            self.registry = load_asset_registry(self.pack_dir)
        return {'asset': entry, 'catalog': list_full_asset_catalog(self.registry)}

    def delete_asset(self, payload):
        with self._dir_lock:
            res = delete_custom_asset(self.pack_dir, payload.get('id'))
            self.registry = load_asset_registry(self.pack_dir)
        return {**res, 'catalog': list_full_asset_catalog(self.registry)}

    def start_polyhaven_download(self, payload):
        slug_raw = str(payload.get('slug_or_url') or '').strip()
        if not slug_raw:
            raise ValueError('请输入 Poly Haven 模型 ID 或链接')
        job = self._create_job('download_asset', f'下载入库 ({slug_raw[:24]})')

        def worker():
            self._update_job(job['id'], status='running', progress=0.05, message='准备连接 Poly Haven...')
            try:
                def on_prog(p, msg):
                    self._update_job(job['id'], progress=round(float(p), 3), message=msg, log_line=msg)

                entry = download_polyhaven_and_ingest(self.pack_dir, payload, progress_cb=on_prog)
                self.reload_registry()
                self._update_job(
                    job['id'],
                    status='completed',
                    progress=1.0,
                    message=f"已入库: {entry['tags_zh'][0]} ({entry['id']})",
                    result={'asset': entry},
                )
            except Exception as exc:
                self._update_job(
                    job['id'],
                    status='failed',
                    error=str(exc),
                    message=f'下载或转换失败: {exc}',
                )

        threading.Thread(target=worker, daemon=True).start()
        return self.get_job(job['id'])


class StudioHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, service: StudioService):
        self.service = service
        super().__init__(server_address, StudioRequestHandler)


class StudioRequestHandler(http.server.BaseHTTPRequestHandler):
    server_version = 'UnderwaterUSDStudio/0.1'

    def log_message(self, fmt, *args):
        # Keep console clean; log errors or non-polling actions only if needed
        pass

    def _send_json(self, status_code, data):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, file_path: Path, cache=False):
        ctype, _ = mimetypes.guess_type(str(file_path))
        if not ctype:
            if file_path.suffix in ('.usda', '.yaml', '.yml'):
                ctype = 'text/plain; charset=utf-8'
            else:
                ctype = 'application/octet-stream'
        elif ctype.startswith('text/') or ctype in ('application/javascript', 'application/json'):
            ctype += '; charset=utf-8'
        data = file_path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'public, max-age=60' if cache else 'no-cache')
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self):
        length = int(self.headers.get('Content-Length', '0') or '0')
        if length <= 0:
            return {}
        if length > 165 * 1024 * 1024:
            raise ValueError('请求体过大（上限 160 MB，大文件请改用本机路径导入）')
        raw = self.rfile.read(length)
        return json.loads(raw.decode('utf-8'))

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            if path in ('/', '/index.html'):
                return self._send_file(UI_DIR / 'index.html')
            if path.startswith('/static/'):
                rel = path[len('/static/'):]
                target = (UI_DIR / rel).resolve()
                if not target.is_relative_to(UI_DIR.resolve()) or not target.is_file():
                    return self._send_json(404, {'error': '静态资源不存在'})
                return self._send_file(target)

            if path == '/api/meta':
                return self._send_json(200, self.server.service.get_meta())
            if path == '/api/assets':
                return self._send_json(200, self.server.service.get_assets_catalog())
            if path == '/api/history':
                qs = urllib.parse.parse_qs(parsed.query)
                limit = int(qs.get('limit', ['36'])[0])
                return self._send_json(200, {'items': self.server.service.list_history(limit=max(1, min(100, limit)))})
            if path == '/api/jobs':
                return self._send_json(200, {'jobs': self.server.service.list_jobs()})
            if path.startswith('/api/jobs/'):
                job_id = path[len('/api/jobs/'):].strip('/')
                return self._send_json(200, self.server.service.get_job(job_id))
            if path.startswith('/api/files/'):
                rel = path[len('/api/files/'):]
                target = self.server.service.resolve_safe_output_file(rel)
                return self._send_file(target, cache=False)

            return self._send_json(404, {'error': f'未知接口: {path}'})
        except PermissionError as exc:
            return self._send_json(403, {'error': str(exc)})
        except (FileNotFoundError, KeyError) as exc:
            return self._send_json(404, {'error': str(exc)})
        except Exception as exc:
            return self._send_json(500, {'error': str(exc)})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            payload = self._read_json_body()
            svc = self.server.service

            if path == '/api/template-spec':
                spec = svc.build_template(payload)
                return self._send_json(200, {'spec': spec})
            if path == '/api/assets/import':
                return self._send_json(200, svc.import_asset(payload))
            if path == '/api/assets/download-polyhaven':
                return self._send_json(202, {'job': svc.start_polyhaven_download(payload)})
            if path == '/api/assets/delete':
                return self._send_json(200, svc.delete_asset(payload))
            if path == '/api/history/delete':
                return self._send_json(200, svc.delete_history_scene(payload))
            if path == '/api/custom-templates':
                return self._send_json(200, {'template': svc.save_custom_template(payload)})
            if path == '/api/custom-templates/delete':
                return self._send_json(200, svc.delete_custom_template(payload))
            if path == '/api/plan-text':
                return self._send_json(200, svc.plan_from_text(payload))
            if path == '/api/llm/test':
                return self._send_json(200, svc.test_llm(payload))
            if path == '/api/preview':
                return self._send_json(200, svc.preview_layout(payload))
            if path == '/api/preview-3d':
                return self._send_json(200, svc.preview_3d(payload))
            if path == '/api/preview-3d/stop':
                return self._send_json(200, svc.stop_rtx_worker())
            if path == '/api/generate':
                return self._send_json(200, svc.generate_single(payload))
            if path == '/api/generate-batch':
                return self._send_json(202, {'job': svc.start_batch_generation(payload)})
            if path == '/api/actions/open-isaac':
                return self._send_json(200, svc.open_in_isaac_gui(payload))
            if path == '/api/actions/render-isaac':
                return self._send_json(202, {'job': svc.start_gpu_render(payload, mode='rtx')})
            if path == '/api/actions/capture-oceansim':
                return self._send_json(202, {'job': svc.start_gpu_render(payload, mode='oceansim')})

            return self._send_json(404, {'error': f'未知接口: {path}'})
        except PermissionError as exc:
            return self._send_json(403, {'error': str(exc)})
        except FileNotFoundError as exc:
            return self._send_json(404, {'error': str(exc)})
        except (ValueError, RuntimeError) as exc:
            return self._send_json(400, {'error': str(exc)})
        except Exception as exc:
            return self._send_json(500, {'error': str(exc)})
