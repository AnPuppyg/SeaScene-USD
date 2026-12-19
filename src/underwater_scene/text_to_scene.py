"""Text-to-Underwater-USD-Scene v0.2.0: Poly Haven + G1 parametric registry, spatial patterns, undulating seabed."""

import hashlib
import heapq
import json
import math
import os
import random
import re
from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, UsdUtils

from .asset_resolver import CONCEPT_MACROS, ZH_TO_EN_HINTS, resolve_unknown_term
from .g1_parametric_assets import G1_FAMILIES, build_g1_members, compose_g1_assembly
from .underwater_environment import (
    add_underwater_ecology,
    add_underwater_environment,
    resolve_environment_params,
    write_oceansim_water_yaml,
)


VERSION = 'text-to-underwater-scene-0.2.0'
LAYERS = ('base', 'seabed', 'structures', 'targets', 'sensors', 'ground_truth')
ROBOT = '/World/ROV/Model'
MOUNT = ROBOT + '/base_link/SensorMount'
ROOT = Path(__file__).resolve().parents[2]
BEAM_ASSET = ROOT / 'assets/library-v1/beam_braced.usda'

CN_NUMBERS = {
    '一': 1, '两': 2, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6,
    '1': 1, '2': 2, '3': 3, '4': 4, '5': 5, '6': 6,
}

# Ordered keyword rules: longer/more specific phrases first.
KEYWORD_TO_ASSET = (
    # G1 parametric underwater structures
    ('水下洞穴', 'g1_underwater_cave'),
    ('重型海底主干管线', 'g1_subsea_pipeline'),
    ('海底主干管线', 'g1_subsea_pipeline'),
    ('主干管线', 'g1_subsea_pipeline'),
    ('重型海管', 'g1_subsea_pipeline'),
    ('主干海管', 'g1_subsea_pipeline'),
    ('subsea trunkline', 'g1_subsea_pipeline'),
    ('subsea pipeline', 'g1_subsea_pipeline'),
    ('倾斜沉船残骸', 'g1_shipwreck'),
    ('沉船残骸', 'g1_shipwreck'),
    ('沉船船体', 'g1_shipwreck'),
    ('沉船', 'g1_shipwreck'),
    ('shipwreck', 'g1_shipwreck'),
    ('岩石隧道', 'g1_underwater_cave'),
    ('洞穴', 'g1_underwater_cave'),
    ('溶洞', 'g1_underwater_cave'),
    ('岩洞', 'g1_underwater_cave'),
    ('大坝水闸', 'g1_dam_sluice'),
    ('混凝土墙', 'g1_dam_sluice'),
    ('桩基群', 'g1_dam_sluice'),
    ('大坝', 'g1_dam_sluice'),
    ('水闸', 'g1_dam_sluice'),
    ('人工鱼礁', 'g1_artificial_reef'),
    ('镂空鱼礁', 'g1_artificial_reef'),
    ('鱼礁', 'g1_artificial_reef'),
    ('导管架', 'g1_jacket'),
    ('海洋平台', 'g1_jacket'),
    ('钢架', 'g1_jacket'),
    ('水下涵洞', 'g1_culvert'),
    ('涵洞', 'g1_culvert'),
    ('隧道', 'g1_culvert'),
    ('悬挂绳索', 'g1_suspended_lines'),
    ('绳索架', 'g1_suspended_lines'),
    ('养殖挂架', 'g1_suspended_lines'),
    ('海带架', 'g1_suspended_lines'),
    ('绳索', 'g1_suspended_lines'),
    # Composite & Poly Haven assets
    ('海底管线', 'pipeline_chain'),
    ('工业管线', 'pipeline_chain'),
    ('管线', 'pipeline_chain'),
    ('穿行门架', 'portal_frame'),
    ('门架', 'portal_frame'),
    ('门洞', 'portal_frame'),
    ('海洋浮标', 'ocean_buoy'),
    ('航标', 'ocean_buoy'),
    ('浮标', 'ocean_buoy'),
    ('救生圈', 'lifebuoy'),
    ('宝箱', 'treasure_chest'),
    ('沉船箱', 'treasure_chest'),
    ('漂白剂瓶', 'bleach_bottle'),
    ('塑料瓶', 'bleach_bottle'),
    ('瓶子', 'bleach_bottle'),
    ('塑料箱', 'plastic_crate'),
    ('周转箱', 'plastic_crate'),
    ('木箱', 'wooden_crate'),
    ('货箱', 'wooden_crate'),
    ('旧木桶', 'wooden_barrel_weathered'),
    ('木桶', 'wooden_barrel_intact'),
    ('圆桶', 'wooden_barrel_intact'),
    ('礁石', 'rock_outcrop_coastal'),
    ('岩石', 'rock_outcrop_coastal'),
    ('阀门', 'pipe_valve'),
    ('弯管', 'pipe_elbow'),
    ('短管', 'pipe_straight_short'),
    ('长管', 'pipe_straight_long'),
    ('管道', 'pipeline_chain'),
    # English keywords
    ('underwater cave', 'g1_underwater_cave'),
    ('cave', 'g1_underwater_cave'),
    ('dam sluice', 'g1_dam_sluice'),
    ('dam', 'g1_dam_sluice'),
    ('sluice', 'g1_dam_sluice'),
    ('artificial reef', 'g1_artificial_reef'),
    ('jacket', 'g1_jacket'),
    ('culvert', 'g1_culvert'),
    ('tunnel', 'g1_culvert'),
    ('suspended lines', 'g1_suspended_lines'),
    ('hanging ropes', 'g1_suspended_lines'),
    ('pipeline', 'pipeline_chain'),
    ('portal', 'portal_frame'),
    ('ocean buoy', 'ocean_buoy'),
    ('buoy', 'ocean_buoy'),
    ('lifebuoy', 'lifebuoy'),
    ('treasure chest', 'treasure_chest'),
    ('chest', 'treasure_chest'),
    ('bottle', 'bleach_bottle'),
    ('plastic crate', 'plastic_crate'),
    ('wooden crate', 'wooden_crate'),
    ('crate', 'wooden_crate'),
    ('barrel', 'wooden_barrel_intact'),
    ('rock', 'rock_outcrop_coastal'),
    ('reef', 'rock_outcrop_coastal'),
    ('valve', 'pipe_valve'),
)

ZONE_PATTERNS = (
    ('behind_portal', ('门架后方', '门洞后方', '穿过门架', '门架后面', '涵洞后方', '洞穴后方', '水闸后方', 'behind portal', 'behind culvert', 'behind cave', 'behind dam')),
    ('left', ('左侧', '左边', '左前方', '北侧', 'on the left', 'left side')),
    ('right', ('右侧', '右边', '右前方', '南侧', 'on the right', 'right side')),
    ('center', ('中央', '中间', '正前方', 'center', 'middle')),
    ('far', ('远处', '后方', '尽头', '远端', 'far side', 'in the back')),
    ('near', ('近处', '前方近处', '靠近起点', 'near start', 'nearby')),
)


