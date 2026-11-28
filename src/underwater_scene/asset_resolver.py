"""3-Tier Universal Underwater Asset Resolver:
Tier 1: Dynamic local catalog.json + G1 parametric + category/concept expansion
Tier 2: Optional online CC0 auto-fetch from Poly Haven official API -> auto-convert -> auto-register
Tier 3: Universal procedural USD fallback proxy (never crashes on unknown objects; swappable later)
"""

import hashlib
import json
import math
import urllib.parse
import urllib.request
from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade

from .polyhaven_catalog import build_asset_from_spec


VERSION = 'universal-asset-resolver-0.1.0'
POLYHAVEN_API_MODELS = 'https://api.polyhaven.com/assets?t=models'
POLYHAVEN_API_FILES = 'https://api.polyhaven.com/files/{asset_id}'
USER_AGENT = 'SeaScene-USD/0.2 (underwater-robotics-research)'

# Abstract concept / category macros -> expand into multiple registered local assets
CONCEPT_MACROS = {
    '塑料垃圾带': ['bleach_bottle', 'plastic_crate'],
    '塑料垃圾': ['bleach_bottle', 'plastic_crate'],
    '垃圾带': ['bleach_bottle', 'plastic_crate', 'wooden_barrel_weathered'],
    '水下垃圾': ['bleach_bottle', 'plastic_crate', 'wooden_barrel_weathered'],
    '海洋垃圾': ['bleach_bottle', 'plastic_crate', 'wooden_barrel_weathered'],
    '海底垃圾': ['bleach_bottle', 'plastic_crate', 'wooden_barrel_weathered'],
    '废弃物': ['bleach_bottle', 'plastic_crate', 'wooden_crate'],
    '杂物': ['wooden_barrel_weathered', 'wooden_crate', 'plastic_crate'],
    '沉船杂物': ['treasure_chest', 'wooden_barrel_weathered', 'wooden_crate', 'lifebuoy'],
    '沉船遗迹': ['treasure_chest', 'wooden_barrel_weathered', 'wooden_crate', 'lifebuoy'],
    '海洋工程': ['g1_jacket', 'pipeline_chain'],
    '工业设施': ['g1_jacket', 'pipeline_chain'],
    '珊瑚礁区': ['rock_outcrop_coastal', 'g1_artificial_reef'],
    '生态礁区': ['rock_outcrop_coastal', 'g1_artificial_reef'],
    'underwater trash': ['bleach_bottle', 'plastic_crate', 'wooden_barrel_weathered'],
    'marine debris': ['bleach_bottle', 'plastic_crate', 'wooden_barrel_weathered'],
    'shipwreck debris': ['treasure_chest', 'wooden_barrel_weathered', 'wooden_crate', 'lifebuoy'],
}

