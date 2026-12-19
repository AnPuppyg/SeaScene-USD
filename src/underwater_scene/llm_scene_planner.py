"""Provider-agnostic LLM SceneSpec planner with Narcissus-style 5-Gate Verification Harness (stdlib only)."""

import copy
import json
import os
import re
import time
import urllib.error
import urllib.request

from .asset_resolver import resolve_unknown_term
from .g1_parametric_assets import G1_FAMILIES
from .text_to_scene import (
    VERSION as BASE_VERSION,
    parse_scene_text,
    seabed_height,
    solve_layout,
)
from .underwater_environment import resolve_environment_params


PLANNER_VERSION = 'llm-scene-planner-0.2.0-harness'
ALLOWED_ZONES = {'any', 'left', 'right', 'center', 'near', 'far', 'behind_portal', 'corridor'}
ALLOWED_PATTERNS = {'single', 'in_row', 'around', 'scattered'}
ALLOWED_WATER = {'clear', 'coastal', 'turbid'}
ALLOWED_TERRAIN = {'flat', 'undulating'}

NON_TARGET_STRUCTURES = {
    'portal_frame',
    'pipeline_chain',
    'rock_outcrop_coastal',
    'g1_subsea_pipeline',
    'g1_shipwreck',
    'g1_underwater_cave',
    'g1_dam_sluice',
    'g1_artificial_reef',
    'g1_jacket',
    'g1_culvert',
    'g1_suspended_lines',
}

LLM_PROVIDER_PRESETS = (
    {
        'id': 'rule',
        'name': '内置离线规则（免配置）',
        'mode': 'rule',
        'base_url': '',
        'model': '',
        'requires_key': False,
        'note': '零费用、离线瞬时解析，适合标准中英文句式。',
    },
    {
        'id': 'ollama',
        'name': '本地 Ollama（免费离线）',
        'mode': 'llm',
        'base_url': 'http://127.0.0.1:11434/v1',
        'model': 'qwen2.5:3b',
        'requires_key': False,
        'note': '完全免费且离线可用（约占 2.5 GB 显存，与 Isaac Sim 共存无压力）。',
    },
    {
        'id': 'zhipu',
        'name': '智谱 BigModel（glm-4-flash 免费）',
        'mode': 'llm',
        'base_url': 'https://open.bigmodel.cn/api/paas/v4',
        'model': 'glm-4-flash',
        'requires_key': True,
        'note': '国内直连，glm-4-flash 长期免费，中文结构化解析稳定。',
    },
    {
        'id': 'siliconflow',
        'name': '硅基流动（Qwen2.5-7B 免费）',
        'mode': 'llm',
        'base_url': 'https://api.siliconflow.cn/v1',
        'model': 'Qwen/Qwen2.5-7B-Instruct',
        'requires_key': True,
        'note': '国内直连，Qwen2.5-7B-Instruct 免费调用，注册即用。',
    },
    {
        'id': 'dashscope',
        'name': '阿里云百炼（新用户免费额度）',
        'mode': 'llm',
        'base_url': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        'model': 'qwen-plus',
        'requires_key': True,
        'note': '国内直连，OpenAI 兼容接口。',
    },
    {
        'id': 'deepseek',
        'name': 'DeepSeek',
        'mode': 'llm',
        'base_url': 'https://api.deepseek.com/v1',
        'model': 'deepseek-chat',
        'requires_key': True,
        'note': '推理与中文理解精准，单次解析约 0.001 元。',
    },
    {
        'id': 'custom',
        'name': '自定义 OpenAI 兼容接口',
        'mode': 'llm',
        'base_url': '',
        'model': '',
        'requires_key': True,
        'note': '任意支持 /chat/completions 的本地或云端服务。',
    },
)

SPECIAL_ASSETS = {
    'pipeline_chain': {
        'id': 'pipeline_chain',
        'category': 'industrial_composite',
        'size_m': [3.7, 1.3, 0.4],
        'tags_zh': ['细管线链', '室内管段'],
        'tags_en': ['small_pipe_chain'],
    },
    'portal_frame': {
        'id': 'portal_frame',
        'category': 'navigation_gate',
        'size_m': [0.2, 2.2, 2.2],
        'tags_zh': ['穿行门架', '门架', '门洞'],
        'tags_en': ['portal_frame', 'gate'],
    },
}


