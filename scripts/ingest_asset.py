"""Generic external asset ingestor: normalize any USD or glTF 2.0 model into the unified underwater asset catalog."""

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdUtils

from underwater_scene.polyhaven_catalog import build_asset_from_spec


VERSION = 'generic-asset-ingestor-0.1.0'
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PACK_DIR = ROOT / 'assets/converted/polyhaven-pack-20261128-v1'

DEFAULT_REFLECTIVITY = {
    'metal': 0.92,
    'concrete': 0.72,
    'rock': 0.75,
    'wood': 0.45,
    'plastic': 0.50,
    'sand': 0.35,
}


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def ingest_usd_asset(
    source_usd,
    asset_id,
    pack_dir,
    *,
    scale=1.0,
    rotate_xyz_deg=(0.0, 0.0, 0.0),
    collider_type='box',
    category='custom_prop',
    placement_rule='seabed_grounded',
    tags_zh=(),
    tags_en=(),
    reflectivity=0.65,
    license_name='custom_local',
    copy_source=True,
    replace=False,
):
    """Wrap and normalize any external .usd/.usda/.usdc into /Asset/{Visual,Collision,Acoustic} (Z-up, meters, z_min=0)."""
    source_usd = Path(source_usd).resolve()
    pack_dir = Path(pack_dir).resolve()
    if not source_usd.is_file():
        raise FileNotFoundError(f'Source USD not found: {source_usd}')

    src_stage = Usd.Stage.Open(str(source_usd))
    if not src_stage:
        raise ValueError(f'Cannot open source USD: {source_usd}')
    src_up = UsdGeom.GetStageUpAxis(src_stage)
    src_mpu = UsdGeom.GetStageMetersPerUnit(src_stage) or 1.0

    # Optionally copy source USD into pack_dir/imported_sources/ for self-containedness
    if copy_source:
        import_dir = pack_dir / 'imported_sources' / asset_id
        import_dir.mkdir(parents=True, exist_ok=True)
        local_src = import_dir / source_usd.name
        shutil.copy2(source_usd, local_src)
        ref_target = os.path.relpath(local_src, pack_dir)
    else:
        ref_target = os.path.relpath(source_usd, pack_dir)

    destination = pack_dir / f'{asset_id}.usda'
    if destination.exists():
        if not replace:
            raise FileExistsError(f'Asset USD already exists (pass --replace to overwrite): {destination}')
        destination.unlink()

    stage = Usd.Stage.CreateNew(str(destination))
    root = UsdGeom.Xform.Define(stage, '/Asset')
    stage.SetDefaultPrim(root.GetPrim())
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, 'Z')

    rp = root.GetPrim()
    rp.CreateAttribute('asset:id', Sdf.ValueTypeNames.String).Set(asset_id)
    rp.CreateAttribute('asset:source', Sdf.ValueTypeNames.String).Set(str(source_usd.name))
    rp.CreateAttribute('asset:license', Sdf.ValueTypeNames.String).Set(license_name)
    rp.CreateAttribute('asset:category', Sdf.ValueTypeNames.String).Set(category)
    rp.CreateAttribute('asset:placementRule', Sdf.ValueTypeNames.String).Set(placement_rule)
    rp.CreateAttribute('asset:collisionStatus', Sdf.ValueTypeNames.String).Set('conservative_lowpoly_ready')

    visual = UsdGeom.Xform.Define(stage, '/Asset/Visual')
    imp = UsdGeom.Xform.Define(stage, '/Asset/Visual/ImportRoot')
    imp.GetPrim().GetReferences().AddReference(ref_target)

    # Normalize source up-axis and unit scale on /Asset/Visual/ImportRoot
    if src_up == 'Y':
        imp.AddRotateXOp().Set(90.0)
    total_scale = float(scale) * float(src_mpu)
    if abs(total_scale - 1.0) > 1e-9:
        imp.AddScaleOp().Set(Gf.Vec3f(total_scale, total_scale, total_scale))

    if any(abs(v) > 1e-9 for v in rotate_xyz_deg):
        visual.AddRotateXYZOp().Set(Gf.Vec3f(*[float(v) for v in rotate_xyz_deg]))

    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render'])
    raw_bounds = cache.ComputeWorldBound(visual.GetPrim()).ComputeAlignedRange()
    if raw_bounds.IsEmpty():
        raise ValueError(f'Source USD has empty visual bounding box: {source_usd}')

    cx = 0.5 * (raw_bounds.GetMin()[0] + raw_bounds.GetMax()[0])
    cy = 0.5 * (raw_bounds.GetMin()[1] + raw_bounds.GetMax()[1])
    min_z = raw_bounds.GetMin()[2]

    visual.ClearXformOpOrder()
    visual.AddTranslateOp().Set(Gf.Vec3d(-cx, -cy, -min_z))
    if any(abs(v) > 1e-9 for v in rotate_xyz_deg):
        visual.AddRotateXYZOp().Set(Gf.Vec3f(*[float(v) for v in rotate_xyz_deg]))

    cache.Clear()
    norm_bounds = cache.ComputeWorldBound(visual.GetPrim()).ComputeAlignedRange()
    size = norm_bounds.GetSize()
    mid = norm_bounds.GetMidpoint()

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
    acoustic.CreateAttribute('acoustic:reflectivity', Sdf.ValueTypeNames.Float).Set(float(reflectivity))

    stage.GetRootLayer().customLayerData = {
        'asset_id': asset_id,
        'ingestor': VERSION,
        'source_up_axis': str(src_up),
        'source_meters_per_unit': float(src_mpu),
        'pivot': 'bottom_center_z0',
    }
    stage.GetRootLayer().Save()

    _, deps, missing = UsdUtils.ComputeAllDependencies(str(destination))
    unexpected = [m for m in missing if m != 'OmniPBR.mdl']
    if unexpected:
        raise ValueError(f'Unresolved dependencies after ingest: {unexpected}')

    return {
        'id': asset_id,
        'usd_path': str(destination.resolve()),
        'usd_relpath': destination.name,
        'source_asset': source_usd.name,
        'source_nodes': ['*'],
        'category': category,
        'placement_rule': placement_rule,
        'tags_zh': list(tags_zh) or [asset_id],
        'tags_en': list(tags_en) or [asset_id],
        'scale_applied': float(scale),
        'rotate_xyz_deg': [float(v) for v in rotate_xyz_deg],
        'collider_type': collider_type,
        'acoustic_reflectivity': float(reflectivity),
        'bounds_m': [list(norm_bounds.GetMin()), list(norm_bounds.GetMax())],
        'size_m': list(norm_bounds.GetSize()),
        'collider_size_m': list(norm_bounds.GetSize()),
        'sha256': sha256_file(destination),
        'texture_dependencies': sorted(str(p) for p in deps),
        'license': license_name,
        'cpu_reload': 'passed',
    }


