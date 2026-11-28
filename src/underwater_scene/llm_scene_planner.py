"""Provider-agnostic LLM SceneSpec planner (OpenAI-compatible HTTP API, stdlib only) with strict validation."""

import json
import os
import re
import urllib.error
import urllib.request

from .asset_resolver import resolve_unknown_term
from .g1_parametric_assets import G1_FAMILIES
from .text_to_scene import (
    VERSION as BASE_VERSION,
    parse_scene_text,
    seabed_height,
)


PLANNER_VERSION = 'llm-scene-planner-0.1.0'
ALLOWED_ZONES = {'any', 'left', 'right', 'center', 'near', 'far', 'behind_portal'}
ALLOWED_PATTERNS = {'single', 'in_row', 'around', 'scattered'}
ALLOWED_WATER = {'clear', 'coastal', 'turbid'}
ALLOWED_TERRAIN = {'flat', 'undulating'}

SPECIAL_ASSETS = {
    'pipeline_chain': {
        'id': 'pipeline_chain',
        'category': 'industrial_composite',
        'size_m': [3.7, 1.3, 0.4],
        'tags_zh': ['海底管线', '工业管线', '管道'],
        'tags_en': ['pipeline', 'industrial_pipeline'],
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
        '(SceneSpec) that a deterministic geometric layout solver will turn into a 7-layer Isaac Sim USD scene.\n\n'
        'CRITICAL RULES:\n'
        '1. Output ONLY valid JSON (no prose outside JSON). Do NOT output raw (x, y, z) coordinates.\n'
        '2. ONLY use asset_id values from the REGISTERED LOCAL ASSET CATALOG below:\n'
        f'{catalog_block}\n\n'
        '3. Output schema:\n'
        '{\n'
        '  "seabed": {\n'
        '    "width_m": 16.0,            // float in [10, 32]\n'
        '    "depth_m": 12.0,            // float in [10, 32]\n'
        '    "terrain_mode": "flat" | "undulating",\n'
        '    "amplitude_m": 0.35         // 0.0 for flat, 0.2..0.55 for undulating\n'
        '  },\n'
        '  "water_preset": "clear" | "coastal" | "turbid",\n'
        '  "items": [\n'
        '    {\n'
        '      "asset_id": "<id from catalog>",\n'
        '      "count": 1,               // int in [1, 6]\n'
        '      "zone": "any" | "left" | "right" | "center" | "near" | "far" | "behind_portal",\n'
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
    width_m = max(10.0, min(32.0, float(seabed_in.get('width_m', 16.0))))
    depth_m = max(10.0, min(32.0, float(seabed_in.get('depth_m', 12.0))))
    terrain_mode = str(seabed_in.get('terrain_mode', 'flat')).lower()
    if terrain_mode not in ALLOWED_TERRAIN:
        terrain_mode = 'flat'
    amplitude_m = float(seabed_in.get('amplitude_m', 0.35 if terrain_mode == 'undulating' else 0.0))
    amplitude_m = max(0.0, min(0.6, amplitude_m)) if terrain_mode == 'undulating' else 0.0

    water_preset = str(raw_spec.get('water_preset', 'coastal')).lower()
    if water_preset not in ALLOWED_WATER:
        water_preset = 'coastal'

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
            # Universal fallback: never silently drop an unknown object requested by LLM!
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
        if role == 'target' and aid not in (
            'portal_frame', 'pipeline_chain', 'rock_outcrop_coastal',
            'g1_artificial_reef', 'g1_jacket', 'g1_culvert', 'g1_suspended_lines',
        ) and seen_targets == 0:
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

    # Ensure exactly one target exists
    if seen_targets == 0:
        promoted = False
        for it in normalized_items:
            if it['asset_id'] in ('bleach_bottle', 'plastic_crate', 'lifebuoy', 'treasure_chest') and it['count'] == 1:
                it['role'] = 'target'
                promoted = True
                break
        if not promoted:
            has_gate = any(it['asset_id'] in ('portal_frame', 'g1_culvert') for it in normalized_items)
            normalized_items.append({
                'asset_id': 'bleach_bottle',
                'count': 1,
                'zone': 'behind_portal' if has_gate else 'far',
                'pattern': 'single',
                'anchor_asset_id': None,
                'role': 'target',
                'matched_keyword': 'default_target',
                'source_clause': '(auto-added target for reachability verification)',
            })

    # Auto-expand seabed if multiple large G1 structures are present
    g1_count = sum(it['count'] for it in normalized_items if it['asset_id'].startswith('g1_'))
    if g1_count >= 2:
        width_m = max(width_m, 20.0)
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

    return {
        'version': BASE_VERSION,
        'planner_version': PLANNER_VERSION,
        'planner_meta': planner_meta or {'mode': 'llm'},
        'prompt': prompt.strip(),
        'seed': int(seed),
        'water_preset': water_preset,
        'seabed': seabed_cfg,
        'rov_start_m': [rov_x, 0.0, rov_z],
        'items': normalized_items,
    }


def resolve_llm_config(base_url=None, model=None, api_key=None):
    """Resolve OpenAI-compatible endpoint settings from CLI args or environment variables."""
    key = (
        api_key
        or os.environ.get('LLM_API_KEY')
        or os.environ.get('DEEPSEEK_API_KEY')
        or os.environ.get('DASHSCOPE_API_KEY')
        or os.environ.get('OPENAI_API_KEY')
    )
    url = base_url or os.environ.get('LLM_BASE_URL') or os.environ.get('OPENAI_BASE_URL')
    if not url:
        if os.environ.get('DEEPSEEK_API_KEY') and not os.environ.get('OPENAI_API_KEY'):
            url = 'https://api.deepseek.com/v1'
        elif os.environ.get('DASHSCOPE_API_KEY') and not os.environ.get('OPENAI_API_KEY'):
            url = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
        else:
            url = 'https://api.openai.com/v1'
    mdl = model or os.environ.get('LLM_MODEL') or os.environ.get('OPENAI_MODEL')
    if not mdl:
        if 'deepseek' in url:
            mdl = 'deepseek-chat'
        elif 'dashscope' in url:
            mdl = 'qwen-plus'
        elif 'localhost' in url or '127.0.0.1' in url:
            mdl = 'qwen2.5:7b'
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
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        body = json.loads(resp.read().decode('utf-8'))
    return body['choices'][0]['message']['content']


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
        spec['planner_meta'] = {'mode': 'rule'}
        return spec

    cfg = resolve_llm_config(base_url=base_url, model=model, api_key=api_key)
    is_local = ('localhost' in cfg['base_url']) or ('127.0.0.1' in cfg['base_url'])
    has_creds = bool(cfg.get('api_key')) or is_local

    if not has_creds:
        if mode == 'llm':
            raise RuntimeError(
                'LLM mode requested but no API key or local endpoint configured. '
                'Set LLM_API_KEY / DEEPSEEK_API_KEY / DASHSCOPE_API_KEY / OPENAI_API_KEY, '
                'or pass --base-url http://localhost:11434/v1 for local Ollama.'
            )
        spec = parse_scene_text(prompt, seed=seed, registry=registry)
        spec['planner_meta'] = {'mode': 'rule_fallback', 'reason': 'no_llm_credentials'}
        return spec

    system_prompt = build_system_prompt(registry)
    try:
        raw_text = caller(system_prompt, prompt, cfg, timeout_s=timeout_s)
        raw_obj = extract_json_object(raw_text)
        return validate_and_normalize_spec(
            raw_obj,
            prompt,
            registry,
            seed=seed,
            planner_meta={'mode': 'llm', 'base_url': cfg['base_url'], 'model': cfg['model']},
        )
    except Exception as exc:
        if mode == 'llm':
            raise RuntimeError(f'LLM SceneSpec planning failed: {exc}') from exc
        spec = parse_scene_text(prompt, seed=seed)
        spec['planner_meta'] = {'mode': 'rule_fallback', 'reason': f'llm_error: {exc}'}
        return spec