def available_asset_summaries(registry):
    """Collect a compact machine-readable summary of all registered local USD + G1 parametric assets."""
    entries = []
    for aid, info in registry['assets'].items():
        entries.append({
            'id': aid,
            'category': info.get('category', 'prop'),
            'size_m': [round(float(v), 2) for v in info['size_m']],
            'tags_zh': info.get('tags_zh', []),
            'tags_en': info.get('tags_en', []),
        })
    for aid, info in registry.get('g1_assets', G1_FAMILIES).items():
        entries.append({
            'id': aid,
            'category': info.get('category', 'g1_parametric_structure'),
            'size_m': [round(float(v), 2) for v in info['footprint_m']],
            'tags_zh': info.get('tags_zh', []),
            'tags_en': info.get('tags_en', []),
        })
    for aid, info in SPECIAL_ASSETS.items():
        entries.append(dict(info))
    return entries


def build_system_prompt(registry):
    """Build a grounded system prompt listing all local assets and the exact SceneSpec JSON schema."""
    catalog_lines = []
    for item in available_asset_summaries(registry):
        tags = '/'.join(item['tags_zh'][:3] + item['tags_en'][:2])
        catalog_lines.append(
            f"- {item['id']} ({item['category']}, size={item['size_m']}m): {tags}"
        )
    catalog_block = '\n'.join(catalog_lines)
    return (
        'You are an underwater robotics USD scene architect.\n'
        'Convert the user\'s free-form Chinese or English underwater scene description into a STRICT JSON object '
        '(SceneSpec) that a deterministic geometric layout solver and 5-gate verification harness will turn into a '
        '7-layer Isaac Sim USD scene.\n\n'
        'CRITICAL RULES:\n'
        '1. Output ONLY valid JSON (no prose outside JSON). Do NOT output raw (x, y, z) coordinates.\n'
        '2. ONLY use asset_id values from the REGISTERED LOCAL ASSET CATALOG below:\n'
        f'{catalog_block}\n\n'
        '3. Domain best practices for underwater robotics:\n'
        '   - For subsea pipeline / ROV pipeline inspection, ALWAYS prefer "g1_subsea_pipeline" (DN650 0.68m trunkline) over "pipeline_chain".\n'
        '   - For shipwreck / hull search, use "g1_shipwreck".\n'
        '   - For the single "target" item, prefer clearly visible underwater targets ("ocean_buoy", "lifebuoy", "treasure_chest") unless the user explicitly asks for another small prop.\n'
        '   - Keep seabed large enough for G1 structures (at least 20x14m when using large structures like g1_subsea_pipeline, g1_shipwreck, g1_underwater_cave, g1_dam_sluice, g1_jacket).\n\n'
        '4. Output schema:\n'
        '{\n'
        '  "summary_zh": "一句话中文总结解析出的场景结构、水质和任务目标",\n'
        '  "seabed": {\n'
        '    "width_m": 20.0,            // float in [12, 28]\n'
        '    "depth_m": 14.0,            // float in [10, 24]\n'
        '    "terrain_mode": "flat" | "undulating",\n'
        '    "amplitude_m": 0.30         // 0.0 for flat, 0.16..0.55 for undulating\n'
        '  },\n'
        '  "water_preset": "clear" | "coastal" | "turbid",\n'
        '  "environment": {\n'
        '    "turbidity": 0.45,          // optional float in [0.0, 1.0]\n'
        '    "brightness_pct": 100,      // optional int in [40, 150]\n'
        '    "ecology_enabled": true     // optional bool\n'
        '  },\n'
        '  "items": [\n'
        '    {\n'
        '      "asset_id": "<id from catalog>",\n'
        '      "count": 1,               // int in [1, 6]\n'
        '      "zone": "any" | "left" | "right" | "center" | "near" | "far" | "behind_portal" | "corridor",\n'
        '      "pattern": "single" | "in_row" | "around" | "scattered",\n'
        '      "anchor_asset_id": null,  // required ONLY when pattern == "around", must be another asset_id in items\n'
        '      "role": "structure" | "target",  // exactly ONE small/medium item should be "target"\n'
        '      "rationale": "brief reason"\n'
        '    }\n'
        '  ]\n'
        '}\n'
    )


