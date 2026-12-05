"""Seven-layer standard underwater USD scene integrating Poly Haven CC0 assets and sand seabed."""

import hashlib
import json
import os
from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, UsdUtils


VERSION = 'standard-scene-polyhaven-0.3.0'
LAYERS = ('base', 'seabed', 'structures', 'targets', 'sensors', 'ground_truth')
ROBOT = '/World/ROV/Model'
MOUNT = ROBOT + '/base_link/SensorMount'
START = (-4.0, 0.0, 1.5)
TARGET = (2.0, -0.8, 0.0)
SEABED_SIZE = (14.0, 12.0, 0.2)
SEABED_UV_TILE = (7.0, 6.0)

ROOT = Path(__file__).resolve().parents[2]
AUTHORED_ASSET_ROOT = ROOT / 'assets/library-v1'
BEAM_ASSET = AUTHORED_ASSET_ROOT / 'beam_braced.usda'

# Placements: prim_path -> (catalog_asset_id, (x, y, z), yaw_deg)
POLYHAVEN_STRUCTURE_PLACEMENTS = {
    '/World/Structures/RockOutcrop': ('rock_outcrop_coastal', (-3.2, 3.6, 0.0), 10.0),
    '/World/Structures/Pipeline/Seg1': ('pipe_straight_long', (0.8, 1.2, 0.0), 0.0),
    '/World/Structures/Pipeline/Seg2': ('pipe_straight_short', (2.3, 1.2, 0.0), 0.0),
    '/World/Structures/Pipeline/Elbow': ('pipe_elbow', (-0.6, 1.2, 0.0), 0.0),
    '/World/Structures/Pipeline/Valve': ('pipe_valve', (3.1, 1.2, 0.0), 0.0),
    '/World/Structures/Barrel01': ('wooden_barrel_intact', (-3.4, -2.6, 0.0), 25.0),
    '/World/Structures/Barrel02': ('wooden_barrel_weathered', (-1.8, -3.4, 0.0), -40.0),
    '/World/Structures/WoodenCrate': ('wooden_crate', (1.2, -3.4, 0.0), 12.0),
    '/World/Structures/PlasticCrate': ('plastic_crate', (3.0, -2.6, 0.0), -18.0),
    '/World/Structures/Lifebuoy': ('lifebuoy', (-0.2, -1.8, 0.0), 30.0),
    '/World/Structures/TreasureChest': ('treasure_chest', (4.4, 3.2, 0.0), -35.0),
    '/World/Structures/OceanBuoy': ('ocean_buoy', (5.2, -3.6, 0.0), 0.0),
}

# Preserve the 1.8 m clear portal frame from local authored library-v1
PORTAL_PLACEMENTS = {
    '/World/Structures/Frame/Left': ((3.5, -0.2, 1.0), (0.2, 0.2, 2.0), 0.0),
    '/World/Structures/Frame/Right': ((5.5, -0.2, 1.0), (0.2, 0.2, 2.0), 0.0),
    '/World/Structures/Frame/Top': ((4.5, -0.2, 2.1), (0.2, 0.2, 2.2), 90.0),
}

TARGET_ASSET_ID = 'bleach_bottle'


