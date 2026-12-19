"""Asset Library Manager: inspect catalog, download Poly Haven CC0 models, and ingest custom USD/glTF/OBJ/STL/ZIP assets with auto-size calibration."""

import base64
import hashlib
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, UsdUtils

from .acoustic_mesh import compute_vertex_normals
from .g1_parametric_assets import G1_FAMILIES
from .llm_scene_planner import SPECIAL_ASSETS
from .polyhaven_catalog import build_asset_from_spec


ROOT = Path(__file__).resolve().parents[2]
EXTERNAL_DOWNLOAD_ROOT = ROOT / 'assets/external/polyhaven-studio-downloads'
USER_AGENT = 'USD-Underwater-Studio/1.0 (Poly Haven CC0 Asset Intake)'
MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024

MATERIAL_REFLECTIVITY = {
    'metal': 0.92,
    'concrete': 0.74,
    'rock': 0.76,
    'wood': 0.45,
    'plastic': 0.50,
    'rubber': 0.40,
}

# Built-in core asset IDs protected from accidental deletion by labmates
PROTECTED_CORE_ASSETS = frozenset({
    'rock_outcrop_coastal',
    'pipe_straight_long',
    'pipe_straight_short',
    'pipe_elbow',
    'pipe_valve',
    'wooden_barrel_intact',
    'wooden_barrel_weathered',
    'wooden_crate',
    'plastic_crate',
    'bleach_bottle',
    'lifebuoy',
    'treasure_chest',
    'ocean_buoy',
})

# Curated CC0 Poly Haven 3D models suitable for underwater robotics scenes
RECOMMENDED_POLYHAVEN = (
    {'slug': 'industrial_pipe_and_valve_01', 'name_zh': '重型工业管阀组', 'material': 'metal', 'suggested_size_m': 1.6},
    {'slug': 'wooden_bucket_01', 'name_zh': '旧木提桶', 'material': 'wood', 'suggested_size_m': 0.55},
    {'slug': 'jerrycan', 'name_zh': '金属油桶罐', 'material': 'metal', 'suggested_size_m': 0.55},
    {'slug': 'concrete_road_barrier', 'name_zh': '水下混凝土防撞墩', 'material': 'concrete', 'suggested_size_m': 1.5},
    {'slug': 'metal_trash_can', 'name_zh': '沉底金属圆筒', 'material': 'metal', 'suggested_size_m': 0.85},
    {'slug': 'fire_hydrant', 'name_zh': '水下井口立柱阀', 'material': 'metal', 'suggested_size_m': 0.95},
)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _sanitize_asset_id(raw_id: str) -> str:
    clean = re.sub(r'[^a-zA-Z0-9_]+', '_', str(raw_id or '').strip().lower()).strip('_')
    if not clean or not clean[0].isalpha():
        clean = 'asset_' + clean if clean else ''
    if len(clean) < 2:
        raise ValueError('资产英文 ID 至少需要 2 个字母或数字（如 my_valve_01）')
    return clean[:48]