def extract_json_object(raw_text):
    """Extract a JSON object from raw LLM text (supports markdown ```json fences)."""
    text = raw_text.strip()
    fence = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    else:
        start = text.find('{')
        end = text.rfind('}')
        if start != -1 and end != -1 and end > start:
            text = text[start:end + 1]
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise ValueError('LLM output must be a JSON object')
    return obj


def _resolve_asset_id(candidate, registry):
    """Return a valid registered asset_id, or map via semantic tag match if LLM slightly paraphrased."""
    summaries = available_asset_summaries(registry)
    valid_ids = {item['id'] for item in summaries}
    if candidate in valid_ids:
        return candidate
    low = str(candidate or '').strip().lower()
    low_tokens = set(re.split(r'[\s_\-/]+', low))
    for item in summaries:
        tags = [t.lower() for t in item['tags_zh'] + item['tags_en'] + [item['id']]]
        if any(low == t or (t in low_tokens and len(t) >= 2) for t in tags if t):
            return item['id']
    return None


def validate_and_normalize_spec(raw_spec, prompt, registry, seed=42, planner_meta=None):
    """Strictly validate and normalize an LLM-emitted SceneSpec into the solver's contract."""
    if not isinstance(raw_spec, dict):
        raise ValueError('SceneSpec must be a dict')

    seabed_in = raw_spec.get('seabed') or {}
    width_m = max(10.0, min(32.0, float(seabed_in.get('width_m', 20.0))))
    depth_m = max(10.0, min(32.0, float(seabed_in.get('depth_m', 14.0))))
    terrain_mode = str(seabed_in.get('terrain_mode', 'undulating')).lower()
    if terrain_mode not in ALLOWED_TERRAIN:
        terrain_mode = 'undulating'
    amplitude_m = float(seabed_in.get('amplitude_m', 0.30 if terrain_mode == 'undulating' else 0.0))
    amplitude_m = max(0.0, min(0.56, amplitude_m)) if terrain_mode == 'undulating' else 0.0

    water_preset = str(raw_spec.get('water_preset', 'coastal')).lower()
    if water_preset not in ALLOWED_WATER:
        water_preset = 'coastal'

    env_in = raw_spec.get('environment') if isinstance(raw_spec.get('environment'), dict) else {}
    env_overrides = {}
    if 'turbidity' in env_in and env_in['turbidity'] is not None:
        turb = max(0.0, min(1.0, float(env_in['turbidity'])))
        env_overrides['turbidity'] = round(turb, 3)
        if turb < 0.28:
            water_preset = 'clear'
        elif turb > 0.68:
            water_preset = 'turbid'
        else:
            water_preset = 'coastal'
    if 'ecology_enabled' in env_in:
        eco_on = bool(env_in['ecology_enabled'])
        env_overrides['ecology_enabled'] = eco_on
        env_overrides['ecology_density'] = 1.0 if eco_on else 0.0
    env_resolved = resolve_environment_params(water_preset, env_overrides)
    if 'brightness_pct' in env_in and env_in['brightness_pct'] is not None:
        b_pct = max(35.0, min(160.0, float(env_in['brightness_pct']))) / 100.0
        env_resolved['sun_intensity'] = round(env_resolved['sun_intensity'] * b_pct, 1)
        env_resolved['dome_intensity'] = round(env_resolved['dome_intensity'] * b_pct, 1)

    raw_items = raw_spec.get('items')
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError('SceneSpec.items must be a non-empty list')

    normalized_items = []
    seen_targets = 0
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        raw_aid = item.get('asset_id')
        aid = _resolve_asset_id(raw_aid, registry)
        if aid is None and raw_aid:
            resolved = resolve_unknown_term(str(raw_aid), registry, allow_online_fetch=False)
            aid = resolved['asset_ids'][0] if resolved['asset_ids'] else None
        if aid is None:
            continue
        count = max(1, min(6, int(item.get('count', 1))))
        zone = str(item.get('zone', 'any')).lower()
        if zone not in ALLOWED_ZONES:
            zone = 'any'
        pattern = str(item.get('pattern', 'single')).lower()
        if pattern not in ALLOWED_PATTERNS:
            pattern = 'single'
        anchor_id = None
        if pattern == 'around':
            anchor_id = _resolve_asset_id(item.get('anchor_asset_id'), registry)
            if anchor_id is None or anchor_id == aid:
                pattern = 'scattered'
                anchor_id = None
        role = str(item.get('role', 'structure')).lower()
        if role == 'target' and aid not in NON_TARGET_STRUCTURES and seen_targets == 0:
            seen_targets += 1
            count = 1
        else:
            role = 'structure'

        normalized_items.append({
            'asset_id': aid,
            'count': count,
            'zone': zone,
            'pattern': pattern,
            'anchor_asset_id': anchor_id,
            'role': role,
            'matched_keyword': f'llm_item_{idx}',
            'source_clause': str(item.get('rationale', ''))[:120],
        })

    if not normalized_items:
        raise ValueError('No valid registered assets remained after normalizing LLM SceneSpec')

    # Ensure every referenced around anchor exists in items
    present_ids = {it['asset_id'] for it in normalized_items}
    for it in list(normalized_items):
        anc = it.get('anchor_asset_id')
        if anc and anc not in present_ids:
            normalized_items.insert(0, {
                'asset_id': anc,
                'count': 1,
                'zone': it['zone'],
                'pattern': 'single',
                'anchor_asset_id': None,
                'role': 'structure',
                'matched_keyword': 'llm_implied_anchor',
                'source_clause': 'auto-inserted anchor',
            })
            present_ids.add(anc)

    # Ensure exactly one visible target exists
    if seen_targets == 0:
        promoted = False
        for it in normalized_items:
            if it['asset_id'] in ('ocean_buoy', 'lifebuoy', 'treasure_chest', 'plastic_crate', 'bleach_bottle') and it['count'] == 1:
                it['role'] = 'target'
                promoted = True
                break
        if not promoted:
            has_gate = any(
                it['asset_id'] in ('portal_frame', 'g1_culvert', 'g1_underwater_cave', 'g1_dam_sluice')
                for it in normalized_items
            )
            normalized_items.append({
                'asset_id': 'lifebuoy' if has_gate else 'ocean_buoy',
                'count': 1,
                'zone': 'behind_portal' if has_gate else 'far',
                'pattern': 'single',
                'anchor_asset_id': None,
                'role': 'target',
                'matched_keyword': 'default_target',
                'source_clause': '(auto-added target for reachability verification)',
            })

    # Auto-expand seabed if large G1 structures are present
    g1_count = sum(it['count'] for it in normalized_items if it['asset_id'].startswith('g1_'))
    if g1_count >= 1:
        width_m = max(width_m, 18.0)
        depth_m = max(depth_m, 14.0)
    if g1_count >= 2:
        width_m = max(width_m, 22.0)
        depth_m = max(depth_m, 16.0)

    seabed_cfg = {
        'width_m': width_m,
        'depth_m': depth_m,
        'thickness_m': 0.2,
        'material_id': 'seabed_coast_sand_03',
        'terrain_mode': terrain_mode,
        'amplitude_m': amplitude_m,
        'phase_rad': round((int(seed) % 100) * 0.0628, 3),
    }
    rov_x = round(-0.5 * width_m + 2.2, 2)
    rov_z = round(max(1.5, seabed_height(rov_x, 0.0, seabed_cfg) + 1.3), 3)

    meta_out = dict(planner_meta or {'mode': 'llm'})
    summary_zh = str(raw_spec.get('summary_zh') or '').strip()
    if summary_zh:
        meta_out['summary_zh'] = summary_zh[:160]

    return {
        'version': BASE_VERSION,
        'planner_version': PLANNER_VERSION,
        'planner_meta': meta_out,
        'prompt': prompt.strip(),
        'seed': int(seed),
        'water_preset': water_preset,
        'environment': env_resolved,
        'seabed': seabed_cfg,
        'rov_start_m': [rov_x, 0.0, rov_z],
        'items': normalized_items,
    }