def fingerprint(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def new_layer(path):
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    UsdGeom.SetStageUpAxis(stage, 'Z')
    stage.SetDefaultPrim(UsdGeom.Xform.Define(stage, '/World').GetPrim())
    stage.GetRootLayer().customLayerData = {'scene_version': VERSION, 'production': False}
    return stage


def _add_textured_seabed(stage, sand_material_usd, scene_dir):
    width, depth, thickness = SEABED_SIZE
    hx, hy = 0.5 * width, 0.5 * depth

    # Reference the reusable Poly Haven coast_sand_03 PBR material using a relative path
    mat_scope = UsdGeom.Scope.Define(stage, '/World/Seabed/Looks')
    mat_ref = UsdShade.Material.Define(stage, '/World/Seabed/Looks/CoastSand03')
    rel_mat = os.path.relpath(Path(sand_material_usd).resolve(), Path(scene_dir).resolve())
    mat_ref.GetPrim().GetReferences().AddReference(rel_mat)

    # Visual seabed mesh at Z=0 with tiled UVs
    mesh = UsdGeom.Mesh.Define(stage, '/World/Seabed/SurfaceVisual')
    points = [
        Gf.Vec3f(-hx, -hy, 0.0),
        Gf.Vec3f(hx, -hy, 0.0),
        Gf.Vec3f(hx, hy, 0.0),
        Gf.Vec3f(-hx, hy, 0.0),
    ]
    mesh.CreatePointsAttr(points)
    mesh.CreateFaceVertexCountsAttr([3, 3])
    mesh.CreateFaceVertexIndicesAttr([0, 1, 2, 0, 2, 3])
    mesh.CreateNormalsAttr([Gf.Vec3f(0, 0, 1)] * 4)
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    mesh.CreateSubdivisionSchemeAttr('none')
    mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(points))
    u_tile, v_tile = SEABED_UV_TILE
    UsdGeom.PrimvarsAPI(mesh).CreatePrimvar(
        'st', Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex
    ).Set([Gf.Vec2f(0, 0), Gf.Vec2f(u_tile, 0), Gf.Vec2f(u_tile, v_tile), Gf.Vec2f(0, v_tile)])
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat_ref)

    # Conservative slab collider flush with Z=0 (Z in [-thickness, 0])
    slab = UsdGeom.Cube.Define(stage, '/World/Seabed/CollisionSlab')
    slab.CreateSizeAttr(1.0)
    slab.AddTranslateOp().Set(Gf.Vec3d(0.0, 0.0, -0.5 * thickness))
    slab.AddScaleOp().Set(Gf.Vec3f(width, depth, thickness))
    slab.CreatePurposeAttr(UsdGeom.Tokens.guide)
    UsdPhysics.CollisionAPI.Apply(slab.GetPrim()).CreateCollisionEnabledAttr(True)


def _reference_catalog_asset(stage, prim_path, usd_path, scene_dir, position, yaw_deg=0.0):
    rel_path = os.path.relpath(Path(usd_path).resolve(), Path(scene_dir).resolve())
    xform = UsdGeom.Xform.Define(stage, prim_path)
    xform.GetPrim().GetReferences().AddReference(rel_path)
    xform.AddTranslateOp().Set(Gf.Vec3d(*position))
    if abs(yaw_deg) > 1e-9:
        xform.AddRotateZOp().Set(float(yaw_deg))
    return xform


def _reference_beam(stage, prim_path, scene_dir, position, scale, rotate_y_deg):
    if not BEAM_ASSET.is_file():
        raise ValueError('Missing beam asset: ' + str(BEAM_ASSET))
    rel_path = os.path.relpath(BEAM_ASSET.resolve(), Path(scene_dir).resolve())
    xform = UsdGeom.Xform.Define(stage, prim_path)
    xform.GetPrim().GetReferences().AddReference(rel_path)
    xform.AddTranslateOp().Set(Gf.Vec3d(*position))
    if abs(rotate_y_deg) > 1e-9:
        xform.AddRotateYOp().Set(float(rotate_y_deg))
    xform.AddScaleOp().Set(Gf.Vec3f(*scale))
    return xform