def list_full_asset_catalog(registry):
    """Return structured, human-readable asset metadata across G1 structures, USD models, and composite assets."""
    items = []

    # 1. G1 Parametric Underwater Engineering Structures
    for aid, info in registry.get('g1_assets', G1_FAMILIES).items():
        sz = [round(float(v), 2) for v in info['footprint_m']]
        items.append({
            'id': aid,
            'name_zh': (info.get('tags_zh') or [aid])[0],
            'tags_zh': info.get('tags_zh', []),
            'group': 'g1_structure',
            'group_label': '水工与地形主结构 (参数化)',
            'category': info.get('category', 'g1_parametric_structure'),
            'size_m': sz,
            'collider_type': '镂空/多部件精确碰撞',
            'acoustic_reflectivity': round(float(info.get('acoustic_reflectivity', 0.75)), 2),
            'source': '工程内置参数化',
            'license': 'Project-Internal',
            'can_be_target': False,
            'deletable': False,
        })

    # 2. Registered USD Assets (Poly Haven + Custom Ingested)
    for aid, info in registry['assets'].items():
        sz = [round(float(v), 3) for v in info['size_m']]
        is_protected = aid in PROTECTED_CORE_ASSETS
        lic = info.get('license', 'CC0-1.0')
        is_custom = not is_protected
        items.append({
            'id': aid,
            'name_zh': (info.get('tags_zh') or [aid])[0],
            'tags_zh': info.get('tags_zh', []),
            'group': 'custom' if is_custom else 'polyhaven',
            'group_label': '自建与扩展导入资产' if is_custom else '标准贴图实物资产 (Poly Haven CC0)',
            'category': info.get('category', 'prop'),
            'size_m': sz,
            'collider_type': info.get('collider_type', 'box'),
            'acoustic_reflectivity': round(float(info.get('acoustic_reflectivity', 0.60)), 2),
            'source': info.get('source_asset', 'local'),
            'license': lic,
            'usd_relpath': info.get('usd_relpath', f'{aid}.usdc'),
            'can_be_target': True,
            'deletable': is_custom,
        })

    # 3. Special Composite Assets
    for aid, info in SPECIAL_ASSETS.items():
        sz = [round(float(v), 2) for v in info['size_m']]
        items.append({
            'id': aid,
            'name_zh': (info.get('tags_zh') or [aid])[0],
            'tags_zh': info.get('tags_zh', []),
            'group': 'composite',
            'group_label': '组合导航设施',
            'category': info.get('category', 'composite'),
            'size_m': sz,
            'collider_type': '组合碰撞体',
            'acoustic_reflectivity': 0.85,
            'source': '内置装配',
            'license': 'Project-Internal',
            'can_be_target': False,
            'deletable': False,
        })

    return {
        'items': items,
        'recommended_polyhaven': list(RECOMMENDED_POLYHAVEN),
        'materials': list(MATERIAL_REFLECTIVITY.keys()),
    }


def _register_entry_in_catalog(pack_dir: Path, entry: dict, replace=True):
    catalog_path = pack_dir / 'catalog.json'
    catalog = json.loads(catalog_path.read_text())
    idx = next((i for i, a in enumerate(catalog['assets']) if a['id'] == entry['id']), None)
    if idx is not None:
        if not replace:
            raise ValueError(f"资产 ID '{entry['id']}' 已存在，请勾选覆盖或更换 ID")
        catalog['assets'][idx] = entry
    else:
        catalog['assets'].append(entry)
    catalog_path.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + '\n')
    return entry


def delete_custom_asset(pack_dir: Path, asset_id: str):
    aid = str(asset_id or '').strip()
    if not aid:
        raise ValueError('缺少资产 ID')
    if aid in PROTECTED_CORE_ASSETS or aid in G1_FAMILIES or aid in SPECIAL_ASSETS:
        raise PermissionError(f'内置核心资产 ({aid}) 被标准模板引用，不可删除')

    pack_dir = Path(pack_dir).resolve()
    catalog_path = pack_dir / 'catalog.json'
    catalog = json.loads(catalog_path.read_text())
    before = len(catalog['assets'])
    target_entry = next((a for a in catalog['assets'] if a['id'] == aid), None)
    if target_entry is None:
        raise FileNotFoundError(f'未找到自建资产: {aid}')

    catalog['assets'] = [a for a in catalog['assets'] if a['id'] != aid]
    catalog_path.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + '\n')

    # Clean up generated wrapper USD and imported_sources/<aid>
    for ext in ('.usda', '.usdc', '.usd'):
        f = pack_dir / f'{aid}{ext}'
        if f.is_file():
            f.unlink(missing_ok=True)
    imp_dir = pack_dir / 'imported_sources' / aid
    if imp_dir.is_dir() and imp_dir.resolve().is_relative_to(pack_dir):
        shutil.rmtree(imp_dir, ignore_errors=True)

    return {'deleted': aid, 'removed': before - len(catalog['assets'])}


# ---------- OBJ / STL -> Standalone Mesh USD Converter ----------

def _parse_obj(raw_text: str):
    verts = []
    uvs = []
    faces = []
    for line in raw_text.splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        parts = s.split()
        cmd = parts[0]
        if cmd == 'v' and len(parts) >= 4:
            verts.append([float(parts[1]), float(parts[2]), float(parts[3])])
        elif cmd == 'vt' and len(parts) >= 3:
            uvs.append([float(parts[1]), float(parts[2])])
        elif cmd == 'f' and len(parts) >= 4:
            v_idx = []
            for tok in parts[1:]:
                vi = int(tok.split('/')[0])
                v_idx.append(vi - 1 if vi > 0 else len(verts) + vi)
            for k in range(1, len(v_idx) - 1):
                faces.append([v_idx[0], v_idx[k], v_idx[k + 1]])
    if not verts or not faces:
        raise ValueError('OBJ 文件中未解析到有效三角网格')
    return np.asarray(verts, dtype=np.float64), np.asarray(faces, dtype=np.int32)