def resolve_llm_config(base_url=None, model=None, api_key=None):
    """Resolve OpenAI-compatible endpoint settings from explicit args or environment variables."""
    key = (
        api_key
        or os.environ.get('LLM_API_KEY')
        or os.environ.get('ZHIPU_API_KEY')
        or os.environ.get('SILICONFLOW_API_KEY')
        or os.environ.get('DEEPSEEK_API_KEY')
        or os.environ.get('DASHSCOPE_API_KEY')
        or os.environ.get('OPENAI_API_KEY')
    )
    url = base_url or os.environ.get('LLM_BASE_URL') or os.environ.get('OPENAI_BASE_URL')
    if not url:
        if os.environ.get('ZHIPU_API_KEY'):
            url = 'https://open.bigmodel.cn/api/paas/v4'
        elif os.environ.get('SILICONFLOW_API_KEY'):
            url = 'https://api.siliconflow.cn/v1'
        elif os.environ.get('DEEPSEEK_API_KEY'):
            url = 'https://api.deepseek.com/v1'
        elif os.environ.get('DASHSCOPE_API_KEY'):
            url = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
        else:
            url = 'https://api.openai.com/v1'
    mdl = model or os.environ.get('LLM_MODEL') or os.environ.get('OPENAI_MODEL')
    if not mdl:
        if 'bigmodel.cn' in url:
            mdl = 'glm-4-flash'
        elif 'siliconflow' in url:
            mdl = 'Qwen/Qwen2.5-7B-Instruct'
        elif 'deepseek' in url:
            mdl = 'deepseek-chat'
        elif 'dashscope' in url:
            mdl = 'qwen-plus'
        elif 'localhost' in url or '127.0.0.1' in url:
            mdl = 'qwen2.5:3b'
        else:
            mdl = 'gpt-4o-mini'
    return {'base_url': url.rstrip('/'), 'model': mdl, 'api_key': key}


