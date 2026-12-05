"""CPU development composition fixture using local authored USD assets."""

import hashlib
from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, UsdUtils


VERSION = 'standard-scene-fixture-0.2.0'
LAYERS = ('base', 'seabed', 'structures', 'targets', 'sensors', 'ground_truth')
ROBOT = '/World/ROV/Model'
MOUNT = ROBOT + '/base_link/SensorMount'
START = (-3.0, 0.0, 1.5)
TARGET = (2.0, -1.0, 0.15)
BOXES = {
    '/World/Seabed/Flat': ((0, 0, -.1), (12, 10, .2)),
    '/World/Seabed/Debris': ((-1, -2, .1), (.4, .3, .2)),
    '/World/Targets/Target001': (TARGET, (.3, .3, .3)),
}
ASSET_ROOT = Path(__file__).resolve().parents[2] / 'assets/library-v1'
AUTHORED_ASSETS = {
    'rock_irregular': ASSET_ROOT / 'rock_irregular.usda',
    'pipe_flanged': ASSET_ROOT / 'pipe_flanged.usda',
    'beam_braced': ASSET_ROOT / 'beam_braced.usda',
}
PLACEMENTS = {
    '/World/Structures/Rock': ('rock_irregular', (-1, 2, .4), (1.2, 1.2, 1), 0, (1.2, 1.08, .8)),
    '/World/Structures/Pipeline': ('pipe_flanged', (1.2, 2, .8), (1.6, 1.6, 1.6), 90, (1.6, 1.6, 1.6)),
    '/World/Structures/Frame/Left': ('beam_braced', (3, 2, 1), (.2, .2, 2), 0, (.2, .2, 2)),
    '/World/Structures/Frame/Right': ('beam_braced', (5, 2, 1), (.2, .2, 2), 0, (.2, .2, 2)),
    '/World/Structures/Frame/Top': ('beam_braced', (4, 2, 2.1), (.2, .2, 2.2), 90, (2.2, .2, .2)),
}