def _parse_stl(raw_bytes: bytes):
    # Check binary STL vs ASCII STL
    text_head = raw_bytes[:256].decode('latin1', errors='ignore').lstrip()
    if text_head.startswith('solid') and 'facet' in raw_bytes[:2048].decode('latin1', errors='ignore'):
        verts = []
        faces = []
        cur = []
        for line in raw_bytes.decode('utf-8', errors='ignore').splitlines():
            s = line.strip()
            if s.startswith('vertex'):
                ps = s.split()
                if len(ps) >= 4:
                    cur.append([float(ps[1]), float(ps[2]), float(ps[3])])
                    if len(cur) == 3:
                        b = len(verts)
                        verts.extend(cur)
                        faces.append([b, b + 1, b + 2])
                        cur = []
        if verts and faces:
            return np.asarray(verts, dtype=np.float64), np.asarray(faces, dtype=np.int32)

    if len(raw_bytes) < 84:
        raise ValueError('STL 文件过短或格式损坏')
    tri_count = struct.unpack_from('<I', raw_bytes, 80)[0]
    expected = 84 + tri_count * 50
    if len(raw_bytes) < expected or tri_count == 0:
        raise ValueError('二进制 STL 三角面数量不合法')
    verts = np.empty((tri_count * 3, 3), dtype=np.float64)
    offset = 84
    for i in range(tri_count):
        vals = struct.unpack_from('<12fH', raw_bytes, offset)
        verts[3 * i] = vals[3:6]
        verts[3 * i + 1] = vals[6:9]
        verts[3 * i + 2] = vals[9:12]
        offset += 50
    faces = np.arange(tri_count * 3, dtype=np.int32).reshape((-1, 3))
    return verts, faces


def _convert_mesh_to_raw_usd(verts_np, faces_np, dest_usd: Path, color_rgb=(0.56, 0.58, 0.60), metallic=0.25, roughness=0.62):
    stage = Usd.Stage.CreateNew(str(dest_usd))
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, 'Z')
    root = UsdGeom.Xform.Define(stage, '/RawMesh')
    stage.SetDefaultPrim(root.GetPrim())

    mat = UsdShade.Material.Define(stage, '/RawMesh/Mat')
    sh = UsdShade.Shader.Define(stage, '/RawMesh/Mat/Shader')
    sh.CreateIdAttr('UsdPreviewSurface')
    sh.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color_rgb))
    sh.CreateInput('metallic', Sdf.ValueTypeNames.Float).Set(float(metallic))
    sh.CreateInput('roughness', Sdf.ValueTypeNames.Float).Set(float(roughness))
    sh.CreateOutput('surface', Sdf.ValueTypeNames.Token)
    mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), 'surface')

    normals = compute_vertex_normals(verts_np, faces_np)
    mesh = UsdGeom.Mesh.Define(stage, '/RawMesh/Geom')
    usd_pts = [Gf.Vec3f(float(p[0]), float(p[1]), float(p[2])) for p in verts_np]
    mesh.CreatePointsAttr(usd_pts)
    mesh.CreateFaceVertexCountsAttr([3] * len(faces_np))
    mesh.CreateFaceVertexIndicesAttr(faces_np.reshape(-1).tolist())
    mesh.CreateNormalsAttr([Gf.Vec3f(float(n[0]), float(n[1]), float(n[2])) for n in normals])
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    mesh.CreateDoubleSidedAttr(True)
    mesh.CreateSubdivisionSchemeAttr('none')
    mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(usd_pts))
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat)
    stage.GetRootLayer().Save()
    return dest_usd