def call_openai_compatible(system_prompt, user_prompt, config, timeout_s=45):
    """Call an OpenAI-compatible /chat/completions endpoint using Python stdlib urllib."""
    endpoint = config['base_url'] + '/chat/completions'
    payload = {
        'model': config['model'],
        'temperature': 0.1,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_prompt},
        ],
    }
    headers = {'Content-Type': 'application/json'}
    if config.get('api_key'):
        headers['Authorization'] = 'Bearer ' + config['api_key']
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode('utf-8'),
        headers=headers,
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode('utf-8', errors='replace')[:240]
        if exc.code == 401:
            raise RuntimeError('API Key 无效或已过期 (HTTP 401)') from exc
        if exc.code == 404:
            raise RuntimeError(f'接口地址或模型名称不存在 (HTTP 404): {config["model"]}') from exc
        if exc.code == 429:
            raise RuntimeError('请求过于频繁或额度不足 (HTTP 429)') from exc
        raise RuntimeError(f'模型接口返回 HTTP {exc.code}: {detail}') from exc
    except urllib.error.URLError as exc:
        if '11434' in endpoint:
            raise RuntimeError('无法连接本地 Ollama (127.0.0.1:11434)，请先运行 ollama serve') from exc
        raise RuntimeError(f'网络连接失败: {exc.reason}') from exc
    return body['choices'][0]['message']['content']


def test_llm_connection(base_url=None, model=None, api_key=None, timeout_s=15):
    """Send a minimal ping to verify OpenAI-compatible endpoint connectivity and credentials."""
    cfg = resolve_llm_config(base_url=base_url, model=model, api_key=api_key)
    is_local = ('localhost' in cfg['base_url']) or ('127.0.0.1' in cfg['base_url'])
    if not cfg.get('api_key') and not is_local:
        raise ValueError('请填写 API Key，或选择本地 Ollama / 内置离线规则')
    t0 = time.perf_counter()
    reply = call_openai_compatible(
        'Reply with the single word OK.',
        'ping',
        cfg,
        timeout_s=timeout_s,
    )
    latency_ms = int((time.perf_counter() - t0) * 1000)
    return {
        'ok': True,
        'base_url': cfg['base_url'],
        'model': cfg['model'],
        'latency_ms': latency_ms,
        'reply': str(reply or '').strip()[:40],
    }