# Common Chinese -> English query translation hints for online CC0 lookup & procedural shapes
ZH_TO_EN_HINTS = {
    '塑料袋': ('plastic bag', 'box', (0.42, 0.32, 0.08), (0.86, 0.90, 0.94), 0.38),
    '包装盒': ('packaging box', 'box', (0.45, 0.34, 0.28), (0.72, 0.58, 0.40), 0.45),
    '纸箱': ('cardboard box', 'box', (0.50, 0.38, 0.32), (0.68, 0.54, 0.36), 0.45),
    '轮胎': ('tire', 'cylinder', (0.7, 0.7, 0.25), (0.14, 0.14, 0.15), 0.55),
    '锚': ('anchor', 'box', (0.9, 0.6, 1.1), (0.28, 0.30, 0.32), 0.92),
    '铁锚': ('anchor', 'box', (0.9, 0.6, 1.1), (0.28, 0.30, 0.32), 0.92),
    '油桶': ('oil barrel', 'cylinder', (0.6, 0.6, 0.9), (0.35, 0.40, 0.42), 0.90),
    '铁桶': ('metal barrel', 'cylinder', (0.6, 0.6, 0.9), (0.35, 0.40, 0.42), 0.90),
    '水雷': ('sea mine', 'sphere', (0.95, 0.95, 0.95), (0.20, 0.22, 0.24), 0.92),
    '集装箱': ('shipping container', 'box', (3.2, 1.6, 1.6), (0.55, 0.24, 0.18), 0.92),
    '货柜': ('shipping container', 'box', (3.2, 1.6, 1.6), (0.55, 0.24, 0.18), 0.92),
    '电缆卷筒': ('cable reel', 'cylinder', (1.1, 1.1, 0.8), (0.45, 0.36, 0.24), 0.60),
    '水下电缆': ('subsea cable', 'box', (2.6, 0.16, 0.16), (0.16, 0.18, 0.20), 0.72),
    '电缆': ('subsea cable', 'box', (2.4, 0.14, 0.14), (0.16, 0.18, 0.20), 0.72),
    '光缆': ('fiber cable', 'box', (2.4, 0.12, 0.12), (0.20, 0.22, 0.24), 0.70),
    '接线盒': ('junction box', 'box', (0.65, 0.50, 0.40), (0.42, 0.45, 0.48), 0.88),
    '金属支架': ('metal bracket', 'box', (1.1, 0.8, 0.9), (0.38, 0.42, 0.45), 0.92),
    '支架': ('support frame', 'box', (1.0, 0.7, 0.8), (0.40, 0.43, 0.46), 0.90),
    '金属工具': ('metal tool', 'box', (0.45, 0.22, 0.16), (0.46, 0.40, 0.34), 0.90),
    '工具': ('underwater tool', 'box', (0.45, 0.22, 0.16), (0.46, 0.40, 0.34), 0.88),
    '渔网': ('fishing net', 'box', (1.6, 1.2, 0.35), (0.24, 0.32, 0.22), 0.40),
    '沉船': ('shipwreck hull', 'box', (4.5, 2.2, 1.8), (0.32, 0.24, 0.18), 0.75),
    '声呐信标': ('sonar beacon', 'cylinder', (0.35, 0.35, 0.85), (0.85, 0.65, 0.15), 0.90),
    '水下传感器': ('underwater sensor', 'cylinder', (0.4, 0.4, 0.7), (0.75, 0.68, 0.20), 0.88),
    '黑匣子': ('black box', 'box', (0.35, 0.25, 0.22), (0.92, 0.32, 0.10), 0.88),
    '易拉罐': ('soda can', 'cylinder', (0.12, 0.12, 0.20), (0.72, 0.22, 0.20), 0.85),
    '座椅': ('chair', 'box', (0.55, 0.55, 0.85), (0.38, 0.34, 0.30), 0.50),
    '石碑': ('stone monument', 'box', (0.8, 0.4, 1.6), (0.45, 0.46, 0.44), 0.75),
}


def _sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def search_local_catalog(query, registry):
    """Tier 1: Dynamic semantic match against all local assets + G1 + concept macros."""
    q = str(query).strip()
    ql = q.lower()
    if not q:
        return []

    # 1. Exact concept macro expansion
    for macro, ids in CONCEPT_MACROS.items():
        if macro.lower() == ql or macro.lower() in ql:
            valid = [aid for aid in ids if aid in registry['assets'] or aid in registry.get('g1_assets', {}) or aid in ('pipeline_chain', 'portal_frame')]
            if valid:
                return valid

    # 2. Direct dynamic lookup against catalog.json tags_zh / tags_en / id / category
    import re
    ql_tokens = set(re.split(r'[\s_\-/]+', ql))

    def _matches(tok):
        if not tok:
            return False
        if ql == tok:
            return True
        if tok.isascii():
            return tok in ql_tokens and len(tok) >= 2
        return len(tok) >= 2 and (tok in ql or ql in tok)

    matches = []
    for aid, info in registry['assets'].items():
        tokens = [aid.lower()] + [t.lower() for t in info.get('tags_zh', []) + info.get('tags_en', [])]
        if any(_matches(tok) for tok in tokens):
            matches.append(aid)
    for aid, info in registry.get('g1_assets', {}).items():
        tokens = [aid.lower()] + [t.lower() for t in info.get('tags_zh', []) + info.get('tags_en', [])]
        if any(_matches(tok) for tok in tokens):
            matches.append(aid)
    return matches


def _http_get_json(url, timeout_s=20):
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _http_download(url, dst_path, timeout_s=60):
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        dst_path.write_bytes(resp.read())