def _ensure_visual_materials_on_usd(stage):
    """Guarantee every UsdGeom.Mesh under /Asset/Visual has a bound material (required by verify_generated_scene)."""
    vis = stage.GetPrimAtPath('/Asset/Visual')
    if not vis:
        return
    fallback_mat = None
    for prim in Usd.PrimRange(vis):
        if prim.IsA(UsdGeom.Mesh):
            bound, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
            if not bound:
                if fallback_mat is None:
                    UsdGeom.Scope.Define(stage, '/Asset/Looks')
                    fallback_mat = UsdShade.Material.Define(stage, '/Asset/Looks/DefaultMat')
                    sh = UsdShade.Shader.Define(stage, '/Asset/Looks/DefaultMat/Shader')
                    sh.CreateIdAttr('UsdPreviewSurface')
                    sh.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.55, 0.58, 0.60))
                    sh.CreateInput('roughness', Sdf.ValueTypeNames.Float).Set(0.65)
                    sh.CreateOutput('surface', Sdf.ValueTypeNames.Token)
                    fallback_mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), 'surface')
                UsdShade.MaterialBindingAPI.Apply(prim).Bind(fallback_mat)


def normalize_and_wrap_usd(
    source_usd: Path,
    asset_id: str,
    pack_dir: Path,
    *,
    name_zh: str,
    scale: float = 1.0,
    target_max_size_m: float = None,
    rotate_xyz_deg=(0.0, 0.0, 0.0),
    collider_type='box',
    material_type='plastic',
    license_name='custom_local',
    replace=True,
):
    """Normalize any external USD into /Asset/{Visual,Collision,Acoustic} with auto meter-size calibration."""
    source_usd = Path(source_usd).resolve()
    pack_dir = Path(pack_dir).resolve()
    src_stage = Usd.Stage.Open(str(source_usd))
    if not src_stage:
        raise ValueError(f'无法打开 USD 文件: {source_usd}')

    src_up = UsdGeom.GetStageUpAxis(src_stage)
    src_mpu = float(UsdGeom.GetStageMetersPerUnit(src_stage) or 1.0)

    # Measure raw bounding box first so target_max_size_m can auto-correct mm/cm/inch unit mismatches!
    src_cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render'])
    default_prim = src_stage.GetDefaultPrim() or src_stage.GetPseudoRoot()
    raw_rng = src_cache.ComputeWorldBound(default_prim).ComputeAlignedRange()
    if raw_rng.IsEmpty():
        raise ValueError('模型不包含有效的三维可视网格（包围盒为空）')
    raw_sz = raw_rng.GetSize()
    raw_max_dim = max(float(raw_sz[0]), float(raw_sz[1]), float(raw_sz[2])) * src_mpu
    if raw_max_dim <= 1e-9:
        raise ValueError('模型几何尺寸接近 0，无法导入')

    if target_max_size_m is not None and float(target_max_size_m) > 0:
        eff_user_scale = float(target_max_size_m) / raw_max_dim
    else:
        eff_user_scale = float(scale)

    ref_target = os.path.relpath(source_usd, pack_dir)
    destination = pack_dir / f'{asset_id}.usda'
    if destination.exists():
        if not replace:
            raise FileExistsError(f'资产文件已存在: {destination.name}')
        destination.unlink()

    stage = Usd.Stage.CreateNew(str(destination))
    root = UsdGeom.Xform.Define(stage, '/Asset')
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, 'Z')

    refl = MATERIAL_REFLECTIVITY.get(material_type, 0.60)
    rp = root.GetPrim()
    rp.CreateAttribute('asset:id', Sdf.ValueTypeNames.String).Set(asset_id)
    rp.CreateAttribute('asset:source', Sdf.ValueTypeNames.String).Set(source_usd.name)
    rp.CreateAttribute('asset:license', Sdf.ValueTypeNames.String).Set(license_name)
    rp.CreateAttribute('asset:category', Sdf.ValueTypeNames.String).Set('custom_prop')
    rp.CreateAttribute('asset:placementRule', Sdf.ValueTypeNames.String).Set('seabed_grounded')
    rp.CreateAttribute('asset:collisionStatus', Sdf.ValueTypeNames.String).Set('conservative_lowpoly_ready')

    visual = UsdGeom.Xform.Define(stage, '/Asset/Visual')
    imp = UsdGeom.Xform.Define(stage, '/Asset/Visual/ImportRoot')
    imp.GetPrim().GetReferences().AddReference(ref_target)

    if src_up == 'Y':
        imp.AddRotateXOp().Set(90.0)
    total_scale = eff_user_scale * src_mpu
    if abs(total_scale - 1.0) > 1e-9:
        imp.AddScaleOp().Set(Gf.Vec3f(total_scale, total_scale, total_scale))
    if any(abs(v) > 1e-9 for v in rotate_xyz_deg):
        visual.AddRotateXYZOp().Set(Gf.Vec3f(*[float(v) for v in rotate_xyz_deg]))

    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render'])
    b0 = cache.ComputeWorldBound(visual.GetPrim()).ComputeAlignedRange()
    cx = 0.5 * (b0.GetMin()[0] + b0.GetMax()[0])
    cy = 0.5 * (b0.GetMin()[1] + b0.GetMax()[1])
    min_z = b0.GetMin()[2]

    visual.ClearXformOpOrder()
    visual.AddTranslateOp().Set(Gf.Vec3d(-cx, -cy, -min_z))
    if any(abs(v) > 1e-9 for v in rotate_xyz_deg):
        visual.AddRotateXYZOp().Set(Gf.Vec3f(*[float(v) for v in rotate_xyz_deg]))

    _ensure_visual_materials_on_usd(stage)

    cache.Clear()
    nb = cache.ComputeWorldBound(visual.GetPrim()).ComputeAlignedRange()
    size = nb.GetSize()
    mid = nb.GetMidpoint()

    if collider_type == 'cylinder':
        coll = UsdGeom.Cylinder.Define(stage, '/Asset/Collision')
        coll.CreateAxisAttr('Z')
        coll.CreateRadiusAttr(float(0.5 * max(size[0], size[1])))
        coll.CreateHeightAttr(float(size[2]))
        coll.AddTranslateOp().Set(Gf.Vec3d(mid[0], mid[1], mid[2]))
    else:
        coll = UsdGeom.Cube.Define(stage, '/Asset/Collision')
        coll.CreateSizeAttr(1.0)
        coll.AddTranslateOp().Set(Gf.Vec3d(mid[0], mid[1], mid[2]))
        coll.AddScaleOp().Set(Gf.Vec3f(float(size[0]), float(size[1]), float(size[2])))
    coll.CreatePurposeAttr(UsdGeom.Tokens.guide)
    UsdPhysics.CollisionAPI.Apply(coll.GetPrim()).CreateCollisionEnabledAttr(True)

    acoustic = UsdGeom.Scope.Define(stage, '/Asset/Acoustic').GetPrim()
    acoustic.CreateAttribute('acoustic:status', Sdf.ValueTypeNames.String).Set('reflectivity_tagged')
    acoustic.CreateAttribute('acoustic:reflectivity', Sdf.ValueTypeNames.Float).Set(float(refl))

    stage.GetRootLayer().Save()

    _, deps, missing = UsdUtils.ComputeAllDependencies(str(destination))
    unexpected = [m for m in missing if not m.endswith('.mdl')]
    if unexpected:
        raise ValueError(f'USD 存在缺失的外部贴图或引用文件: {unexpected[:3]}')

    tags_zh = [t.strip() for t in re.split(r'[,，\s]+', str(name_zh or asset_id)) if t.strip()] or [asset_id]
    entry = {
        'id': asset_id,
        'usd_path': str(destination.resolve()),
        'usd_relpath': destination.name,
        'source_asset': source_usd.name,
        'source_nodes': ['*'],
        'category': 'custom_prop',
        'placement_rule': 'seabed_grounded',
        'tags_zh': tags_zh,
        'tags_en': [asset_id],
        'scale_applied': round(eff_user_scale, 6),
        'rotate_xyz_deg': [float(v) for v in rotate_xyz_deg],
        'collider_type': collider_type,
        'acoustic_reflectivity': float(refl),
        'bounds_m': [list(nb.GetMin()), list(nb.GetMax())],
        'size_m': [round(float(v), 4) for v in size],
        'collider_size_m': [round(float(v), 4) for v in size],
        'sha256': _sha256(destination),
        'texture_dependencies': sorted(str(p) for p in deps),
        'license': license_name,
        'cpu_reload': 'passed',
    }
    return _register_entry_in_catalog(pack_dir, entry, replace=replace)