def build(directory, robot_asset, pack_dir):
    directory = Path(directory)
    robot_asset = Path(robot_asset).resolve()
    pack_dir = Path(pack_dir).resolve()
    catalog = json.loads((pack_dir / 'catalog.json').read_text())
    if catalog.get('status') != 'cpu_pack_verified':
        raise ValueError('Asset pack is not cpu_pack_verified')

    asset_map = {item['id']: Path(item['usd_path']) for item in catalog['assets']}
    sand_mat = Path(catalog['materials'][0]['usd_path'])

    source = Usd.Stage.Open(str(robot_asset))
    if (not source or not source.GetDefaultPrim()
            or UsdGeom.GetStageMetersPerUnit(source) != 1 or UsdGeom.GetStageUpAxis(source) != 'Z'):
        raise ValueError('Requires a locally audited metre/Z-up ROV')
    if not source.GetPrimAtPath(str(source.GetDefaultPrim().GetPath()) + '/base_link'):
        raise ValueError('Requires audited base_link on ROV')

    directory.mkdir(parents=True, exist_ok=False)
    stages = {name: new_layer(directory / (name + '.usda')) for name in LAYERS}

    # 1. base.usda
    base = stages['base']
    UsdGeom.Xform.Define(base, '/World/ROV').AddTranslateOp().Set(Gf.Vec3d(*START))
    model = UsdGeom.Xform.Define(base, ROBOT)
    model.GetPrim().GetReferences().AddReference(str(robot_asset))

    # 2. seabed.usda
    _add_textured_seabed(stages['seabed'], sand_mat, directory)

    # 3. structures.usda
    structures = stages['structures']
    for prim_path, (asset_id, position, yaw_deg) in POLYHAVEN_STRUCTURE_PLACEMENTS.items():
        if asset_id not in asset_map:
            raise ValueError('Missing catalog asset: ' + asset_id)
        _reference_catalog_asset(structures, prim_path, asset_map[asset_id], directory, position, yaw_deg)
    for prim_path, (position, scale, rot_y) in PORTAL_PLACEMENTS.items():
        _reference_beam(structures, prim_path, directory, position, scale, rot_y)

    # 4. targets.usda
    targets = stages['targets']
    target_xform = _reference_catalog_asset(
        targets, '/World/Targets/Target001', asset_map[TARGET_ASSET_ID], directory, TARGET, 0.0
    )
    target_prim = target_xform.GetPrim()
    target_prim.CreateAttribute('scene:split', Sdf.ValueTypeNames.String).Set('development_polyhaven_cc0_not_V6')
    target_prim.CreateAttribute('scene:targetAssetId', Sdf.ValueTypeNames.String).Set(TARGET_ASSET_ID)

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
        prim.CreateAttribute('interface:mountCalibration', Sdf.ValueTypeNames.String).Set('synthetic_fixture_only')

    # 6. ground_truth.usda
    truth = stages['ground_truth']
    for name, position, destination in (
        ('ROVInitial', START, '/World/ROV'),
        ('TargetInitial', TARGET, '/World/Targets/Target001'),
    ):
        prim = UsdGeom.Xform.Define(truth, '/World/GroundTruth/' + name)
        prim.AddTranslateOp().Set(Gf.Vec3d(*position))
        prim.GetPrim().CreateRelationship('truth:subject').SetTargets([destination])
        prim.GetPrim().CreateAttribute('truth:orientationWXYZ', Sdf.ValueTypeNames.Double4).Set(Gf.Vec4d(1, 0, 0, 0))
        prim.GetPrim().CreateAttribute('truth:timeSeconds', Sdf.ValueTypeNames.Double).Set(0)

    for stage in stages.values():
        stage.GetRootLayer().Save()

    # 7. scene_standard.usda
    root = new_layer(directory / 'scene_standard.usda')
    root.GetRootLayer().subLayerPaths = [name + '.usda' for name in reversed(LAYERS)]
    root.GetRootLayer().Save()
    return directory / 'scene_standard.usda'


def _boxes_overlap_xy(range_a, range_b, tol=1e-4):
    return (
        range_a.GetMin()[0] < range_b.GetMax()[0] - tol
        and range_a.GetMax()[0] > range_b.GetMin()[0] + tol
        and range_a.GetMin()[1] < range_b.GetMax()[1] - tol
        and range_a.GetMax()[1] > range_b.GetMin()[1] + tol
    )