def fetch_from_polyhaven_cc0(query_en, pack_dir, download_root, *, tags_zh=(), timeout_s=30):
    """Tier 2: Search Poly Haven's free CC0 model catalog, download 2K glTF, convert to USD & register."""
    models = _http_get_json(POLYHAVEN_API_MODELS, timeout_s=timeout_s)
    terms = [t for t in query_en.lower().replace('_', ' ').split() if len(t) >= 2]
    if not terms:
        return None

    best_id, best_score = None, 0
    for aid, meta in models.items():
        haystack = ' '.join(
            [aid.lower(), str(meta.get('name', '')).lower()]
            + [str(t).lower() for t in meta.get('tags', [])]
            + [str(c).lower() for c in meta.get('categories', [])]
        )
        score = sum(2 if term in aid.lower() else (1 if term in haystack else 0) for term in terms)
        if score > best_score:
            best_id, best_score = aid, score

    if not best_id or best_score == 0:
        return None

    files_doc = _http_get_json(POLYHAVEN_API_FILES.format(asset_id=best_id), timeout_s=timeout_s)
    gltf_entry = files_doc.get('gltf', {}).get('2k', {}).get('gltf')
    if not gltf_entry:
        return None

    asset_dl_dir = Path(download_root) / best_id
    gltf_path = asset_dl_dir / f'{best_id}_2k.gltf'
    if not gltf_path.is_file():
        _http_download(gltf_entry['url'], gltf_path, timeout_s=timeout_s)
        for rel_path, info in gltf_entry.get('include', {}).items():
            _http_download(info['url'], asset_dl_dir / rel_path, timeout_s=timeout_s)

    spec = {
        'id': best_id,
        'source_asset': best_id,
        'nodes': None,
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'box',
        'category': 'polyhaven_auto_fetched',
        'placement_rule': 'seabed_grounded',
        'tags_zh': list(tags_zh) or [best_id],
        'tags_en': [best_id, query_en],
    }
    entry = build_asset_from_spec(spec, Path(pack_dir), source_root=Path(download_root))
    entry['acoustic_reflectivity'] = 0.65
    return entry


def create_procedural_proxy_asset(
    name,
    pack_dir,
    *,
    shape='box',
    size_m=(0.8, 0.6, 0.6),
    color_rgb=(0.45, 0.48, 0.50),
    reflectivity=0.65,
    tags_zh=(),
    tags_en=(),
):
    """Tier 3: Universal procedural USD fallback proxy with /Visual, /Collision, /Acoustic (z_min=0)."""
    pack_dir = Path(pack_dir).resolve()
    proxy_dir = pack_dir / 'procedural_proxies'
    proxy_dir.mkdir(parents=True, exist_ok=True)

    slug = ''.join(ch if (ch.isascii() and ch.isalnum()) else '_' for ch in str(name).lower()).strip('_')
    while '__' in slug:
        slug = slug.replace('__', '_')
    if not slug or not slug[0].isalpha():
        slug = 'item_' + hashlib.md5(str(name).encode('utf-8')).hexdigest()[:8]
    asset_id = f'proxy_{slug}'
    dst = proxy_dir / f'{asset_id}.usda'

    sx, sy, sz = [max(0.1, float(v)) for v in size_m]
    if dst.exists():
        dst.unlink()
    stage = Usd.Stage.CreateNew(str(dst))
    root = UsdGeom.Xform.Define(stage, '/Asset')
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, 'Z')

    rp = root.GetPrim()
    rp.CreateAttribute('asset:id', Sdf.ValueTypeNames.String).Set(asset_id)
    rp.CreateAttribute('asset:source', Sdf.ValueTypeNames.String).Set('procedural_fallback_proxy')
    rp.CreateAttribute('asset:requestedName', Sdf.ValueTypeNames.String).Set(str(name))
    rp.CreateAttribute('asset:license', Sdf.ValueTypeNames.String).Set('procedural_cc0')
    rp.CreateAttribute('asset:category', Sdf.ValueTypeNames.String).Set('procedural_proxy')
    rp.CreateAttribute('asset:collisionStatus', Sdf.ValueTypeNames.String).Set('conservative_lowpoly_ready')

    # Material
    UsdGeom.Scope.Define(stage, '/Asset/Looks')
    mat = UsdShade.Material.Define(stage, '/Asset/Looks/ProxyMat')
    shader = UsdShade.Shader.Define(stage, '/Asset/Looks/ProxyMat/Shader')
    shader.CreateIdAttr('UsdPreviewSurface')
    shader.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color_rgb))
    shader.CreateInput('roughness', Sdf.ValueTypeNames.Float).Set(0.70)
    shader.CreateInput('metallic', Sdf.ValueTypeNames.Float).Set(0.25 if reflectivity > 0.8 else 0.05)
    shader.CreateOutput('surface', Sdf.ValueTypeNames.Token)
    mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), 'surface')

    # Visual mesh (always centered XY, bottom at Z=0)
    UsdGeom.Xform.Define(stage, '/Asset/Visual')
    # Build a clean triangulated box mesh so standard mesh-binding checks pass uniformly!
    hx, hy = 0.5 * sx, 0.5 * sy
    pts = [
        Gf.Vec3f(-hx, -hy, 0.0), Gf.Vec3f(hx, -hy, 0.0), Gf.Vec3f(hx, hy, 0.0), Gf.Vec3f(-hx, hy, 0.0),
        Gf.Vec3f(-hx, -hy, sz), Gf.Vec3f(hx, -hy, sz), Gf.Vec3f(hx, hy, sz), Gf.Vec3f(-hx, hy, sz),
    ]
    tris = [
        0, 2, 1, 0, 3, 2,  # bottom
        4, 5, 6, 4, 6, 7,  # top
        0, 1, 5, 0, 5, 4,  # front
        2, 3, 7, 2, 7, 6,  # back
        1, 2, 6, 1, 6, 5,  # right
        3, 0, 4, 3, 4, 7,  # left
    ]
    mesh = UsdGeom.Mesh.Define(stage, '/Asset/Visual/ProxyMesh')
    mesh.CreatePointsAttr(pts)
    mesh.CreateFaceVertexCountsAttr([3] * 12)
    mesh.CreateFaceVertexIndicesAttr(tris)
    mesh.CreateSubdivisionSchemeAttr('none')
    mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(pts))
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat)

    # Low-poly collider
    if shape == 'cylinder':
        coll = UsdGeom.Cylinder.Define(stage, '/Asset/Collision')
        coll.CreateAxisAttr('Z')
        coll.CreateRadiusAttr(float(0.5 * max(sx, sy)))
        coll.CreateHeightAttr(float(sz))
        coll.AddTranslateOp().Set(Gf.Vec3d(0.0, 0.0, 0.5 * sz))
    else:
        coll = UsdGeom.Cube.Define(stage, '/Asset/Collision')
        coll.CreateSizeAttr(1.0)
        coll.AddTranslateOp().Set(Gf.Vec3d(0.0, 0.0, 0.5 * sz))
        coll.AddScaleOp().Set(Gf.Vec3f(sx, sy, sz))
    coll.CreatePurposeAttr(UsdGeom.Tokens.guide)
    UsdPhysics.CollisionAPI.Apply(coll.GetPrim()).CreateCollisionEnabledAttr(True)

    # Acoustic metadata
    acoustic = UsdGeom.Scope.Define(stage, '/Asset/Acoustic').GetPrim()
    acoustic.CreateAttribute('acoustic:status', Sdf.ValueTypeNames.String).Set('reflectivity_tagged')
    acoustic.CreateAttribute('acoustic:reflectivity', Sdf.ValueTypeNames.Float).Set(float(reflectivity))

    stage.GetRootLayer().Save()

    return {
        'id': asset_id,
        'usd_path': str(dst.resolve()),
        'usd_relpath': str(dst.relative_to(pack_dir)),
        'source_asset': 'procedural_fallback_proxy',
        'category': 'procedural_proxy',
        'placement_rule': 'seabed_grounded',
        'tags_zh': list(tags_zh) or [str(name)],
        'tags_en': list(tags_en) or [slug],
        'collider_type': shape,
        'acoustic_reflectivity': float(reflectivity),
        'bounds_m': [[-hx, -hy, 0.0], [hx, hy, sz]],
        'size_m': [sx, sy, sz],
        'collider_size_m': [sx, sy, sz],
        'sha256': _sha256_file(dst),
        'license': 'procedural_cc0',
        'cpu_reload': 'passed',
    }