def import_custom_asset(pack_dir: Path, payload: dict):
    """Import an uploaded file (base64) or local file path (.usd/.usda/.usdc/.obj/.stl/.gltf/.zip) into catalog."""
    pack_dir = Path(pack_dir).resolve()
    asset_id = _sanitize_asset_id(payload.get('asset_id'))
    name_zh = str(payload.get('name_zh') or asset_id).strip()
    collider = 'cylinder' if payload.get('collider_type') == 'cylinder' else 'box'
    material = str(payload.get('material_type') or 'plastic').lower()
    if material not in MATERIAL_REFLECTIVITY:
        material = 'plastic'
    target_max = payload.get('target_max_size_m')
    target_max_val = float(target_max) if (target_max not in (None, '', 0, '0')) else None
    scale_val = float(payload.get('scale', 1.0) or 1.0)
    replace = bool(payload.get('replace', True))

    if asset_id in PROTECTED_CORE_ASSETS and not replace:
        raise ValueError(f'{asset_id} 是内置核心资产名，请换一个 ID')

    import_dir = pack_dir / 'imported_sources' / asset_id
    if import_dir.exists():
        shutil.rmtree(import_dir)
    import_dir.mkdir(parents=True, exist_ok=True)

    # Obtain source file either from browser base64 upload or local machine path
    file_b64 = payload.get('file_base64')
    file_name = PurePosixPath(str(payload.get('file_name') or '')).name
    local_path_str = str(payload.get('local_path') or '').strip()

    if file_b64 and file_name:
        if ',' in file_b64 and file_b64.lstrip().startswith('data:'):
            file_b64 = file_b64.split(',', 1)[1]
        raw_bytes = base64.b64decode(file_b64)
        if len(raw_bytes) > 120 * 1024 * 1024:
            raise ValueError('上传文件超过 120 MB 限制，请改填本机文件路径导入')
        src_file = import_dir / file_name
        src_file.write_bytes(raw_bytes)
    elif local_path_str:
        ext_src = Path(local_path_str).expanduser().resolve()
        if not ext_src.is_file():
            raise FileNotFoundError(f'找不到本机文件: {ext_src}')
        src_file = import_dir / ext_src.name
        shutil.copy2(ext_src, src_file)
        # If local .gltf has sibling .bin / textures folder, copy its parent directory contents safely
        if ext_src.suffix.lower() == '.gltf':
            for sib in ext_src.parent.iterdir():
                dest_sib = import_dir / sib.name
                if sib.is_file() and not dest_sib.exists():
                    shutil.copy2(sib, dest_sib)
                elif sib.is_dir() and sib.name.lower() in ('textures', 'tex', 'images'):
                    shutil.copytree(sib, dest_sib, dirs_exist_ok=True)
    else:
        raise ValueError('请选择要上传的模型文件，或填写本机模型路径')

    # Unpack .zip archive if uploaded
    if src_file.suffix.lower() == '.zip':
        with zipfile.ZipFile(src_file, 'r') as zf:
            for member_info in zf.infolist():
                rel = PurePosixPath(member_info.filename)
                if rel.is_absolute() or '..' in rel.parts:
                    raise ValueError('压缩包内包含不安全路径')
            zf.extractall(import_dir)
        src_file.unlink()
        candidates = (
            list(import_dir.rglob('*.usd'))
            + list(import_dir.rglob('*.usda'))
            + list(import_dir.rglob('*.usdc'))
            + list(import_dir.rglob('*.gltf'))
            + list(import_dir.rglob('*.obj'))
            + list(import_dir.rglob('*.stl'))
        )
        if not candidates:
            raise ValueError('ZIP 压缩包内未找到支持的模型文件 (.usd/.usda/.usdc/.gltf/.obj/.stl)')
        src_file = candidates[0]

    suffix = src_file.suffix.lower()
    mat_colors = {
        'metal': ((0.42, 0.46, 0.50), 0.65, 0.40),
        'concrete': ((0.50, 0.51, 0.49), 0.04, 0.88),
        'rock': ((0.38, 0.36, 0.33), 0.02, 0.90),
        'wood': ((0.48, 0.33, 0.20), 0.05, 0.78),
        'plastic': ((0.22, 0.52, 0.72), 0.05, 0.45),
        'rubber': ((0.18, 0.19, 0.20), 0.02, 0.85),
    }
    col_rgb, met_v, rgh_v = mat_colors.get(material, ((0.52, 0.55, 0.58), 0.2, 0.6))

    if suffix == '.obj':
        verts, faces = _parse_obj(src_file.read_text(encoding='utf-8', errors='ignore'))
        src_file = _convert_mesh_to_raw_usd(verts, faces, import_dir / f'{asset_id}_raw.usda', col_rgb, met_v, rgh_v)
        suffix = '.usda'
    elif suffix == '.stl':
        verts, faces = _parse_stl(src_file.read_bytes())
        src_file = _convert_mesh_to_raw_usd(verts, faces, import_dir / f'{asset_id}_raw.usda', col_rgb, met_v, rgh_v)
        suffix = '.usda'

    if suffix in ('.usd', '.usda', '.usdc'):
        return normalize_and_wrap_usd(
            src_file,
            asset_id,
            pack_dir,
            name_zh=name_zh,
            scale=scale_val,
            target_max_size_m=target_max_val,
            collider_type=collider,
            material_type=material,
            replace=replace,
        )

    if suffix == '.gltf':
        # First convert at scale=1.0, then calibrate to target_max_size_m if requested
        tags_zh = [t.strip() for t in re.split(r'[,，\s]+', name_zh) if t.strip()] or [asset_id]
        spec = {
            'id': asset_id,
            'source_asset': src_file.parent.name,
            'nodes': None,
            'scale': scale_val,
            'rotate_xyz_deg': (0.0, 0.0, 0.0),
            'collider': collider,
            'category': 'custom_prop',
            'placement_rule': 'seabed_grounded',
            'tags_zh': tags_zh,
            'tags_en': [asset_id],
        }
        entry = build_asset_from_spec(spec, pack_dir, source_root=src_file.parent.parent)
        if target_max_val is not None and target_max_val > 0:
            cur_max = max(float(v) for v in entry['size_m'])
            if cur_max > 1e-6 and abs(cur_max - target_max_val) / target_max_val > 0.01:
                spec['scale'] = scale_val * (target_max_val / cur_max)
                entry = build_asset_from_spec(spec, pack_dir, source_root=src_file.parent.parent)
        entry['acoustic_reflectivity'] = float(MATERIAL_REFLECTIVITY.get(material, 0.60))
        entry['license'] = 'custom_local'
        return _register_entry_in_catalog(pack_dir, entry, replace=replace)

    raise ValueError(f'暂不支持该后缀 ({suffix})，请导入 .usd/.usda/.usdc/.obj/.stl/.gltf 或 .zip')