def evaluate_scene_gates(spec, registry):
    """Run Narcissus-inspired 5-stage Verification Gates on a candidate SceneSpec and solved layout."""
    valid_ids = {item['id'] for item in available_asset_summaries(registry)}
    items = spec.get('items') or []

    # Gate 1: Schema & Whitelist
    unknown_ids = [it.get('asset_id') for it in items if it.get('asset_id') not in valid_ids]
    target_items = [it for it in items if it.get('role') == 'target']
    g1_pass = bool(items) and not unknown_ids and len(target_items) == 1
    g1_detail = (
        f'{len(items)} 类合法资产，1 个任务目标'
        if g1_pass
        else f'存在异常资产({unknown_ids})或目标数={len(target_items)}'
    )

    # Solve layout deterministically
    layout = solve_layout(spec, registry, allow_unreachable=True)

    # Gate 2: Metric Scale & Footprint Clearance
    seabed = layout['seabed']
    w, d = float(seabed['width_m']), float(seabed['depth_m'])
    max_fp = 0.0
    for g in layout.get('g1_placements', []):
        fp = g.get('footprint_m') or [0.0, 0.0]
        max_fp = max(max_fp, float(fp[0]), float(fp[1]))
    g2_pass = (w >= 12.0 and d >= 10.0) and (max_fp == 0.0 or w >= max_fp * 1.65)
    g2_detail = f'海床 {w:.0f}×{d:.0f} m，最大结构跨度 {max_fp:.1f} m'

    # Gate 3: Terrain Support & Grounding
    floating_count = 0
    oob_count = 0
    half_w, half_d = 0.5 * w, 0.5 * d
    for p in layout.get('placements', []):
        px, py, pz = p['position']
        ground_z = seabed_height(px, py, seabed)
        if abs(px) > half_w + 0.5 or abs(py) > half_d + 0.5:
            oob_count += 1
        if abs(pz - ground_z) > 0.65 and p.get('asset_id') != 'ocean_buoy':
            floating_count += 1
    g3_pass = (floating_count == 0 and oob_count == 0)
    g3_detail = (
        f'{len(layout.get("placements", [])) + len(layout.get("g1_placements", []))} 个物体贴地对齐'
        if g3_pass
        else f'发现 {floating_count} 处悬空 / {oob_count} 处越界'
    )

    # Gate 4: Collision-free A* Reachability
    reach = layout.get('reachability') or {}
    g4_pass = bool(reach.get('reachable', False))
    path_len = float(reach.get('path_length_m', 0.0))
    detour = float(reach.get('detour_ratio', 1.0))
    g4_detail = (
        f'A* 航路 {path_len:.1f} m (绕行比 {detour:.2f}×)'
        if g4_pass
        else '起点至目标无安全可通行航路'
    )

    # Gate 5: Underwater Optics & Visibility Audit
    env = layout.get('environment') or {}
    vis_m = float(env.get('estimated_visibility_m', 8.0))
    sun_i = float(env.get('sun_intensity', 2000.0))
    dome_i = float(env.get('dome_intensity', 1000.0))
    g5_pass = (vis_m >= 1.5 and (sun_i + dome_i) >= 400.0)
    g5_detail = f'浑浊度 {float(env.get("turbidity", 0.45)):.2f} · 能见度约 {vis_m:.1f} m'

    gates = [
        {'id': 'schema_whitelist', 'name': '结构白名单', 'passed': g1_pass, 'detail': g1_detail},
        {'id': 'metric_scale', 'name': '米制尺度', 'passed': g2_pass, 'detail': g2_detail},
        {'id': 'terrain_support', 'name': '海床贴地', 'passed': g3_pass, 'detail': g3_detail},
        {'id': 'reachability', 'name': 'A* 可达性', 'passed': g4_pass, 'detail': g4_detail},
        {'id': 'visibility_lighting', 'name': '光学可视', 'passed': g5_pass, 'detail': g5_detail},
    ]
    return {
        'layout': layout,
        'gates': gates,
        'gates_passed': sum(1 for g in gates if g['passed']),
        'gates_total': len(gates),
        'all_passed': all(g['passed'] for g in gates),
    }