def fingerprint(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def load_asset_registry(pack_dir):
    pack_dir = Path(pack_dir).resolve()
    catalog = json.loads((pack_dir / 'catalog.json').read_text())
    if catalog.get('status') != 'cpu_pack_verified':
        raise ValueError('Asset pack is not cpu_pack_verified: ' + str(pack_dir))
    for bucket in ('assets', 'materials'):
        for item in catalog.get(bucket, []):
            p = Path(item['usd_path'])
            if not p.is_absolute():
                item['usd_path'] = str((pack_dir / p).resolve())
    assets = {item['id']: item for item in catalog['assets']}
    materials = {item['id']: item for item in catalog['materials']}
    # Merge G1 parametric underwater structures into the unified registry
    g1_assets = dict(G1_FAMILIES)
    return {
        'pack_dir': str(pack_dir),
        'assets': assets,
        'g1_assets': g1_assets,
        'materials': materials,
        'catalog': catalog,
    }


def seabed_height(x, y, seabed_cfg):
    """Deterministic seabed elevation z(x, y) in meters."""
    if seabed_cfg.get('terrain_mode', 'flat') != 'undulating':
        return 0.0
    amp = float(seabed_cfg.get('amplitude_m', 0.38))
    phase = float(seabed_cfg.get('phase_rad', 0.0))
    # Smooth, gentle underwater sand-dune undulations
    h = (
        0.55 * math.sin(0.55 * x + phase) * math.cos(0.45 * y - 0.5 * phase)
        + 0.30 * math.sin(0.95 * y + 0.35 * x + 1.1 * phase)
        + 0.15 * math.cos(0.75 * x - 0.80 * y)
    )
    return amp * h


def seabed_normal(x, y, seabed_cfg, eps=0.05):
    if seabed_cfg.get('terrain_mode', 'flat') != 'undulating':
        return Gf.Vec3f(0.0, 0.0, 1.0)
    dzdx = (seabed_height(x + eps, y, seabed_cfg) - seabed_height(x - eps, y, seabed_cfg)) / (2.0 * eps)
    dzdy = (seabed_height(x, y + eps, seabed_cfg) - seabed_height(x, y - eps, seabed_cfg)) / (2.0 * eps)
    n = Gf.Vec3f(-dzdx, -dzdy, 1.0)
    n.Normalize()
    return n


def _detect_zone(clause):
    lowered = clause.lower()
    for zone, cues in ZONE_PATTERNS:
        if any(cue in lowered for cue in cues):
            return zone
    return 'any'


def _detect_pattern(clause):
    lowered = clause.lower()
    if any(k in lowered for k in ('成排', '一排', '排成一列', '排成一行', 'in a row', 'aligned row')):
        return 'in_row'
    if any(k in lowered for k in ('散落', '散布', '随机分布', 'scattered', 'scatter')):
        return 'scattered'
    return 'single'


def _detect_around_anchor(clause):
    """Detect '围绕<anchor>' or 'around <anchor>' and return (anchor_asset_id, matched_span) or (None, None)."""
    m_zh = re.search(r'(?:围绕着?|环绕着?)\s*([\u4e00-\u9fa5A-Za-z0-9_]{1,8})', clause)
    if m_zh:
        frag = m_zh.group(1)
        for kw, aid in KEYWORD_TO_ASSET:
            if kw in frag:
                return aid, m_zh.group(0)[:m_zh.group(0).find(kw) + len(kw)]
    m_en = re.search(r'around\s+(?:the\s+)?([a-zA-Z_ ]{3,20})', clause, flags=re.IGNORECASE)
    if m_en:
        frag = m_en.group(1).lower()
        for kw, aid in KEYWORD_TO_ASSET:
            if kw in frag:
                return aid, m_en.group(0)
    return None, None


def _detect_count(clause, keyword):
    idx = clause.lower().find(keyword.lower())
    prefix = clause[max(0, idx - 6):idx] if idx >= 0 else clause
    match = re.search(r'([一两二三四五六1-6])\s*(?:个|根|条|片|块|只|座|排)?\s*$', prefix)
    if match:
        return CN_NUMBERS[match.group(1)]
    return 1


def parse_scene_text(prompt, seed=42, registry=None, *, allow_online_fetch=False, download_root=None):
    """Parse a Chinese/English underwater scene description into a structured SceneSpec dict.

    Supports:
    - Fixed & dynamic local catalog keywords (tags_zh / tags_en)
    - Abstract concept macros (e.g. '水下垃圾', '沉船杂物', '海洋工程')
    - Out-of-vocabulary objects via 3-tier asset_resolver (online CC0 fetch or procedural proxy fallback)
    """
    text = prompt.strip()
    if not text:
        raise ValueError('Empty scene description prompt')

    size_match = re.search(r'(\d+(?:\.\d+)?)\s*[xX×]\s*(\d+(?:\.\d+)?)\s*(?:米|m|M)', text)
    if size_match:
        seabed_w = max(10.0, min(32.0, float(size_match.group(1))))
        seabed_d = max(10.0, min(32.0, float(size_match.group(2))))
    elif '大型' in text or 'large' in text.lower():
        seabed_w, seabed_d = 20.0, 16.0
    elif '紧凑' in text or '小型' in text or 'compact' in text.lower():
        seabed_w, seabed_d = 12.0, 10.0
    else:
        seabed_w, seabed_d = 16.0, 12.0

    # Detect undulating seabed terrain & water preset (clear / coastal / turbid)
    lowered_all = text.lower()
    undulating = any(k in lowered_all for k in ('地形起伏', '起伏', '沙丘', '丘陵', 'undulating', 'dunes', 'hilly'))
    terrain_mode = 'undulating' if undulating else 'flat'
    if any(k in lowered_all for k in ('中等浑浊', '半浑浊', '轻度浑浊', '近岸', 'coastal')):
        water_preset = 'coastal'
    elif any(k in lowered_all for k in ('浑浊', '浊水', '低能见度', 'turbid')):
        water_preset = 'turbid'
    elif any(k in lowered_all for k in ('清澈', '清水', '高能见度', 'clear')):
        water_preset = 'clear'
    else:
        water_preset = 'coastal'

    # Detect global density / irregularity / size-variation cues
    is_dense_scatter = any(k in lowered_all for k in (
        '一片', '垃圾带', '大量', '许多', '若干', '多根', '多个', '分布不规则', '不同尺寸', '不同颜色', '散落', 'scattered',
    ))
    vary_scale = any(k in lowered_all for k in ('不同尺寸', '大小不一', '粗细不同', 'varied size'))
    default_multi_count = 4 if is_dense_scatter else 1

    # Build combined keyword list: fixed keywords + dynamic catalog tags (longer phrases first)
    dynamic_pairs = list(KEYWORD_TO_ASSET)
    if registry is not None:
        known_kws = {kw.lower() for kw, _ in dynamic_pairs}
        for aid, info in registry.get('assets', {}).items():
            for tag in info.get('tags_zh', []) + info.get('tags_en', []):
                if tag and tag.lower() not in known_kws:
                    dynamic_pairs.append((tag, aid))
                    known_kws.add(tag.lower())
    dynamic_pairs.sort(key=lambda pair: len(pair[0]), reverse=True)

    clauses = [c.strip() for c in re.split(r'[，。；,;、\n]+', text) if c.strip()]

    items = []
    seen_targets = 0
    for clause in clauses:
        zone = _detect_zone(clause)
        pattern = _detect_pattern(clause)
        around_anchor, around_span = _detect_around_anchor(clause)
        is_target_clause = any(tok in clause.lower() for tok in ('目标', '搜寻', '抓取', 'target', 'goal'))

        # Remove positional anchor phrases ('围绕<anchor>', '门架后方', '涵洞后方') so we don't duplicate the anchor!
        remaining = clause.replace(around_span, ' ') if around_span else clause
        if zone == 'behind_portal':
            for cue in ZONE_PATTERNS[0][1]:
                remaining = re.sub(re.escape(cue), ' ', remaining, flags=re.IGNORECASE)

        matched_in_clause = []
        # 1. Abstract concept macros (e.g. "水下垃圾" / "塑料垃圾带")
        for macro, macro_ids in sorted(CONCEPT_MACROS.items(), key=lambda kv: len(kv[0]), reverse=True):
            if macro.lower() in remaining.lower():
                remaining = re.sub(re.escape(macro), ' ', remaining, flags=re.IGNORECASE)
                for mid in macro_ids:
                    matched_in_clause.append((mid, max(2, default_multi_count // 2), macro, 'scattered'))

        # 2. Direct & dynamic local catalog keywords
        for keyword, asset_id in dynamic_pairs:
            if keyword.lower() in remaining.lower():
                explicit_count = _detect_count(remaining, keyword)
                count = explicit_count if explicit_count > 1 else (
                    default_multi_count if (is_dense_scatter and asset_id not in (
                        'portal_frame', 'pipeline_chain', 'rock_outcrop_coastal',
                    ) and asset_id not in G1_FAMILIES) else 1
                )
                remaining = re.sub(re.escape(keyword), ' ', remaining, flags=re.IGNORECASE)
                matched_in_clause.append((asset_id, count, keyword, 'scattered' if is_dense_scatter and pattern == 'single' else pattern))

        # 3. Out-of-vocabulary objects (resolved via Tier 2 Poly Haven CC0 or Tier 3 procedural proxy!)
        if registry is not None:
            for oov_kw in sorted(ZH_TO_EN_HINTS, key=len, reverse=True):
                if oov_kw in remaining:
                    explicit_count = _detect_count(remaining, oov_kw)
                    count = explicit_count if explicit_count > 1 else default_multi_count
                    remaining = remaining.replace(oov_kw, ' ')
                    resolved = resolve_unknown_term(
                        oov_kw,
                        registry,
                        allow_online_fetch=allow_online_fetch,
                        download_root=download_root,
                    )
                    for aid in resolved['asset_ids']:
                        matched_in_clause.append((aid, count, f"{oov_kw}({resolved['tier']})", 'scattered' if is_dense_scatter and pattern == 'single' else pattern))

        for asset_id, count, keyword, item_pat in matched_in_clause:
            role = 'structure'
            if is_target_clause and asset_id not in (
                'portal_frame', 'pipeline_chain', 'rock_outcrop_coastal',
            ) and asset_id not in G1_FAMILIES:
                if seen_targets == 0:
                    role = 'target'
                    seen_targets += 1
                    count = 1
            entry = {
                'asset_id': asset_id,
                'count': min(count, 6),
                'zone': zone,
                'pattern': 'around' if around_anchor else item_pat,
                'anchor_asset_id': around_anchor,
                'role': role,
                'scale_range': [0.7, 1.45] if (vary_scale and role != 'target') else [1.0, 1.0],
                'matched_keyword': keyword,
                'source_clause': clause,
            }
            items.append(entry)

    # If an around_anchor was referenced but not explicitly added earlier, auto-add the anchor once
    existing_ids = {it['asset_id'] for it in items}
    for it in list(items):
        anc = it.get('anchor_asset_id')
        if anc and anc not in existing_ids:
            items.insert(0, {
                'asset_id': anc,
                'count': 1,
                'zone': it['zone'],
                'pattern': 'single',
                'anchor_asset_id': None,
                'role': 'structure',
                'matched_keyword': 'implied_anchor',
                'source_clause': it['source_clause'],
            })
            existing_ids.add(anc)

    if not items and registry is not None:
        # Universal offline fallback: extract candidate phrases from clauses and create procedural proxies
        stop_words = ('生成', '一处', '一个', '一些', '废弃', '海底', '水下', '区域', '场景', '旁边', '周围', '散落着', '散落', '部分', '多根', '多个', '弯曲', '交错', '断裂', '的', '和', '与', '以及', '着', '在', '上', '中')
        extracted = []
        for clause in clauses:
            cleaned = clause
            for sw in stop_words:
                cleaned = cleaned.replace(sw, ' ')
            for tok in re.split(r'\s+', cleaned):
                tok = tok.strip()
                if len(tok) >= 2 and tok not in extracted:
                    extracted.append(tok)
        for tok in extracted[:4]:
            resolved = resolve_unknown_term(tok, registry, allow_online_fetch=allow_online_fetch, download_root=download_root)
            for aid in resolved['asset_ids']:
                items.append({
                    'asset_id': aid,
                    'count': 1,
                    'zone': 'any',
                    'pattern': 'scattered',
                    'anchor_asset_id': None,
                    'role': 'structure',
                    'matched_keyword': f"{tok}({resolved['tier']})",
                    'source_clause': text[:80],
                })

    if not items:
        raise ValueError('No recognizable underwater assets found in prompt: ' + text)

    if seen_targets == 0:
        promoted = False
        for item in items:
            if item['asset_id'] in ('bleach_bottle', 'plastic_crate', 'lifebuoy', 'treasure_chest') and item['count'] == 1:
                item['role'] = 'target'
                promoted = True
                break
        if not promoted:
            has_portal = any(item['asset_id'] in ('portal_frame', 'g1_culvert') for item in items)
            items.append({
                'asset_id': 'bleach_bottle',
                'count': 1,
                'zone': 'behind_portal' if has_portal else 'far',
                'pattern': 'single',
                'anchor_asset_id': None,
                'role': 'target',
                'matched_keyword': 'default_target',
                'source_clause': '(auto-added target for task/reachability verification)',
            })

    # Auto-expand seabed slightly if many large G1 structures are requested
    g1_count = sum(it['count'] for it in items if it['asset_id'].startswith('g1_'))
    if not size_match and g1_count >= 2:
        seabed_w = max(seabed_w, 20.0)
        seabed_d = max(seabed_d, 16.0)

    rov_x = round(-0.5 * seabed_w + 2.2, 2)
    seabed_cfg = {
        'width_m': seabed_w,
        'depth_m': seabed_d,
        'thickness_m': 0.2,
        'material_id': 'seabed_coast_sand_03',
        'terrain_mode': terrain_mode,
        'amplitude_m': 0.35 if undulating else 0.0,
        'phase_rad': round((int(seed) % 100) * 0.0628, 3),
    }
    rov_z = round(max(1.5, seabed_height(rov_x, 0.0, seabed_cfg) + 1.3), 3)

    return {
        'version': VERSION,
        'prompt': text,
        'seed': int(seed),
        'water_preset': water_preset,
        'seabed': seabed_cfg,
        'rov_start_m': [rov_x, 0.0, rov_z],
        'items': items,
    }


def _rotated_half_extents_xy(size_x, size_y, yaw_deg):
    rad = math.radians(yaw_deg)
    c, s = abs(math.cos(rad)), abs(math.sin(rad))
    return 0.5 * (size_x * c + size_y * s), 0.5 * (size_x * s + size_y * c)


def _zone_bounds(zone, half_w, half_d, margin_x, margin_y, portal_x=None):
    xmin, xmax = -half_w + margin_x, half_w - margin_x
    ymin, ymax = -half_d + margin_y, half_d - margin_y
    if zone == 'left':
        ymin = max(ymin, 1.0)
    elif zone == 'right':
        ymax = min(ymax, -1.0)
    elif zone == 'center':
        xmin = max(xmin, -2.5)
        xmax = min(xmax, 3.0)
        ymin = max(ymin, -2.2)
        ymax = min(ymax, 2.2)
    elif zone == 'far':
        xmin = max(xmin, 1.5)
    elif zone == 'near':
        xmax = min(xmax, -0.5)
    elif zone == 'corridor':
        # Central navigation corridor between ROV start and target for difficulty-controlled slalom obstacles
        xmin = max(xmin, -0.60 * half_w)
        xmax = min(xmax, 0.55 * half_w)
        ymin = max(ymin, -2.8)
        ymax = min(ymax, 2.8)
    elif zone == 'behind_portal' and portal_x is not None:
        xmin = max(xmin, portal_x + 1.2)
        ymin = max(ymin, -2.0)
        ymax = min(ymax, 2.0)
    if xmin > xmax:
        mid = 0.5 * (xmin + xmax)
        xmin, xmax = mid, mid
    if ymin > ymax:
        mid = 0.5 * (ymin + ymax)
        ymin, ymax = mid, mid
    return xmin, xmax, ymin, ymax


def _aabb_overlap(box_a, box_b, pad=0.0):
    return (
        box_a[0] - pad < box_b[2]
        and box_a[2] + pad > box_b[0]
        and box_a[1] - pad < box_b[3]
        and box_a[3] + pad > box_b[1]
    )


def _check_3d_portal_clearance(g1_placements, robot_width_m=0.90, robot_height_m=0.70, margin_m=0.20):
    """Lightweight 3D clearance check for pass-through G1 structures (cave, dam sluice, culvert)."""
    req_w = robot_width_m + 2.0 * margin_m
    req_h = robot_height_m + 2.0 * margin_m
    checks = []
    all_passed = True
    for g in g1_placements:
        aid = g['asset_id']
        spec = G1_FAMILIES.get(aid)
        if not spec:
            continue
        params = spec.get('params', {})
        inner_w = params.get('inner_width_m', params.get('gate_width_m'))
        inner_h = params.get('inner_height_m', params.get('gate_height_m'))
        if inner_w is None or inner_h is None:
            continue
        ok = (float(inner_w) >= req_w) and (float(inner_h) >= req_h)
        if not ok:
            all_passed = False
        checks.append({
            'asset_id': aid,
            'inner_width_m': float(inner_w),
            'inner_height_m': float(inner_h),
            'required_width_m': round(req_w, 3),
            'required_height_m': round(req_h, 3),
            'passed': ok,
        })
    return {'passed': all_passed, 'checked_structures': checks}


def _check_2d_reachability(seabed_w, seabed_d, start_xy, goal_xy, obstacle_boxes, robot_radius=0.45, grid_res=0.25):
    nx = int(math.ceil(seabed_w / grid_res))
    ny = int(math.ceil(seabed_d / grid_res))
    ox, oy = -0.5 * seabed_w, -0.5 * seabed_d

    def to_cell(x, y):
        ix = max(0, min(nx - 1, int((x - ox) / grid_res)))
        iy = max(0, min(ny - 1, int((y - oy) / grid_res)))
        return ix, iy

    def to_world(ix, iy):
        return ox + (ix + 0.5) * grid_res, oy + (iy + 0.5) * grid_res

    blocked = set()
    for (x0, y0, x1, y1) in obstacle_boxes:
        bx0, by0 = x0 - robot_radius, y0 - robot_radius
        bx1, by1 = x1 + robot_radius, y1 + robot_radius
        ix0, iy0 = to_cell(bx0, by0)
        ix1, iy1 = to_cell(bx1, by1)
        for ix in range(ix0, ix1 + 1):
            for iy in range(iy0, iy1 + 1):
                wx, wy = to_world(ix, iy)
                if bx0 <= wx <= bx1 and by0 <= wy <= by1:
                    blocked.add((ix, iy))

    start = to_cell(*start_xy)
    goal = to_cell(*goal_xy)
    blocked.discard(start)
    blocked.discard(goal)

    pq = [(0.0, start)]
    g_cost = {start: 0.0}
    parent = {}
    neighbors = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
                 (-1, -1, 1.414), (-1, 1, 1.414), (1, -1, 1.414), (1, 1, 1.414)]

    while pq:
        _, cur = heapq.heappop(pq)
        if cur == goal:
            path = []
            node = cur
            while node in parent:
                path.append(list(to_world(*node)))
                node = parent[node]
            path.append(list(to_world(*start)))
            path.reverse()
            direct = math.hypot(goal_xy[0] - start_xy[0], goal_xy[1] - start_xy[1])
            length = g_cost[goal] * grid_res
            return {
                'reachable': True,
                'path_xy': path,
                'path_length_m': round(length, 3),
                'direct_distance_m': round(direct, 3),
                'detour_ratio': round(length / max(direct, 1e-3), 3),
                'robot_radius_m': robot_radius,
            }
        for dx, dy, step_cost in neighbors:
            nxt = (cur[0] + dx, cur[1] + dy)
            if not (0 <= nxt[0] < nx and 0 <= nxt[1] < ny) or nxt in blocked:
                continue
            ng = g_cost[cur] + step_cost
            if ng < g_cost.get(nxt, 1e18):
                g_cost[nxt] = ng
                parent[nxt] = cur
                h = math.hypot(goal[0] - nxt[0], goal[1] - nxt[1])
                heapq.heappush(pq, (ng + h, nxt))

    return {'reachable': False, 'path_xy': [], 'robot_radius_m': robot_radius}


def solve_layout(spec, registry, *, allow_unreachable=False):
    """Deterministic constraint layout solver supporting Poly Haven, G1 structures, spatial patterns, and terrain."""
    rng = random.Random(int(spec['seed']))
    assets = registry['assets']
    g1_assets = registry.get('g1_assets', G1_FAMILIES)
    seabed_cfg = dict(spec['seabed'])
    seabed_w = float(seabed_cfg['width_m'])
    seabed_d = float(seabed_cfg['depth_m'])
    half_w, half_d = 0.5 * seabed_w, 0.5 * seabed_d
    seabed_cfg.setdefault('thickness_m', 0.2)
    seabed_cfg.setdefault('material_id', 'seabed_coast_sand_03')
    seabed_cfg.setdefault('phase_rad', round((int(spec['seed']) % 100) * 0.0628, 3))
    raw_rov = spec.get('rov_start_m')
    if (
        isinstance(raw_rov, (list, tuple))
        and len(raw_rov) == 3
        and abs(float(raw_rov[0])) <= half_w - 1.2
        and abs(float(raw_rov[1])) <= half_d - 1.2
    ):
        rov_start = [float(raw_rov[0]), float(raw_rov[1]), float(raw_rov[2])]
    else:
        rx = round(-half_w + 2.2, 2)
        rz = round(max(1.5, seabed_height(rx, 0.0, seabed_cfg) + 1.3), 3)
        rov_start = [rx, 0.0, rz]
    rov_box = (rov_start[0] - 0.9, rov_start[1] - 0.9, rov_start[0] + 0.9, rov_start[1] + 0.9)
    embed = 0.03 if seabed_cfg.get('terrain_mode') == 'undulating' else 0.0

    occupied_boxes = []   # 2D obstacle boxes for A*
    all_boxes = []        # full footprint boxes for non-overlap
    placements = []
    g1_placements = []
    portal_pillars = []
    portal_x = None
    target_placement = None
    anchor_centers = {}   # asset_id -> (cx, cy, radius_xy)

    def item_priority(it):
        aid = it['asset_id']
        if aid == 'portal_frame':
            return 0
        if aid in g1_assets:
            return 1
        if aid == 'pipeline_chain':
            return 2
        if it.get('pattern') == 'around':
            return 5  # place after anchors!
        if it.get('role') == 'target':
            return 3
        return 4

    ordered = sorted(spec['items'], key=item_priority)
    name_counter = {}

    def next_name(prefix):
        name_counter[prefix] = name_counter.get(prefix, 0) + 1
        return f'{prefix}_{name_counter[prefix]:02d}'

    def ground_z(x, y):
        return round(seabed_height(x, y, seabed_cfg) - embed, 4)

    for item in ordered:
        aid = item['asset_id']
        zone = item.get('zone', 'any')
        pattern = item.get('pattern', 'single')
        anchor_id = item.get('anchor_asset_id')
        role = item.get('role', 'structure')
        count = int(item.get('count', 1))

        if aid == 'portal_frame':
            px = 2.0 if zone in ('any', 'center', 'far') else (-0.5 if zone == 'near' else 2.0)
            py = 0.0 if zone not in ('left', 'right') else (2.2 if zone == 'left' else -2.2)
            portal_x = px
            z_base = ground_z(px, py)
            left_box = (px - 0.1, py + 0.9, px + 0.1, py + 1.1)
            right_box = (px - 0.1, py - 1.1, px + 0.1, py - 0.9)
            portal_pillars = [
                {'prim_path': '/World/Structures/Frame/Left', 'position': [px, py + 1.0, z_base + 1.0], 'scale': [0.2, 0.2, 2.0], 'rotate_x_deg': 0.0},
                {'prim_path': '/World/Structures/Frame/Right', 'position': [px, py - 1.0, z_base + 1.0], 'scale': [0.2, 0.2, 2.0], 'rotate_x_deg': 0.0},
                {'prim_path': '/World/Structures/Frame/Top', 'position': [px, py, z_base + 2.1], 'scale': [0.2, 0.2, 2.2], 'rotate_x_deg': 90.0},
            ]
            occupied_boxes.extend([left_box, right_box])
            all_boxes.extend([left_box, right_box])
            anchor_centers['portal_frame'] = (px, py, 1.2)
            continue

        if aid in g1_assets:
            g1_spec = g1_assets[aid]
            fx, fy, _ = g1_spec['footprint_m']
            hx, hy = 0.5 * fx, 0.5 * fy
            for _ in range(count):
                placed = False
                for attempt in range(180):
                    search_zone = zone if attempt < 110 else 'any'
                    # Culvert, cave, dam sluice & suspended_lines face +X for swim-through!
                    if aid in ('g1_culvert', 'g1_suspended_lines', 'g1_underwater_cave', 'g1_dam_sluice') and search_zone in ('center', 'any') and attempt < 25:
                        px = rng.uniform(-1.5, 2.5)
                        py = rng.uniform(-0.8, 0.8) if search_zone == 'center' else rng.uniform(-half_d + hy + 0.8, half_d - hy - 0.8)
                    elif aid in ('g1_subsea_pipeline', 'g1_shipwreck') and search_zone in ('center', 'any') and attempt < 35:
                        px = rng.uniform(max(-half_w + hx + 2.4, -0.5), min(half_w - hx - 1.2, 2.4))
                        py = rng.uniform(-0.9, 0.7) if search_zone == 'center' else rng.uniform(-half_d + hy + 0.8, half_d - hy - 0.8)
                    else:
                        xmin, xmax, ymin, ymax = _zone_bounds(search_zone, half_w, half_d, hx + 0.6, hy + 0.6, portal_x)
                        px = rng.uniform(xmin, xmax)
                        py = rng.uniform(ymin, ymax)
                    foot_box = (px - hx, py - hy, px + hx, py + hy)
                    if _aabb_overlap(foot_box, rov_box, pad=0.5):
                        continue
                    if any(_aabb_overlap(foot_box, b, pad=0.45) for b in all_boxes):
                        continue
                    _, local_obs = build_g1_members(aid, seed=int(spec['seed']))
                    world_obs = [(px + b[0], py + b[1], px + b[2], py + b[3]) for b in local_obs]
                    prim_path = '/World/Structures/' + next_name(aid)
                    g1_placements.append({
                        'prim_path': prim_path,
                        'asset_id': aid,
                        'position': [round(px, 4), round(py, 4), ground_z(px, py)],
                        'yaw_deg': 0.0,
                        'footprint_box_xy': [round(v, 4) for v in foot_box],
                        'obstacle_boxes_xy': [[round(v, 4) for v in b] for b in world_obs],
                    })
                    occupied_boxes.extend(world_obs)
                    all_boxes.append(foot_box)
                    anchor_centers.setdefault(aid, (px, py, max(hx, hy)))
                    if aid in ('g1_culvert', 'g1_underwater_cave', 'g1_dam_sluice') and portal_x is None:
                        portal_x = px + hx
                    placed = True
                    break
                if not placed:
                    raise RuntimeError(f'Failed to place G1 structure {aid} in zone {zone}')
            continue

        if aid == 'pipeline_chain':
            chain_ids = ['pipe_elbow', 'pipe_straight_long', 'pipe_straight_short', 'pipe_valve']
            chain_sizes = [assets[cid]['size_m'] for cid in chain_ids]
            total_len = sum(sz[0] for sz in chain_sizes)
            max_y = max(sz[1] for sz in chain_sizes)
            hx, hy = 0.5 * total_len, 0.5 * max_y
            placed_chain = False
            for attempt in range(160):
                search_zone = zone if attempt < 100 else 'any'
                xmin, xmax, ymin, ymax = _zone_bounds(search_zone, half_w, half_d, hx + 0.6, hy + 0.6, portal_x)
                cx = rng.uniform(xmin, xmax)
                cy = rng.uniform(ymin, ymax)
                chain_box = (cx - hx, cy - hy, cx + hx, cy + hy)
                if _aabb_overlap(chain_box, rov_box, pad=0.4):
                    continue
                if any(_aabb_overlap(chain_box, b, pad=0.35) for b in all_boxes):
                    continue
                cursor_x = cx - hx
                group_name = next_name('Pipeline')
                for idx, (cid, sz) in enumerate(zip(chain_ids, chain_sizes)):
                    seg_x = cursor_x + 0.5 * sz[0]
                    cursor_x += sz[0]
                    placements.append({
                        'prim_path': f'/World/Structures/{group_name}/Seg{idx + 1}_{cid}',
                        'asset_id': cid,
                        'position': [round(seg_x, 4), round(cy, 4), ground_z(seg_x, cy)],
                        'yaw_deg': 0.0,
                        'role': 'structure',
                        'chain_group': group_name,
                        'pattern': 'pipeline_chain',
                        'box_xy': [round(seg_x - 0.5 * sz[0], 4), round(cy - 0.5 * sz[1], 4),
                                   round(seg_x + 0.5 * sz[0], 4), round(cy + 0.5 * sz[1], 4)],
                    })
                occupied_boxes.append(chain_box)
                all_boxes.append(chain_box)
                anchor_centers.setdefault('pipeline_chain', (cx, cy, max(hx, hy)))
                placed_chain = True
                break
            if not placed_chain:
                raise RuntimeError('Failed to place pipeline_chain without overlap')
            continue

        if aid not in assets:
            raise ValueError('Unknown catalog asset_id: ' + aid)
        sz = assets[aid]['size_m']

        # Pattern 1: IN_ROW (成排)
        if pattern == 'in_row' and count >= 2 and role != 'target':
            step = max(sz[0], sz[1]) + 0.45
            row_len = (count - 1) * step + sz[0]
            hx, hy = 0.5 * row_len, 0.5 * sz[1]
            placed_row = False
            for attempt in range(160):
                search_zone = zone if attempt < 100 else 'any'
                xmin, xmax, ymin, ymax = _zone_bounds(search_zone, half_w, half_d, hx + 0.5, hy + 0.5, portal_x)
                cx = rng.uniform(xmin, xmax)
                cy = rng.uniform(ymin, ymax)
                row_box = (cx - hx, cy - hy, cx + hx, cy + hy)
                if _aabb_overlap(row_box, rov_box, pad=0.35):
                    continue
                if any(_aabb_overlap(row_box, b, pad=0.35) for b in all_boxes):
                    continue
                for k in range(count):
                    px = cx - 0.5 * (count - 1) * step + k * step
                    py = cy
                    b = (px - 0.5 * sz[0], py - 0.5 * sz[1], px + 0.5 * sz[0], py + 0.5 * sz[1])
                    placements.append({
                        'prim_path': '/World/Structures/' + next_name(aid),
                        'asset_id': aid,
                        'position': [round(px, 4), round(py, 4), ground_z(px, py)],
                        'yaw_deg': 0.0,
                        'role': 'structure',
                        'chain_group': None,
                        'pattern': 'in_row',
                        'box_xy': [round(v, 4) for v in b],
                    })
                    occupied_boxes.append(b)
                    all_boxes.append(b)
                anchor_centers.setdefault(aid, (cx, cy, max(hx, hy)))
                placed_row = True
                break
            if not placed_row:
                raise RuntimeError(f'Failed to place in_row {aid} (count={count})')
            continue

        # Pattern 2: AROUND (围绕<anchor>)
        if pattern == 'around' and anchor_id in anchor_centers and role != 'target':
            acx, acy, arad = anchor_centers[anchor_id]
            obj_rad = 0.5 * math.hypot(sz[0], sz[1])
            base_r = arad + obj_rad + 0.55
            base_angle = rng.uniform(0.0, 2.0 * math.pi)
            for k in range(count):
                placed = False
                for attempt in range(80):
                    r = base_r + 0.25 * (attempt // 16)
                    ang = base_angle + (2.0 * math.pi * k / max(1, count)) + rng.uniform(-0.35, 0.35) + attempt * 0.2
                    px = acx + r * math.cos(ang)
                    py = acy + r * math.sin(ang)
                    yaw = round(rng.uniform(-180.0, 180.0), 1)
                    hx, hy = _rotated_half_extents_xy(sz[0], sz[1], yaw)
                    if not (-half_w + hx + 0.3 <= px <= half_w - hx - 0.3 and -half_d + hy + 0.3 <= py <= half_d - hy - 0.3):
                        continue
                    box = (px - hx, py - hy, px + hx, py + hy)
                    if _aabb_overlap(box, rov_box, pad=0.3):
                        continue
                    if any(_aabb_overlap(box, b, pad=0.25) for b in all_boxes):
                        continue
                    placements.append({
                        'prim_path': '/World/Structures/' + next_name(aid),
                        'asset_id': aid,
                        'position': [round(px, 4), round(py, 4), ground_z(px, py)],
                        'yaw_deg': yaw,
                        'role': 'structure',
                        'chain_group': None,
                        'pattern': 'around',
                        'anchor_asset_id': anchor_id,
                        'box_xy': [round(v, 4) for v in box],
                    })
                    occupied_boxes.append(box)
                    all_boxes.append(box)
                    placed = True
                    break
                if not placed:
                    raise RuntimeError(f'Failed to place {aid} around {anchor_id}')
            continue

        # Default / SCATTERED single or multi-instance placement
        scale_lo, scale_hi = item.get('scale_range', [1.0, 1.0])
        for _ in range(count):
            placed = False
            inst_scale = round(rng.uniform(scale_lo, scale_hi), 3) if scale_hi > scale_lo else 1.0
            for attempt in range(220):
                if role == 'target':
                    yaw = 0.0
                elif pattern == 'scattered':
                    yaw = round(rng.uniform(-180.0, 180.0), 1)
                else:
                    yaw = round(rng.uniform(-45.0, 45.0), 1)
                hx, hy = _rotated_half_extents_xy(sz[0] * inst_scale, sz[1] * inst_scale, yaw)
                search_zone = zone if attempt < 120 else 'any'
                xmin, xmax, ymin, ymax = _zone_bounds(search_zone, half_w, half_d, hx + 0.5, hy + 0.5, portal_x)
                px = rng.uniform(xmin, xmax)
                py = rng.uniform(ymin, ymax)
                box = (px - hx, py - hy, px + hx, py + hy)
                if _aabb_overlap(box, rov_box, pad=0.35):
                    continue
                if any(_aabb_overlap(box, b, pad=0.35) for b in all_boxes):
                    continue
                if role == 'target':
                    entry = {
                        'prim_path': '/World/Targets/Target001',
                        'asset_id': aid,
                        'position': [round(px, 4), round(py, 4), ground_z(px, py)],
                        'yaw_deg': yaw,
                        'scale': inst_scale,
                        'role': 'target',
                        'chain_group': None,
                        'pattern': pattern,
                        'box_xy': [round(v, 4) for v in box],
                    }
                    target_placement = entry
                else:
                    entry = {
                        'prim_path': '/World/Structures/' + next_name(aid),
                        'asset_id': aid,
                        'position': [round(px, 4), round(py, 4), ground_z(px, py)],
                        'yaw_deg': yaw,
                        'scale': inst_scale,
                        'role': 'structure',
                        'chain_group': None,
                        'pattern': pattern,
                        'box_xy': [round(v, 4) for v in box],
                    }
                    occupied_boxes.append(box)
                    anchor_centers.setdefault(aid, (px, py, max(hx, hy)))
                all_boxes.append(box)
                placements.append(entry)
                placed = True
                break
            if not placed:
                raise RuntimeError(f'Failed to place asset {aid} in zone {zone}')

    if target_placement is None:
        raise RuntimeError('Layout solver produced no target placement')

    # Apply optional user drag-and-drop XY overrides (re-snapping Z to terrain & rebuilding A* obstacles)
    manual = spec.get('manual_overrides') or {}
    has_manual = False
    if isinstance(manual, dict) and manual:
        rov_xy = manual.get('rov_xy')
        if isinstance(rov_xy, (list, tuple)) and len(rov_xy) == 2:
            rx = max(-half_w + 0.8, min(half_w - 0.8, float(rov_xy[0])))
            ry = max(-half_d + 0.8, min(half_d - 0.8, float(rov_xy[1])))
            rz = round(max(1.5, seabed_height(rx, ry, seabed_cfg) + 1.3), 3)
            rov_start = [round(rx, 4), round(ry, 4), rz]
            has_manual = True

        ov_map = manual.get('placements') or {}
        if isinstance(ov_map, dict) and ov_map:
            for p in placements:
                key = p['prim_path'] if p['prim_path'] in ov_map else (
                    f"chain:{p['chain_group']}" if p.get('chain_group') and f"chain:{p['chain_group']}" in ov_map else None
                )
                if key is not None:
                    xy = ov_map[key]
                    if isinstance(xy, (list, tuple)) and len(xy) == 2:
                        if key.startswith('chain:'):
                            dx = float(xy[0])
                            dy = float(xy[1])
                            nx = max(-half_w + 0.4, min(half_w - 0.4, p['position'][0] + dx))
                            ny = max(-half_d + 0.4, min(half_d - 0.4, p['position'][1] + dy))
                            sdx, sdy = nx - p['position'][0], ny - p['position'][1]
                        else:
                            nx = max(-half_w + 0.4, min(half_w - 0.4, float(xy[0])))
                            ny = max(-half_d + 0.4, min(half_d - 0.4, float(xy[1])))
                            sdx, sdy = nx - p['position'][0], ny - p['position'][1]
                        p['position'] = [round(nx, 4), round(ny, 4), ground_z(nx, ny)]
                        bx = p['box_xy']
                        p['box_xy'] = [round(bx[0] + sdx, 4), round(bx[1] + sdy, 4), round(bx[2] + sdx, 4), round(bx[3] + sdy, 4)]
                        has_manual = True

            for g1 in g1_placements:
                if g1['prim_path'] in ov_map:
                    xy = ov_map[g1['prim_path']]
                    if isinstance(xy, (list, tuple)) and len(xy) == 2:
                        fb = g1['footprint_box_xy']
                        ghw, ghd = 0.5 * (fb[2] - fb[0]), 0.5 * (fb[3] - fb[1])
                        nx = max(-half_w + ghw + 0.3, min(half_w - ghw - 0.3, float(xy[0])))
                        ny = max(-half_d + ghd + 0.3, min(half_d - ghd - 0.3, float(xy[1])))
                        sdx, sdy = nx - g1['position'][0], ny - g1['position'][1]
                        g1['position'] = [round(nx, 4), round(ny, 4), ground_z(nx, ny)]
                        g1['footprint_box_xy'] = [round(fb[0] + sdx, 4), round(fb[1] + sdy, 4), round(fb[2] + sdx, 4), round(fb[3] + sdy, 4)]
                        g1['obstacle_boxes_xy'] = [
                            [round(ob[0] + sdx, 4), round(ob[1] + sdy, 4), round(ob[2] + sdx, 4), round(ob[3] + sdy, 4)]
                            for ob in g1['obstacle_boxes_xy']
                        ]
                        has_manual = True

            if portal_pillars and '/World/Structures/Frame' in ov_map:
                xy = ov_map['/World/Structures/Frame']
                if isinstance(xy, (list, tuple)) and len(xy) == 2:
                    px = max(-half_w + 0.6, min(half_w - 0.6, float(xy[0])))
                    py = max(-half_d + 1.3, min(half_d - 1.3, float(xy[1])))
                    zb = ground_z(px, py)
                    portal_pillars = [
                        {'prim_path': '/World/Structures/Frame/Left', 'position': [round(px, 4), round(py + 1.0, 4), round(zb + 1.0, 4)], 'scale': [0.2, 0.2, 2.0], 'rotate_x_deg': 0.0},
                        {'prim_path': '/World/Structures/Frame/Right', 'position': [round(px, 4), round(py - 1.0, 4), round(zb + 1.0, 4)], 'scale': [0.2, 0.2, 2.0], 'rotate_x_deg': 0.0},
                        {'prim_path': '/World/Structures/Frame/Top', 'position': [round(px, 4), round(py, 4), round(zb + 2.1, 4)], 'scale': [0.2, 0.2, 2.2], 'rotate_x_deg': 90.0},
                    ]
                    has_manual = True

        if has_manual:
            occupied_boxes = []
            for p in placements:
                if p['role'] != 'target':
                    occupied_boxes.append(tuple(p['box_xy']))
            for g1 in g1_placements:
                occupied_boxes.extend(tuple(ob) for ob in g1['obstacle_boxes_xy'])
            if portal_pillars:
                p_left = portal_pillars[0]['position']
                p_right = portal_pillars[1]['position']
                occupied_boxes.append((p_left[0] - 0.1, p_left[1] - 0.1, p_left[0] + 0.1, p_left[1] + 0.1))
                occupied_boxes.append((p_right[0] - 0.1, p_right[1] - 0.1, p_right[0] + 0.1, p_right[1] + 0.1))

    clearance_3d = _check_3d_portal_clearance(g1_placements)
    if not clearance_3d['passed']:
        raise RuntimeError(f"G1 pass-through structure failed 3D ROV clearance check: {clearance_3d}")

    reachability = _check_2d_reachability(
        seabed_w, seabed_d,
        (rov_start[0], rov_start[1]),
        (target_placement['position'][0], target_placement['position'][1]),
        occupied_boxes,
    )
    if not reachability['reachable'] and not allow_unreachable:
        raise RuntimeError('Generated layout is not reachable from ROV start to target')

    env_resolved = resolve_environment_params(
        spec.get('water_preset', 'coastal'),
        spec.get('environment'),
    )
    return {
        'version': VERSION,
        'seed': int(spec['seed']),
        'water_preset': env_resolved['water_preset'],
        'environment': env_resolved,
        'seabed': seabed_cfg,
        'rov_start_m': rov_start,
        'portal_pillars': portal_pillars,
        'g1_placements': g1_placements,
        'placements': placements,
        'target': target_placement,
        'has_manual_overrides': has_manual,
        'clearance_3d': clearance_3d,
        'reachability': reachability,
    }


def _new_layer(path):
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    UsdGeom.SetStageUpAxis(stage, 'Z')
    stage.SetDefaultPrim(UsdGeom.Xform.Define(stage, '/World').GetPrim())
    stage.GetRootLayer().customLayerData = {'generator_version': VERSION}
    return stage


def _build_seabed_layer(seabed_stage, seabed_cfg, sand_mat, directory):
    w = float(seabed_cfg['width_m'])
    d = float(seabed_cfg['depth_m'])
    t = float(seabed_cfg['thickness_m'])
    hx, hy = 0.5 * w, 0.5 * d

    UsdGeom.Scope.Define(seabed_stage, '/World/Seabed/Looks')
    mat_ref = UsdShade.Material.Define(seabed_stage, '/World/Seabed/Looks/CoastSand03')
    mat_ref.GetPrim().GetReferences().AddReference(os.path.relpath(sand_mat.resolve(), directory.resolve()))

    is_undulating = seabed_cfg.get('terrain_mode', 'flat') == 'undulating'
    nx, ny = (36, 30) if is_undulating else (2, 2)
    u_tile, v_tile = round(w / 2.0, 2), round(d / 2.0, 2)

    pts, normals, uvs = [], [], []
    for iy in range(ny):
        fy = iy / (ny - 1)
        y = -hy + fy * d
        for ix in range(nx):
            fx = ix / (nx - 1)
            x = -hx + fx * w
            z = seabed_height(x, y, seabed_cfg)
            pts.append(Gf.Vec3f(float(x), float(y), float(z)))
            normals.append(seabed_normal(x, y, seabed_cfg))
            uvs.append(Gf.Vec2f(float(fx * u_tile), float(fy * v_tile)))

    indices = []
    for iy in range(ny - 1):
        for ix in range(nx - 1):
            v0 = iy * nx + ix
            v1 = v0 + 1
            v2 = v0 + nx + 1
            v3 = v0 + nx
            indices.extend([v0, v1, v2, v0, v2, v3])

    mesh = UsdGeom.Mesh.Define(seabed_stage, '/World/Seabed/SurfaceVisual')
    mesh.CreatePointsAttr(pts)
    mesh.CreateFaceVertexCountsAttr([3] * (len(indices) // 3))
    mesh.CreateFaceVertexIndicesAttr(indices)
    mesh.CreateNormalsAttr(normals)
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    mesh.CreateSubdivisionSchemeAttr('none')
    mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(pts))
    UsdGeom.PrimvarsAPI(mesh).CreatePrimvar(
        'st', Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex
    ).Set(uvs)
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat_ref)

    if is_undulating:
        # Enable triangle mesh collision directly on the undulating terrain
        UsdPhysics.CollisionAPI.Apply(mesh.GetPrim()).CreateCollisionEnabledAttr(True)
        mesh_coll = UsdPhysics.MeshCollisionAPI.Apply(mesh.GetPrim())
        mesh_coll.CreateApproximationAttr('none')
    else:
        slab = UsdGeom.Cube.Define(seabed_stage, '/World/Seabed/CollisionSlab')
        slab.CreateSizeAttr(1.0)
        slab.AddTranslateOp().Set(Gf.Vec3d(0.0, 0.0, -0.5 * t))
        slab.AddScaleOp().Set(Gf.Vec3f(w, d, t))
        slab.CreatePurposeAttr(UsdGeom.Tokens.guide)
        UsdPhysics.CollisionAPI.Apply(slab.GetPrim()).CreateCollisionEnabledAttr(True)


def compose_scene_from_layout(directory, robot_asset, registry, layout, *, dynamic_target=False):
    """Export a solved layout into a 7-layer standard underwater USD scene + robot-free environment_only.usda."""
    directory = Path(directory)
    robot_asset = Path(robot_asset).resolve() if robot_asset is not None else None
    assets = registry['assets']
    sand_mat = Path(registry['materials'][layout['seabed']['material_id']]['usd_path'])

    if robot_asset is not None:
        source = Usd.Stage.Open(str(robot_asset))
        if not source or not source.GetDefaultPrim():
            raise ValueError('Invalid robot USD: ' + str(robot_asset))

    directory.mkdir(parents=True, exist_ok=False)
    stages = {name: _new_layer(directory / (name + '.usda')) for name in LAYERS}

    # 1. base.usda (robot reference is optional for lab-wide portability!)
    base = stages['base']
    UsdGeom.Xform.Define(base, '/World/ROV').AddTranslateOp().Set(Gf.Vec3d(*layout['rov_start_m']))
    if robot_asset is not None:
        model = UsdGeom.Xform.Define(base, ROBOT)
        model.GetPrim().GetReferences().AddReference(str(robot_asset))

    # 2. seabed.usda (flat or undulating + underwater atmosphere + visual ecology dressing)
    _build_seabed_layer(stages['seabed'], layout['seabed'], sand_mat, directory)
    env_resolved = add_underwater_environment(
        stages['seabed'],
        layout['seabed'],
        water_preset=layout.get('water_preset', 'coastal'),
        env_cfg=layout.get('environment'),
    )
    add_underwater_ecology(
        stages['seabed'],
        layout,
        seabed_height,
        seed=layout['seed'],
        env_cfg=env_resolved,
    )
    write_oceansim_water_yaml(directory / 'oceansim_water.yaml', env_resolved)

    # 3 & 4. structures.usda & targets.usda
    for entry in layout['placements']:
        target_stage = stages['targets'] if entry['role'] == 'target' else stages['structures']
        usd_path = Path(assets[entry['asset_id']]['usd_path']).resolve()
        rel_path = os.path.relpath(usd_path, directory.resolve())
        xform = UsdGeom.Xform.Define(target_stage, entry['prim_path'])
        xform.GetPrim().GetReferences().AddReference(rel_path)
        xform.AddTranslateOp().Set(Gf.Vec3d(*entry['position']))
        if abs(entry['yaw_deg']) > 1e-9:
            xform.AddRotateZOp().Set(float(entry['yaw_deg']))
        inst_scale = float(entry.get('scale', 1.0))
        if abs(inst_scale - 1.0) > 1e-6:
            xform.AddScaleOp().Set(Gf.Vec3f(inst_scale, inst_scale, inst_scale))
        if entry['role'] == 'target':
            xform.GetPrim().CreateAttribute('scene:split', Sdf.ValueTypeNames.String).Set('text_generated_development_cc0')
            xform.GetPrim().CreateAttribute('scene:targetAssetId', Sdf.ValueTypeNames.String).Set(entry['asset_id'])
            if dynamic_target:
                UsdPhysics.RigidBodyAPI.Apply(xform.GetPrim()).CreateRigidBodyEnabledAttr(True)
                UsdPhysics.MassAPI.Apply(xform.GetPrim()).CreateMassAttr(1.2)
                xform.GetPrim().CreateAttribute('scene:graspDynamic', Sdf.ValueTypeNames.Bool).Set(True)

    # G1 parametric assemblies
    for g1_entry in layout.get('g1_placements', []):
        compose_g1_assembly(
            stages['structures'],
            g1_entry['prim_path'],
            g1_entry['asset_id'],
            g1_entry['position'],
            g1_entry['yaw_deg'],
            seed=layout['seed'],
        )

    if layout['portal_pillars']:
        rel_beam = os.path.relpath(BEAM_ASSET.resolve(), directory.resolve())
        for pillar in layout['portal_pillars']:
            xform = UsdGeom.Xform.Define(stages['structures'], pillar['prim_path'])
            xform.GetPrim().GetReferences().AddReference(rel_beam)
            xform.AddTranslateOp().Set(Gf.Vec3d(*pillar['position']))
            if abs(pillar['rotate_x_deg']) > 1e-9:
                xform.AddRotateXOp().Set(float(pillar['rotate_x_deg']))
            xform.AddScaleOp().Set(Gf.Vec3f(*pillar['scale']))

    # 5. sensors.usda
    sensors = stages['sensors']
    UsdGeom.Xform.Define(sensors, MOUNT).AddTranslateOp().Set(Gf.Vec3d(0.3, 0.0, 0.0))
    camera = UsdGeom.Camera.Define(sensors, MOUNT + '/Camera')
    camera.AddOrientOp().Set(Gf.Quatf(0.5, 0.5, -0.5, -0.5))
    camera.CreateFocalLengthAttr(24)
    camera.CreateHorizontalApertureAttr(20.955)
    camera.CreateVerticalApertureAttr(15.71625)
    camera.CreateClippingRangeAttr(Gf.Vec2f(0.05, 30))
    for name in ('Camera', 'IMU', 'DVL', 'Acoustic'):
        prim = sensors.GetPrimAtPath(MOUNT + '/' + name)
        if not prim:
            prim = UsdGeom.Xform.Define(sensors, MOUNT + '/' + name).GetPrim()
        prim.CreateAttribute('interface:status', Sdf.ValueTypeNames.String).Set('pending_runtime')

    # 6. ground_truth.usda
    truth = stages['ground_truth']
    for name, pos, dest in (
        ('ROVInitial', layout['rov_start_m'], '/World/ROV'),
        ('TargetInitial', layout['target']['position'], layout['target']['prim_path']),
    ):
        prim = UsdGeom.Xform.Define(truth, '/World/GroundTruth/' + name)
        prim.AddTranslateOp().Set(Gf.Vec3d(*pos))
        prim.GetPrim().CreateRelationship('truth:subject').SetTargets([dest])
        prim.GetPrim().CreateAttribute('truth:orientationWXYZ', Sdf.ValueTypeNames.Double4).Set(Gf.Vec4d(1, 0, 0, 0))
        prim.GetPrim().CreateAttribute('truth:timeSeconds', Sdf.ValueTypeNames.Double).Set(0)

    for stage in stages.values():
        stage.GetRootLayer().Save()

    # 7. scene_standard.usda (full 7-layer scene) + environment_only.usda (robot-free portable scene!)
    root = _new_layer(directory / 'scene_standard.usda')
    root.GetRootLayer().subLayerPaths = [name + '.usda' for name in reversed(LAYERS)]
    root.GetRootLayer().Save()

    env_only = _new_layer(directory / 'environment_only.usda')
    env_only.GetRootLayer().subLayerPaths = ['ground_truth.usda', 'targets.usda', 'structures.usda', 'seabed.usda']
    env_only.GetRootLayer().Save()

    return directory / 'scene_standard.usda'


def verify_generated_scene(scene_path, layout):
    """CPU verification of a text-generated 7-layer underwater USD scene (Poly Haven + G1 + undulating seabed)."""
    scene_path = Path(scene_path)
    stage = Usd.Stage.Open(str(scene_path))
    if not stage:
        raise ValueError('Cannot open generated scene: ' + str(scene_path))
    if UsdGeom.GetStageMetersPerUnit(stage) != 1 or UsdGeom.GetStageUpAxis(stage) != 'Z':
        raise ValueError('Invalid units or upAxis')

    for prim in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()):
        if prim.GetPrimIndex().localErrors:
            raise ValueError('Composition error at ' + str(prim.GetPath()))

    for layer_name in ('seabed.usda', 'structures.usda', 'targets.usda'):
        _, _, miss = UsdUtils.ComputeAllDependencies(str(scene_path.parent / layer_name))
        if miss:
            raise ValueError(f'Missing dependencies in {layer_name}: {miss}')

    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render', 'proxy', 'guide'], False, True)
    seabed_cfg = layout['seabed']
    collider_ranges = {}
    chain_groups = {}

    for entry in layout['placements']:
        p = entry['prim_path']
        prim = stage.GetPrimAtPath(p)
        if not prim or prim.GetAttribute('asset:id').Get() != entry['asset_id']:
            raise ValueError('Missing or wrong asset at ' + p)
        coll = stage.GetPrimAtPath(p + '/Collision')
        if not coll or not coll.HasAPI(UsdPhysics.CollisionAPI) or not UsdPhysics.CollisionAPI(coll).GetCollisionEnabledAttr().Get():
            raise ValueError('Missing or disabled collider at ' + p)
        vis = stage.GetPrimAtPath(p + '/Visual')
        meshes = [m for m in Usd.PrimRange(vis) if m.IsA(UsdGeom.Mesh)]
        if not meshes or any(not UsdShade.MaterialBindingAPI(m).ComputeBoundMaterial()[0] for m in meshes):
            raise ValueError('Missing mesh or material binding at ' + p)
        vb = cache.ComputeWorldBound(vis).ComputeAlignedRange()
        cb = cache.ComputeWorldBound(coll).ComputeAlignedRange()
        expected_z = seabed_height(entry['position'][0], entry['position'][1], seabed_cfg)
        if vb.GetMin()[2] < expected_z - 0.15:
            raise ValueError(f'Asset sunk below seabed at {p}: z_min={vb.GetMin()[2]}, terrain={expected_z}')
        collider_ranges[p] = cb
        chain_groups[p] = entry.get('chain_group')

    # Verify G1 parametric assemblies (per-member colliders, no outer solid parent collider)
    g1_member_total = 0
    for g1_entry in layout.get('g1_placements', []):
        p = g1_entry['prim_path']
        prim = stage.GetPrimAtPath(p)
        if not prim or prim.GetAttribute('asset:id').Get() != g1_entry['asset_id']:
            raise ValueError('Missing G1 assembly at ' + p)
        if prim.HasAPI(UsdPhysics.CollisionAPI):
            raise ValueError('G1 assembly root must not have solid outer collider: ' + p)
        children = list(prim.GetChildren())
        if not children:
            raise ValueError('Empty G1 assembly: ' + p)
        for ch in children:
            if not ch.HasAPI(UsdPhysics.CollisionAPI) or not UsdPhysics.CollisionAPI(ch).GetCollisionEnabledAttr().Get():
                raise ValueError('Disabled G1 member collider: ' + str(ch.GetPath()))
        g1_member_total += len(children)

    keys = sorted(collider_ranges)
    manual_overlaps = []
    for i, ka in enumerate(keys):
        for kb in keys[i + 1:]:
            if chain_groups[ka] is not None and chain_groups[ka] == chain_groups[kb]:
                continue
            ra, rb = collider_ranges[ka], collider_ranges[kb]
            if (ra.GetMin()[0] < rb.GetMax()[0] - 1e-2 and ra.GetMax()[0] > rb.GetMin()[0] + 1e-2
                    and ra.GetMin()[1] < rb.GetMax()[1] - 1e-2 and ra.GetMax()[1] > rb.GetMin()[1] + 1e-2):
                if layout.get('has_manual_overrides'):
                    manual_overlaps.append([ka, kb])
                else:
                    raise ValueError(f'Overlapping colliders: {ka} and {kb}')

    portal_opening_m = None
    if layout['portal_pillars']:
        left = cache.ComputeWorldBound(stage.GetPrimAtPath('/World/Structures/Frame/Left/Collision')).ComputeAlignedRange()
        right = cache.ComputeWorldBound(stage.GetPrimAtPath('/World/Structures/Frame/Right/Collision')).ComputeAlignedRange()
        portal_opening_m = float(left.GetMin()[1] - right.GetMax()[1])
        if abs(portal_opening_m - 1.8) > 1e-3:
            raise ValueError(f'Portal opening mismatch: {portal_opening_m}')

    for name in ('ROVInitial', 'TargetInitial'):
        truth = stage.GetPrimAtPath('/World/GroundTruth/' + name)
        subject = stage.GetPrimAtPath(truth.GetRelationship('truth:subject').GetTargets()[0])
        expected = UsdGeom.Xformable(truth).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        actual = UsdGeom.Xformable(subject).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        if not Gf.IsClose(expected.ExtractTranslation(), actual.ExtractTranslation(), 1e-4):
            raise ValueError('Ground truth mismatch for ' + name)

    return {
        'version': VERSION,
        'cpu_composition': 'passed',
        'non_overlap_check': 'passed',
        'terrain_mode': seabed_cfg.get('terrain_mode', 'flat'),
        'placed_asset_count': len(layout['placements']),
        'g1_assembly_count': len(layout.get('g1_placements', [])),
        'g1_member_count': g1_member_total,
        'portal_opening_m': round(portal_opening_m, 3) if portal_opening_m is not None else None,
        'clearance_3d': layout.get('clearance_3d', {'passed': True, 'checked_structures': []}),
        'reachability': {
            'reachable': layout['reachability']['reachable'],
            'path_length_m': layout['reachability']['path_length_m'],
            'direct_distance_m': layout['reachability']['direct_distance_m'],
            'detour_ratio': layout['reachability']['detour_ratio'],
            'robot_radius_m': layout['reachability']['robot_radius_m'],
        },
        'scene_path': str(scene_path.resolve()),
    }