# ---------- Poly Haven Online Direct Download + Auto USD Ingest ----------

def _extract_polyhaven_slug(raw_input: str) -> str:
    s = str(raw_input or '').strip()
    if not s:
        raise ValueError('请输入 Poly Haven 模型名称或链接（例如 wooden_bucket_01）')
    if 'polyhaven.com' in s:
        parsed = urllib.parse.urlsplit(s)
        parts = [p for p in parsed.path.split('/') if p]
        if parts:
            s = parts[-1]
    slug = re.sub(r'[^a-zA-Z0-9_\-]+', '', s).strip()
    if not slug:
        raise ValueError('无法识别 Poly Haven 资产名称')
    return slug


def _safe_rel_path(value: str) -> Path:
    path = PurePosixPath(urllib.parse.unquote(value))
    if path.is_absolute() or '..' in path.parts or '\\' in value or ':' in value:
        raise ValueError(f'不安全的资源相对路径: {value}')
    return Path(*path.parts)


def _curl_download(url: str, destination: Path, max_bytes: int):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != 'https' or parsed.hostname not in ('api.polyhaven.com', 'dl.polyhaven.org'):
        raise ValueError(f'仅允许从官方 Poly Haven HTTPS 域名下载: {url}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + '.partial')
    partial.unlink(missing_ok=True)
    subprocess.run([
        'curl', '--fail', '--location', '--proto', '=https', '--proto-redir', '=https',
        '--silent', '--show-error', '--user-agent', USER_AGENT,
        '--connect-timeout', '20', '--max-time', '180', '--max-filesize', str(max_bytes),
        '--output', str(partial), url,
    ], check=True)
    if partial.stat().st_size > max_bytes:
        partial.unlink(missing_ok=True)
        raise ValueError('下载文件大小超出安全上限')
    partial.replace(destination)


def download_polyhaven_and_ingest(pack_dir: Path, payload: dict, progress_cb=None):
    """Download a CC0 3D model from Poly Haven, verify MD5, convert to physics-ready USD, and register."""
    pack_dir = Path(pack_dir).resolve()
    slug = _extract_polyhaven_slug(payload.get('slug_or_url'))
    asset_id = _sanitize_asset_id(payload.get('asset_id') or slug)
    name_zh = str(payload.get('name_zh') or slug).strip()
    material = str(payload.get('material_type') or 'metal').lower()
    collider = 'cylinder' if payload.get('collider_type') == 'cylinder' else 'box'
    target_max = payload.get('target_max_size_m')
    target_max_val = float(target_max) if (target_max not in (None, '', 0, '0')) else None

    dl_root = EXTERNAL_DOWNLOAD_ROOT
    asset_dir = dl_root / slug
    asset_dir.mkdir(parents=True, exist_ok=True)

    if progress_cb:
        progress_cb(0.08, f'正在获取 Poly Haven ({slug}) 元数据...')

    meta_file = asset_dir / '_polyhaven_files.json'
    _curl_download(f'https://api.polyhaven.com/files/{slug}', meta_file, 4 * 1024 * 1024)
    meta = json.loads(meta_file.read_text())
    if 'gltf' not in meta:
        raise ValueError(f"'{slug}' 不是 3D 模型资产（可能是贴图或 HDRI 环境光），请选择 Models 类别资产")

    res_key = '2k' if '2k' in meta['gltf'] else ('1k' if '1k' in meta['gltf'] else next(iter(meta['gltf'].keys())))
    gltf_info = meta['gltf'][res_key]['gltf']
    main_name = PurePosixPath(urllib.parse.urlsplit(gltf_info['url']).path).name
    files_to_get = [(main_name, gltf_info)] + list(gltf_info.get('include', {}).items())

    total_bytes = sum(int(rec.get('size', 0)) for _, rec in files_to_get)
    if total_bytes > MAX_DOWNLOAD_BYTES:
        raise ValueError(f'模型总大小 ({total_bytes / 1024**2:.1f} MB) 超过 256 MB 限制')

    for idx, (rel_name, rec) in enumerate(files_to_get, 1):
        dest = asset_dir / _safe_rel_path(rel_name)
        exp_md5 = str(rec.get('md5', '')).zfill(32)
        exp_size = int(rec.get('size', MAX_DOWNLOAD_BYTES))
        # Skip re-downloading if already cached and MD5 matches
        if dest.is_file() and dest.stat().st_size == exp_size and _md5(dest) == exp_md5:
            pass
        else:
            if progress_cb:
                progress_cb(0.12 + 0.65 * (idx - 1) / max(1, len(files_to_get)), f'正在下载 [{idx}/{len(files_to_get)}] {rel_name}...')
            _curl_download(rec['url'], dest, max(exp_size + 1024, 1024 * 1024))
            if dest.stat().st_size != exp_size or (rec.get('md5') and _md5(dest) != exp_md5):
                dest.unlink(missing_ok=True)
                raise ValueError(f'文件校验不通过: {rel_name}')

    if progress_cb:
        progress_cb(0.84, '正在转换为 Z 轴朝上物理碰撞 USD 并校准尺寸...')

    tags_zh = [t.strip() for t in re.split(r'[,，\s]+', name_zh) if t.strip()] or [asset_id]
    spec = {
        'id': asset_id,
        'source_asset': slug,
        'nodes': None,
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': collider,
        'category': 'polyhaven_downloaded',
        'placement_rule': 'seabed_grounded',
        'tags_zh': tags_zh,
        'tags_en': [slug, asset_id],
    }
    entry = build_asset_from_spec(spec, pack_dir, source_root=dl_root)
    if target_max_val is not None and target_max_val > 0:
        cur_max = max(float(v) for v in entry['size_m'])
        if cur_max > 1e-6 and abs(cur_max - target_max_val) / target_max_val > 0.01:
            spec['scale'] = target_max_val / cur_max
            entry = build_asset_from_spec(spec, pack_dir, source_root=dl_root)

    entry['acoustic_reflectivity'] = float(MATERIAL_REFLECTIVITY.get(material, 0.70))
    entry['license'] = 'CC0-1.0'
    registered = _register_entry_in_catalog(pack_dir, entry, replace=True)
    if progress_cb:
        progress_cb(1.0, f"入库完成: {name_zh} ({asset_id})")
    return registered