def _auto_summary_zh(spec, registry):
    """Build a concise Chinese summary when rule parser or LLM did not emit summary_zh."""
    names = {}
    for item in available_asset_summaries(registry):
        names[item['id']] = item['tags_zh'][0] if item.get('tags_zh') else item['id']
    water_zh = {'clear': '清澈水域', 'coastal': '近岸水域', 'turbid': '高浑浊水域'}.get(
        spec.get('water_preset', 'coastal'), '近岸水域'
    )
    terrain_zh = '起伏海床' if spec.get('seabed', {}).get('terrain_mode') == 'undulating' else '平坦海床'
    target = next((it for it in spec.get('items', []) if it.get('role') == 'target'), None)
    structs = [it for it in spec.get('items', []) if it.get('role') != 'target']
    s_txt = '、'.join(
        f"{names.get(it['asset_id'], it['asset_id'])}" + (f"×{it['count']}" if it.get('count', 1) > 1 else '')
        for it in structs[:4]
    ) or '基础障碍物'
    t_txt = names.get(target['asset_id'], target['asset_id']) if target else '目标物'
    sb = spec.get('seabed', {})
    return f"{sb.get('width_m', 20):.0f}×{sb.get('depth_m', 14):.0f}m {water_zh}{terrain_zh}，包含{s_txt}，搜寻目标为{t_txt}。"


def plan_scene_with_llm(
    prompt,
    registry,
    seed=42,
    *,
    mode='auto',
    base_url=None,
    model=None,
    api_key=None,
    timeout_s=45,
    caller=call_openai_compatible,
):
    """Plan a SceneSpec using an LLM (or graceful fallback to rule parser when mode='auto')."""
    if mode not in {'auto', 'llm', 'rule'}:
        raise ValueError('planner mode must be auto, llm, or rule')

    if mode == 'rule':
        spec = parse_scene_text(prompt, seed=seed, registry=registry)
        spec['planner_meta'] = {'mode': 'rule', 'summary_zh': _auto_summary_zh(spec, registry)}
        return spec

    cfg = resolve_llm_config(base_url=base_url, model=model, api_key=api_key)
    is_local = ('localhost' in cfg['base_url']) or ('127.0.0.1' in cfg['base_url'])
    has_creds = bool(cfg.get('api_key')) or is_local

    if not has_creds:
        if mode == 'llm':
            raise RuntimeError(
                '当前选择了大模型模式，但尚未填写 API Key。请在「模型配置」中填入 Key，或切换为本地 Ollama / 内置离线规则。'
            )
        spec = parse_scene_text(prompt, seed=seed, registry=registry)
        spec['planner_meta'] = {
            'mode': 'rule_fallback',
            'reason': '未配置大模型接口，已自动使用内置离线规则',
            'summary_zh': _auto_summary_zh(spec, registry),
        }
        return spec

    system_prompt = build_system_prompt(registry)
    try:
        raw_text = caller(system_prompt, prompt, cfg, timeout_s=timeout_s)
        raw_obj = extract_json_object(raw_text)
        spec = validate_and_normalize_spec(
            raw_obj,
            prompt,
            registry,
            seed=seed,
            planner_meta={'mode': 'llm', 'base_url': cfg['base_url'], 'model': cfg['model']},
        )
        if not spec['planner_meta'].get('summary_zh'):
            spec['planner_meta']['summary_zh'] = _auto_summary_zh(spec, registry)
        return spec
    except Exception as exc:
        if mode == 'llm':
            raise RuntimeError(f'大模型解析失败: {exc}') from exc
        spec = parse_scene_text(prompt, seed=seed, registry=registry)
        spec['planner_meta'] = {
            'mode': 'rule_fallback',
            'reason': f'大模型调用异常，已自动回退离线规则 ({exc})',
            'summary_zh': _auto_summary_zh(spec, registry),
        }
        return spec