def check(scene_path):
    scene_path = Path(scene_path)
    stage = Usd.Stage.Open(str(scene_path))
    if not stage:
        raise ValueError('Cannot open scene: ' + str(scene_path))
    expected_layers = [name + '.usda' for name in reversed(LAYERS)]
    if list(stage.GetRootLayer().subLayerPaths) != expected_layers:
        raise ValueError('Unexpected layer composition order')
    if any(not (scene_path.parent / name).is_file() for name in expected_layers):
        raise ValueError('Missing sublayer file')
    if UsdGeom.GetStageMetersPerUnit(stage) != 1 or UsdGeom.GetStageUpAxis(stage) != 'Z':
        raise ValueError('Invalid stage units or upAxis')

    for prim in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()):
        if prim.GetPrimIndex().localErrors:
            raise ValueError('Composition error: ' + str(prim.GetPath()))

    # Strictly require zero unresolved dependencies on our scene layers (seabed, structures, targets).
    # BlueROVHeavy (in base.usda) references Omniverse runtime-provided OmniPBR.mdl, which is not
    # resolvable in standalone CPU pxr and is recorded transparently as a known runtime gap.
    all_dependencies = set()
    for layer_name in ('seabed.usda', 'structures.usda', 'targets.usda'):
        _, deps, miss = UsdUtils.ComputeAllDependencies(str(scene_path.parent / layer_name))
        if miss:
            raise ValueError(f'Unresolved dependencies in {layer_name}: {miss}')
        all_dependencies.update(str(p) for p in deps)
    _, root_deps, root_missing = UsdUtils.ComputeAllDependencies(str(scene_path))
    all_dependencies.update(str(p) for p in root_deps)
    known_runtime_mdl = sorted(set(m for m in root_missing if m == 'OmniPBR.mdl'))
    unexpected_missing = [m for m in root_missing if m != 'OmniPBR.mdl']
    if unexpected_missing:
        raise ValueError('Unresolved scene dependencies: ' + str(unexpected_missing))

    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render', 'proxy', 'guide'], False, True)

    # Check seabed visual material & collider
    seabed_vis = stage.GetPrimAtPath('/World/Seabed/SurfaceVisual')
    if not seabed_vis or not UsdShade.MaterialBindingAPI(seabed_vis).ComputeBoundMaterial()[0]:
        raise ValueError('Seabed visual missing or unbound material')
    seabed_coll = stage.GetPrimAtPath('/World/Seabed/CollisionSlab')
    if not seabed_coll or not seabed_coll.HasAPI(UsdPhysics.CollisionAPI) or not UsdPhysics.CollisionAPI(seabed_coll).GetCollisionEnabledAttr().Get():
        raise ValueError('Seabed collider missing or disabled')

    # Check all Poly Haven placed structures + target
    all_polyhaven = dict(POLYHAVEN_STRUCTURE_PLACEMENTS)
    all_polyhaven['/World/Targets/Target001'] = (TARGET_ASSET_ID, TARGET, 0.0)
    asset_checks = {}
    collider_ranges = {}

    for prim_path, (expected_id, _, _) in all_polyhaven.items():
        prim = stage.GetPrimAtPath(prim_path)
        if not prim or prim.GetAttribute('asset:id').Get() != expected_id:
            raise ValueError('Missing or wrong catalog asset at ' + prim_path)
        coll = stage.GetPrimAtPath(prim_path + '/Collision')
        if not coll or not coll.HasAPI(UsdPhysics.CollisionAPI) or not UsdPhysics.CollisionAPI(coll).GetCollisionEnabledAttr().Get():
            raise ValueError('Missing or disabled collider: ' + prim_path + '/Collision')
        vis = stage.GetPrimAtPath(prim_path + '/Visual')
        if not vis:
            raise ValueError('Missing visual prim: ' + prim_path + '/Visual')
        meshes = [p for p in Usd.PrimRange(vis) if p.IsA(UsdGeom.Mesh)]
        if not meshes or any(not UsdShade.MaterialBindingAPI(m).ComputeBoundMaterial()[0] for m in meshes):
            raise ValueError('Missing mesh or material binding under ' + prim_path + '/Visual')

        c_bounds = cache.ComputeWorldBound(coll).ComputeAlignedRange()
        v_bounds = cache.ComputeWorldBound(vis).ComputeAlignedRange()
        if v_bounds.IsEmpty() or v_bounds.GetMin()[2] < -1e-3:
            raise ValueError(f'Asset below seabed at {prim_path}: z_min={v_bounds.GetMin()[2]}')
        for axis in range(3):
            if v_bounds.GetMin()[axis] < c_bounds.GetMin()[axis] - 1e-3 or v_bounds.GetMax()[axis] > c_bounds.GetMax()[axis] + 1e-3:
                raise ValueError(f'Visual outside collider at {prim_path} axis {axis}')

        asset_checks[prim_path] = {
            'asset_id': expected_id,
            'visual_size_m': list(v_bounds.GetSize()),
            'collider_size_m': list(c_bounds.GetSize()),
            'visual_bottom_m': float(v_bounds.GetMin()[2]),
        }
        collider_ranges[prim_path] = c_bounds

    # Check non-overlap between distinct top-level placed objects (allow pipeline segments to adjoin)
    checked_paths = sorted(collider_ranges)
    for i, path_a in enumerate(checked_paths):
        for path_b in checked_paths[i + 1:]:
            if path_a.startswith('/World/Structures/Pipeline/') and path_b.startswith('/World/Structures/Pipeline/'):
                continue
            if _boxes_overlap_xy(collider_ranges[path_a], collider_ranges[path_b], tol=1e-2):
                raise ValueError(f'Overlapping colliders: {path_a} and {path_b}')

    # Check portal frame opening
    frame = stage.GetPrimAtPath('/World/Structures/Frame')
    if frame.HasAPI(UsdPhysics.CollisionAPI):
        raise ValueError('Frame parent must not have solid collider')
    left = cache.ComputeWorldBound(stage.GetPrimAtPath('/World/Structures/Frame/Left/Collision')).ComputeAlignedRange()
    right = cache.ComputeWorldBound(stage.GetPrimAtPath('/World/Structures/Frame/Right/Collision')).ComputeAlignedRange()
    raw_opening = float(right.GetMin()[0] - left.GetMax()[0])
    if abs(raw_opening - 1.8) > 1e-4:
        raise ValueError(f'Frame opening mismatch: {raw_opening}')

    # Check ground truth & sensor interfaces
    for name in ('ROVInitial', 'TargetInitial'):
        truth = stage.GetPrimAtPath('/World/GroundTruth/' + name)
        subject = stage.GetPrimAtPath(truth.GetRelationship('truth:subject').GetTargets()[0])
        expected = UsdGeom.Xformable(truth).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        actual = UsdGeom.Xformable(subject).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        if not Gf.IsClose(expected.ExtractTranslation(), actual.ExtractTranslation(), 1e-5):
            raise ValueError('Initial truth mismatch: ' + name)

    for name in ('Camera', 'IMU', 'DVL', 'Acoustic'):
        prim = stage.GetPrimAtPath(MOUNT + '/' + name)
        if not prim or prim.GetAttribute('interface:status').Get() != 'pending_runtime':
            raise ValueError('Missing or falsely accepted sensor interface: ' + name)

    return {
        'version': VERSION,
        'scope': 'Seven-layer CPU standard scene with Poly Haven CC0 assets and sand seabed; not Isaac-rendered',
        'cpu_composition': 'passed',
        'seabed_material_bound': True,
        'polyhaven_asset_count': len(asset_checks),
        'asset_checks': asset_checks,
        'non_overlap_check': 'passed',
        'frame_raw_opening_m': raw_opening,
        'dependency_count': len(all_dependencies),
        'known_runtime_mdl_gaps': known_runtime_mdl,
        'acceptance': {
            name: 'pending'
            for name in ('isaac_load', 'rendered_materials', 'physics', 'sensor_capture', 'acoustics', 'grasp')
        },
    }