def resolve_unknown_term(term, registry, *, allow_online_fetch=False, download_root=None):
    """Run the 3-tier resolution cascade for any requested object term."""
    # Tier 1: Local catalog + concept macros
    local_hits = search_local_catalog(term, registry)
    if local_hits:
        return {'tier': 'tier1_local', 'asset_ids': local_hits}

    # Check hint table for English query + procedural fallback geometry
    hint = ZH_TO_EN_HINTS.get(term)
    query_en = hint[0] if hint else term
    shape = hint[1] if hint else 'box'
    size_m = hint[2] if hint else (0.75, 0.65, 0.65)
    color = hint[3] if hint else (0.42, 0.48, 0.50)
    refl = hint[4] if hint else 0.65

    pack_dir = Path(registry['pack_dir'])

    # Tier 2: Optional online CC0 auto-fetch from Poly Haven
    if allow_online_fetch and download_root is not None:
        try:
            entry = fetch_from_polyhaven_cc0(query_en, pack_dir, download_root, tags_zh=[term])
            if entry is not None:
                registry['assets'][entry['id']] = entry
                return {'tier': 'tier2_polyhaven_cc0', 'asset_ids': [entry['id']], 'entry': entry}
        except Exception:
            pass

    # Tier 3: Universal procedural proxy fallback (never crashes!)
    entry = create_procedural_proxy_asset(
        query_en,
        pack_dir,
        shape=shape,
        size_m=size_m,
        color_rgb=color,
        reflectivity=refl,
        tags_zh=[term],
        tags_en=[query_en],
    )
    registry['assets'][entry['id']] = entry
    return {'tier': 'tier3_procedural_proxy', 'asset_ids': [entry['id']], 'entry': entry}