def plan_scene_with_harness(
    prompt,
    registry,
    seed=42,
    *,
    mode='auto',
    base_url=None,
    model=None,
    api_key=None,
    timeout_s=45,
    caller=call_openai_compatible,
):
    """Run LLM/rule scene planning wrapped in the 5-Gate Verification Harness with bounded self-repair."""
    spec = plan_scene_with_llm(
        prompt,
        registry,
        seed=seed,
        mode=mode,
        base_url=base_url,
        model=model,
        api_key=api_key,
        timeout_s=timeout_s,
        caller=caller,
    )
    repairs = []
    check = evaluate_scene_gates(spec, registry)

    # Step 1: If LLM was used and a gate failed, give LLM one feedback-guided repair turn
    if not check['all_passed'] and spec.get('planner_meta', {}).get('mode') == 'llm':
        failed_desc = '; '.join(
            f"{g['name']}: {g['detail']}" for g in check['gates'] if not g['passed']
        )
        cfg = resolve_llm_config(base_url=base_url, model=model, api_key=api_key)
        repair_prompt = (
            f"Original user request: {prompt}\n"
            f"Your previous JSON failed verification gates: {failed_desc}\n"
            "Fix the JSON (e.g., enlarge seabed width_m/depth_m, reduce blocking obstacle counts, "
            "or ensure a clear corridor) and output ONLY the corrected JSON."
        )
        try:
            raw_text = caller(build_system_prompt(registry), repair_prompt, cfg, timeout_s=timeout_s)
            raw_obj = extract_json_object(raw_text)
            repaired_spec = validate_and_normalize_spec(
                raw_obj,
                prompt,
                registry,
                seed=seed,
                planner_meta=spec['planner_meta'],
            )
            repaired_check = evaluate_scene_gates(repaired_spec, registry)
            if repaired_check['gates_passed'] >= check['gates_passed']:
                spec = repaired_spec
                check = repaired_check
                repairs.append(f'LLM 根据门控反馈自动修正 ({failed_desc})')
        except Exception:
            pass

    # Step 2: Deterministic harness self-repair if reachability or scale gate still fails
    if not check['all_passed']:
        candidate = copy.deepcopy(spec)
        # Try enlarging seabed + stepping seed up to 3 times
        for attempt in range(1, 4):
            sb = candidate['seabed']
            if not check['gates'][1]['passed'] or not check['gates'][3]['passed']:
                sb['width_m'] = min(28.0, float(sb['width_m']) + 2.0)
                sb['depth_m'] = min(24.0, float(sb['depth_m']) + 2.0)
                rov_x = round(-0.5 * sb['width_m'] + 2.2, 2)
                rov_z = round(max(1.5, seabed_height(rov_x, 0.0, sb) + 1.3), 3)
                candidate['rov_start_m'] = [rov_x, 0.0, rov_z]
            candidate['seed'] = int(seed) + attempt * 17
            trial_check = evaluate_scene_gates(candidate, registry)
            if trial_check['gates_passed'] > check['gates_passed'] or trial_check['all_passed']:
                spec = candidate
                check = trial_check
                repairs.append(
                    f"门控自动扩宽海床至 {sb['width_m']:.0f}×{sb['depth_m']:.0f} m 并重排种子以保证航路可达"
                )
                if check['all_passed']:
                    break

    meta = dict(spec.get('planner_meta') or {'mode': mode})
    if not meta.get('summary_zh'):
        meta['summary_zh'] = _auto_summary_zh(spec, registry)
    spec['planner_meta'] = meta

    return {
        'spec': spec,
        'layout': check['layout'],
        'planner_meta': meta,
        'summary_zh': meta['summary_zh'],
        'gates': check['gates'],
        'gates_passed': check['gates_passed'],
        'gates_total': check['gates_total'],
        'all_passed': check['all_passed'],
        'repairs': repairs,
    }