def fingerprint(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def authored_source_hashes():
    paths = {ASSET_ROOT / 'library-v1.2.json'}
    for asset in AUTHORED_ASSETS.values():
        layers, dependencies, missing = UsdUtils.ComputeAllDependencies(str(asset))
        if missing:
            raise ValueError('Unresolved authored asset dependencies: ' + str(missing))
        paths.update(Path(layer.realPath) for layer in layers)
        paths.update(Path(path) for path in dependencies)
    return {str(path): fingerprint(path) for path in sorted(paths)}


def new_layer(path):
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    UsdGeom.SetStageUpAxis(stage, 'Z')
    stage.SetDefaultPrim(UsdGeom.Xform.Define(stage, '/World').GetPrim())
    stage.GetRootLayer().customLayerData = {'fixture_version': VERSION, 'production': False}
    return stage


def place(shape, position):
    shape.AddTranslateOp().Set(Gf.Vec3d(*position))
    return shape


def collide(shape):
    UsdPhysics.CollisionAPI.Apply(shape.GetPrim()).CreateCollisionEnabledAttr(True)
    shape.CreateDisplayColorAttr([Gf.Vec3f(.4, .45, .5)])


def reference_asset(stage, path, asset_path, position, scale=(1, 1, 1), rotate_y_deg=0):
    if not asset_path.is_file():
        raise ValueError('Missing local authored asset: ' + str(asset_path))
    prim = UsdGeom.Xform.Define(stage, path)
    prim.GetPrim().GetReferences().AddReference(str(asset_path))
    prim.AddTranslateOp().Set(Gf.Vec3d(*position))
    if rotate_y_deg:
        prim.AddRotateYOp().Set(rotate_y_deg)
    prim.AddScaleOp().Set(Gf.Vec3f(*scale))
    return prim


def build(directory, robot_asset):
    directory, robot_asset = Path(directory), Path(robot_asset).resolve()
    source = Usd.Stage.Open(str(robot_asset))
    if (not source or not source.GetDefaultPrim()
            or UsdGeom.GetStageMetersPerUnit(source) != 1 or UsdGeom.GetStageUpAxis(source) != 'Z'):
        raise ValueError('Fixture requires a locally audited metre/Z-up ROV')
    if not source.GetPrimAtPath(str(source.GetDefaultPrim().GetPath()) + '/base_link'):
        raise ValueError('Fixture requires the audited base_link; other ROVs need an adapter')
    directory.mkdir(exist_ok=False)
    stages = {name: new_layer(directory / (name + '.usda')) for name in LAYERS}
    base = stages['base']
    place(UsdGeom.Xform.Define(base, '/World/ROV'), START)
    model = UsdGeom.Xform.Define(base, ROBOT)
    model.GetPrim().GetReferences().AddReference(str(robot_asset))
    for path, (asset, position, scale, rotation, _) in PLACEMENTS.items():
        reference_asset(stages['structures'], path, AUTHORED_ASSETS[asset], position, scale, rotation)
    for path, (position, size) in BOXES.items():
        name = 'seabed' if path.startswith('/World/Seabed/') else 'targets'
        cube = place(UsdGeom.Cube.Define(stages[name], path), position)
        cube.CreateSizeAttr(1)
        cube.AddScaleOp().Set(Gf.Vec3f(*size))
        collide(cube)
    target = stages['targets'].GetPrimAtPath('/World/Targets/Target001')
    target.CreateAttribute('fixture:split', Sdf.ValueTypeNames.String).Set('development_synthetic')
    target.CreateAttribute('fixture:assetIdentity', Sdf.ValueTypeNames.String).Set('cube_proxy_not_V6')
    sensors = stages['sensors']
    place(UsdGeom.Xform.Define(sensors, MOUNT), (.3, 0, 0))
    camera = UsdGeom.Camera.Define(sensors, MOUNT + '/Camera')
    camera.AddOrientOp().Set(Gf.Quatf(.5, .5, -.5, -.5))
    camera.CreateFocalLengthAttr(24)
    camera.CreateHorizontalApertureAttr(20.955)
    camera.CreateVerticalApertureAttr(15.71625)
    camera.CreateClippingRangeAttr(Gf.Vec2f(.05, 30))
    for name in ('Camera', 'IMU', 'DVL', 'Acoustic'):
        prim = sensors.GetPrimAtPath(MOUNT + '/' + name)
        if not prim:
            prim = UsdGeom.Xform.Define(sensors, MOUNT + '/' + name).GetPrim()
        prim.CreateAttribute('interface:status', Sdf.ValueTypeNames.String).Set('pending_runtime')
        prim.CreateAttribute('interface:mountCalibration', Sdf.ValueTypeNames.String).Set('synthetic_fixture_only')
    truth = stages['ground_truth']
    for name, position, destination in (
            ('ROVInitial', START, '/World/ROV'), ('TargetInitial', TARGET, '/World/Targets/Target001')):
        prim = place(UsdGeom.Xform.Define(truth, '/World/GroundTruth/' + name), position).GetPrim()
        prim.CreateRelationship('truth:subject').SetTargets([destination])
        prim.CreateAttribute('truth:orientationWXYZ', Sdf.ValueTypeNames.Double4).Set(Gf.Vec4d(1, 0, 0, 0))
        prim.CreateAttribute('truth:timeSeconds', Sdf.ValueTypeNames.Double).Set(0)
    for stage in stages.values():
        stage.GetRootLayer().Save()
    root = new_layer(directory / 'scene_standard.usda')
    root.GetRootLayer().subLayerPaths = [name + '.usda' for name in reversed(LAYERS)]
    root.GetRootLayer().Save()
    return directory / 'scene_standard.usda'


def check(path):
    path = Path(path)
    stage = Usd.Stage.Open(str(path))
    if not stage:
        raise ValueError('Cannot open fixture')
    expected_layers = [name + '.usda' for name in reversed(LAYERS)]
    if list(stage.GetRootLayer().subLayerPaths) != expected_layers:
        raise ValueError('Unexpected composition order')
    if any(not (path.parent / name).is_file() for name in expected_layers):
        raise ValueError('Missing fixture layer')
    if UsdGeom.GetStageMetersPerUnit(stage) != 1 or UsdGeom.GetStageUpAxis(stage) != 'Z':
        raise ValueError('Invalid units or axis')
    for prim in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()):
        if prim.GetPrimIndex().localErrors:
            raise ValueError('Composition error: ' + str(prim.GetPath()))
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render', 'proxy', 'guide'], False, True)
    sizes = {}
    for prim_path, (position, size) in BOXES.items():
        prim = stage.GetPrimAtPath(prim_path)
        if not prim or not prim.HasAPI(UsdPhysics.CollisionAPI) or not UsdPhysics.CollisionAPI(prim).GetCollisionEnabledAttr().Get():
            raise ValueError('Missing or disabled collider: ' + prim_path)
        bounds = cache.ComputeWorldBound(prim).ComputeAlignedRange()
        if any(abs(actual - expected) > 1e-6 for actual, expected in zip(bounds.GetSize(), size)):
            raise ValueError('Geometry differs from fixture: ' + prim_path)
        if any(abs(actual - expected) > 1e-6 for actual, expected in zip(bounds.GetMidpoint(), position)):
            raise ValueError('Position differs from fixture: ' + prim_path)
        sizes[prim_path] = list(bounds.GetSize())
    asset_checks = {}
    for asset_path, (name, position, _, _, size) in PLACEMENTS.items():
        model = stage.GetPrimAtPath(asset_path)
        if not model or model.GetAttribute('asset:id').Get() != name:
            raise ValueError('Missing or wrong authored asset: ' + asset_path)
        prim_path = asset_path + '/Collision'
        prim = stage.GetPrimAtPath(prim_path)
        if not prim or not prim.HasAPI(UsdPhysics.CollisionAPI) or not UsdPhysics.CollisionAPI(prim).GetCollisionEnabledAttr().Get():
            raise ValueError('Missing or disabled collider: ' + prim_path)
        bounds = cache.ComputeWorldBound(prim).ComputeAlignedRange()
        if not Gf.IsClose(bounds.GetSize(), Gf.Vec3d(*size), 1e-6) or not Gf.IsClose(bounds.GetMidpoint(), Gf.Vec3d(*position), 1e-6):
            raise ValueError('Referenced collider bounds mismatch: ' + prim_path)
        visual = stage.GetPrimAtPath(asset_path + '/Visual')
        if not visual:
            raise ValueError('Missing asset visual: ' + asset_path)
        geometry = [child for child in Usd.PrimRange(visual) if child.IsA(UsdGeom.Gprim)]
        if not geometry or any(not UsdShade.MaterialBindingAPI(child).ComputeBoundMaterial()[0] for child in geometry):
            raise ValueError('Missing asset geometry or material: ' + asset_path)
        visual_bounds = cache.ComputeWorldBound(visual).ComputeAlignedRange()
        if (visual_bounds.IsEmpty() or visual_bounds.GetMin()[2] < -1e-6
                or any(visual_bounds.GetMin()[axis] < bounds.GetMin()[axis] - 1e-6
                       or visual_bounds.GetMax()[axis] > bounds.GetMax()[axis] + 1e-6 for axis in range(3))):
            raise ValueError('Visual outside conservative collider or below seabed: ' + asset_path)
        asset_checks[asset_path] = {'asset_id': name, 'collision_path': prim_path,
                                   'bounds_size_m': list(bounds.GetSize()),
                                   'visual_bottom_m': visual_bounds.GetMin()[2]}
    frame = stage.GetPrimAtPath('/World/Structures/Frame')
    if frame.HasAPI(UsdPhysics.CollisionAPI):
        raise ValueError('Frame parent must not fill portal opening')
    left = cache.ComputeWorldBound(stage.GetPrimAtPath('/World/Structures/Frame/Left/Collision')).ComputeAlignedRange()
    right = cache.ComputeWorldBound(stage.GetPrimAtPath('/World/Structures/Frame/Right/Collision')).ComputeAlignedRange()
    raw_opening = right.GetMin()[0] - left.GetMax()[0]
    if abs(raw_opening - 1.8) > 1e-6:
        raise ValueError('Frame raw opening mismatch')
    for name in ('ROVInitial', 'TargetInitial'):
        truth = stage.GetPrimAtPath('/World/GroundTruth/' + name)
        subject = stage.GetPrimAtPath(truth.GetRelationship('truth:subject').GetTargets()[0])
        expected = UsdGeom.Xformable(truth).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        actual = UsdGeom.Xformable(subject).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        if not Gf.IsClose(expected.ExtractTranslation(), actual.ExtractTranslation(), 1e-6):
            raise ValueError('Initial truth mismatch')
    for name in ('Camera', 'IMU', 'DVL', 'Acoustic'):
        prim = stage.GetPrimAtPath(MOUNT + '/' + name)
        if not prim or prim.GetAttribute('interface:status').Get() != 'pending_runtime':
            raise ValueError('Missing or falsely accepted sensor interface')
    camera = stage.GetPrimAtPath(MOUNT + '/Camera')
    transform = UsdGeom.Xformable(camera).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
    if not Gf.IsClose(transform.TransformDir(Gf.Vec3d(0, 0, -1)), Gf.Vec3d(1, 0, 0), 1e-6):
        raise ValueError('Camera optical forward convention mismatch')
    return {'version': VERSION, 'scope': 'Fixed-layout CPU development fixture; not MUSE or production',
            'cpu_composition': 'passed', 'authored_asset_references': 'passed',
            'initial_translation_truth': 'passed', 'asset_checks': asset_checks,
            'frame_raw_opening_m': raw_opening,
            'camera_usd_minus_z_maps_to': 'world_plus_x_at_initial_pose',
            'box_sizes_m': sizes, 'production_saved': False,
            'acceptance': {name: 'pending' for name in (
                'muse_integration', 'whole_scene_collision_clearance', 'reachability',
                'isaac_load', 'physics', 'sensor_capture', 'acoustics', 'grasp', 'repeatability')}}