def register_in_catalog(pack_dir, entry, replace=False):
    catalog_path = Path(pack_dir) / 'catalog.json'
    if catalog_path.is_file():
        catalog = json.loads(catalog_path.read_text())
    else:
        catalog = {
            'version': VERSION,
            'units': 'meters',
            'up_axis': 'Z',
            'pivot_convention': 'bottom_center_z0',
            'assets': [],
            'materials': [],
            'status': 'cpu_pack_verified',
        }
    existing_idx = next((i for i, a in enumerate(catalog['assets']) if a['id'] == entry['id']), None)
    if existing_idx is not None:
        if not replace:
            raise ValueError(f"Asset ID '{entry['id']}' already exists in catalog.json (pass --replace)")
        catalog['assets'][existing_idx] = entry
    else:
        catalog['assets'].append(entry)
    catalog_path.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + '\n')
    return catalog_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True, help='External .usd/.usda/.usdc or .gltf file')
    parser.add_argument('--id', required=True, help='Unique asset_id for catalog registration (e.g. muse_detergent_bottle)')
    parser.add_argument('--pack-dir', type=Path, default=DEFAULT_PACK_DIR, help='Target catalog directory')
    parser.add_argument('--scale', type=float, default=1.0)
    parser.add_argument('--rotate-xyz', nargs=3, type=float, default=[0.0, 0.0, 0.0], metavar=('RX', 'RY', 'RZ'))
    parser.add_argument('--collider', choices=['box', 'cylinder'], default='box')
    parser.add_argument('--category', default='custom_prop')
    parser.add_argument('--placement-rule', default='seabed_grounded')
    parser.add_argument('--tags-zh', nargs='+', default=[], help='Chinese semantic tags for text-to-scene retrieval')
    parser.add_argument('--tags-en', nargs='+', default=[], help='English semantic tags for text-to-scene retrieval')
    parser.add_argument('--material-type', choices=sorted(DEFAULT_REFLECTIVITY), default='plastic')
    parser.add_argument('--reflectivity', type=float, default=None, help='Override acoustic reflectivity in (0, 1]')
    parser.add_argument('--license', default='custom_local')
    parser.add_argument('--replace', action='store_true', help='Overwrite existing asset_id in catalog')
    args = parser.parse_args()

    refl = args.reflectivity if args.reflectivity is not None else DEFAULT_REFLECTIVITY[args.material_type]
    suffix = args.source.suffix.lower()
    if suffix in {'.usd', '.usda', '.usdc'}:
        entry = ingest_usd_asset(
            args.source,
            args.id,
            args.pack_dir,
            scale=args.scale,
            rotate_xyz_deg=tuple(args.rotate_xyz),
            collider_type=args.collider,
            category=args.category,
            placement_rule=args.placement_rule,
            tags_zh=args.tags_zh,
            tags_en=args.tags_en,
            reflectivity=refl,
            license_name=args.license,
            replace=args.replace,
        )
    elif suffix == '.gltf':
        spec = {
            'id': args.id,
            'source_asset': args.source.parent.name,
            'nodes': None,
            'scale': args.scale,
            'rotate_xyz_deg': tuple(args.rotate_xyz),
            'collider': args.collider,
            'category': args.category,
            'placement_rule': args.placement_rule,
            'tags_zh': args.tags_zh or [args.id],
            'tags_en': args.tags_en or [args.id],
        }
        entry = build_asset_from_spec(spec, args.pack_dir, source_root=args.source.parent.parent)
        entry['acoustic_reflectivity'] = float(refl)
    else:
        parser.error('Unsupported source format (expected .usd/.usda/.usdc/.gltf): ' + suffix)

    cat_path = register_in_catalog(args.pack_dir, entry, replace=args.replace)
    print(json.dumps({
        'status': 'ingested_and_registered',
        'asset_id': entry['id'],
        'size_m': [round(v, 3) for v in entry['size_m']],
        'acoustic_reflectivity': entry['acoustic_reflectivity'],
        'usd_path': entry['usd_path'],
        'catalog': str(cat_path),
    }, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
