"""Rich underwater environment & ecology dressing (water dome, extended seabed, kelp, corals, pebbles, bubbles)."""

import math
import random

from pxr import Gf, Sdf, UsdGeom, UsdLux, UsdShade


WATER_LIGHTING = {
    'clear': {
        'dome_color': (0.28, 0.62, 0.80),
        'dome_intensity': 1500.0,
        'sun_color': (0.78, 0.94, 0.98),
        'sun_intensity': 3200.0,
        'far_seabed_color': (0.14, 0.34, 0.44),
    },
    'coastal': {
        'dome_color': (0.22, 0.54, 0.62),
        'dome_intensity': 1400.0,
        'sun_color': (0.72, 0.92, 0.90),
        'sun_intensity': 2800.0,
        'far_seabed_color': (0.12, 0.30, 0.34),
    },
    'turbid': {
        'dome_color': (0.16, 0.40, 0.38),
        'dome_intensity': 1100.0,
        'sun_color': (0.60, 0.80, 0.74),
        'sun_intensity': 2000.0,
        'far_seabed_color': (0.09, 0.22, 0.20),
    },
}


def _make_pbr_mat(stage, scope, name, color_rgb, roughness=0.75, metallic=0.0, opacity=1.0):
    UsdGeom.Scope.Define(stage, scope)
    path = f'{scope}/{name}'
    existing = stage.GetPrimAtPath(path)
    if existing:
        return UsdShade.Material(existing)
    mat = UsdShade.Material.Define(stage, path)
    shader = UsdShade.Shader.Define(stage, path + '/Shader')
    shader.CreateIdAttr('UsdPreviewSurface')
    shader.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color_rgb))
    shader.CreateInput('roughness', Sdf.ValueTypeNames.Float).Set(float(roughness))
    shader.CreateInput('metallic', Sdf.ValueTypeNames.Float).Set(float(metallic))
    if opacity < 0.999:
        shader.CreateInput('opacity', Sdf.ValueTypeNames.Float).Set(float(opacity))
    shader.CreateOutput('surface', Sdf.ValueTypeNames.Token)
    mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), 'surface')
    return mat


def _build_kelp_blade_mesh(stage, path, base_xyz, height, width, lean_x, lean_y, yaw_rad, mat):
    """Build a gently curved, tapered kelp/seagrass frond mesh (visual-only, no collider)."""
    segs = 6
    pts = []
    indices = []
    cy, sy = math.cos(yaw_rad), math.sin(yaw_rad)
    bx, by, bz = base_xyz
    for i in range(segs + 1):
        t = i / segs
        w = width * (1.0 - 0.72 * t) * (0.85 + 0.15 * math.sin(t * math.pi))
        wave = 0.08 * height * math.sin(t * math.pi * 1.5)
        lx = lean_x * (t ** 1.6) + wave
        ly = lean_y * (t ** 1.6)
        lz = height * t
        # Left & right edge of blade
        for side in (-0.5, 0.5):
            px_local = lx + side * w * (-sy)
            py_local = ly + side * w * cy
            pts.append(Gf.Vec3f(float(bx + px_local), float(by + py_local), float(bz + lz)))
    for i in range(segs):
        v0, v1 = 2 * i, 2 * i + 1
        v2, v3 = 2 * i + 2, 2 * i + 3
        indices.extend([v0, v1, v3, v0, v3, v2])

    mesh = UsdGeom.Mesh.Define(stage, path)
    mesh.CreatePointsAttr(pts)
    mesh.CreateFaceVertexCountsAttr([3] * (len(indices) // 3))
    mesh.CreateFaceVertexIndicesAttr(indices)
    mesh.CreateDoubleSidedAttr(True)
    mesh.CreateSubdivisionSchemeAttr('none')
    mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(pts))
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat)


def add_underwater_environment(seabed_stage, seabed_cfg, water_preset='coastal'):
    """Add underwater dome lighting, directional sunbeam, far seabed apron, and overhead water surface."""
    preset = WATER_LIGHTING.get(water_preset, WATER_LIGHTING['coastal'])
    UsdGeom.Scope.Define(seabed_stage, '/World/Seabed/UnderwaterEnv')

    # 1. Deep blue-green underwater dome light (replaces harsh white air background in Isaac Sim!)
    dome = UsdLux.DomeLight.Define(seabed_stage, '/World/Seabed/UnderwaterEnv/UnderwaterDome')
    dome.CreateIntensityAttr(preset['dome_intensity'])
    dome.CreateColorAttr(Gf.Vec3f(*preset['dome_color']))

    # 2. Filtered overhead sunlight
    sun = UsdLux.DistantLight.Define(seabed_stage, '/World/Seabed/UnderwaterEnv/SurfaceSunlight')
    sun.CreateIntensityAttr(preset['sun_intensity'])
    sun.CreateColorAttr(Gf.Vec3f(*preset['sun_color']))
    sun.CreateAngleAttr(3.5)
    UsdGeom.Xformable(sun.GetPrim()).AddRotateXYZOp().Set(Gf.Vec3f(30.0, -20.0, 15.0))

    # 3. Far surrounding ocean floor apron (90x90m at z=-0.45m) so the active seabed never floats in empty space
    apron_mat = _make_pbr_mat(
        seabed_stage, '/World/Seabed/UnderwaterEnv/Looks', 'FarOceanFloor',
        preset['far_seabed_color'], roughness=0.95,
    )
    apron = UsdGeom.Mesh.Define(seabed_stage, '/World/Seabed/UnderwaterEnv/FarOceanFloor')
    r = 45.0
    z_far = -0.42
    pts = [Gf.Vec3f(-r, -r, z_far), Gf.Vec3f(r, -r, z_far), Gf.Vec3f(r, r, z_far), Gf.Vec3f(-r, r, z_far)]
    apron.CreatePointsAttr(pts)
    apron.CreateFaceVertexCountsAttr([3, 3])
    apron.CreateFaceVertexIndicesAttr([0, 1, 2, 0, 2, 3])
    apron.CreateNormalsAttr([Gf.Vec3f(0, 0, 1)] * 4)
    apron.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    apron.CreateSubdivisionSchemeAttr('none')
    apron.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(pts))
    UsdShade.MaterialBindingAPI.Apply(apron.GetPrim()).Bind(apron_mat)


def add_underwater_ecology(seabed_stage, layout, height_fn, seed=42):
    """Populate visual-only underwater ecology (kelp clusters, corals, pebbles, bubbles) outside the ROV corridor."""
    rng = random.Random(f'uw-ecology:{seed}')
    seabed_cfg = layout['seabed']
    w = float(seabed_cfg['width_m'])
    d = float(seabed_cfg['depth_m'])
    hx, hy = 0.5 * w - 0.8, 0.5 * d - 0.8
    path_xy = layout.get('reachability', {}).get('path_xy', [])

    # Keep a clean 1.0 m visual corridor around the A* path and target so ecology enhances rather than blocks
    def near_path(x, y, min_dist=1.05):
        for pt in path_xy[::2]:
            if math.hypot(x - pt[0], y - pt[1]) < min_dist:
                return True
        tgt = layout['target']['position']
        if math.hypot(x - tgt[0], y - tgt[1]) < 0.9:
            return True
        return False

    eco_root = '/World/Seabed/Ecology'
    UsdGeom.Scope.Define(seabed_stage, eco_root)
    look_scope = eco_root + '/Looks'

    kelp_mats = [
        _make_pbr_mat(seabed_stage, look_scope, 'KelpDark', (0.11, 0.28, 0.13), roughness=0.72),
        _make_pbr_mat(seabed_stage, look_scope, 'KelpOlive', (0.19, 0.33, 0.14), roughness=0.70),
    ]
    coral_mats = [
        _make_pbr_mat(seabed_stage, look_scope, 'CoralOrange', (0.78, 0.34, 0.18), roughness=0.68),
        _make_pbr_mat(seabed_stage, look_scope, 'CoralPurple', (0.48, 0.22, 0.44), roughness=0.70),
        _make_pbr_mat(seabed_stage, look_scope, 'CoralGold', (0.76, 0.60, 0.18), roughness=0.65),
    ]
    pebble_mats = [
        _make_pbr_mat(seabed_stage, look_scope, 'PebbleGray', (0.34, 0.35, 0.33), roughness=0.88),
        _make_pbr_mat(seabed_stage, look_scope, 'PebbleBrown', (0.42, 0.36, 0.28), roughness=0.90),
    ]
    bubble_mat = _make_pbr_mat(seabed_stage, look_scope, 'Bubble', (0.78, 0.94, 0.98), roughness=0.10, opacity=0.45)

    counts = {'kelp_clusters': 0, 'coral_clusters': 0, 'pebbles': 0, 'bubbles': 0}

    # 1. Kelp / seagrass clusters (14 clusters, 5-7 fronds each)
    for k in range(14):
        for _ in range(30):
            x, y = rng.uniform(-hx, hx), rng.uniform(-hy, hy)
            if near_path(x, y, 1.15):
                continue
            z = height_fn(x, y, seabed_cfg) - 0.02
            cluster = f'{eco_root}/Kelp_{k:02d}'
            UsdGeom.Xform.Define(seabed_stage, cluster)
            for f in range(rng.randint(5, 7)):
                fx = x + rng.uniform(-0.25, 0.25)
                fy = y + rng.uniform(-0.25, 0.25)
                fz = height_fn(fx, fy, seabed_cfg) - 0.02
                _build_kelp_blade_mesh(
                    seabed_stage,
                    f'{cluster}/Frond_{f:02d}',
                    (fx, fy, fz),
                    height=rng.uniform(0.65, 1.45),
                    width=rng.uniform(0.08, 0.14),
                    lean_x=rng.uniform(-0.22, 0.22),
                    lean_y=rng.uniform(-0.22, 0.22),
                    yaw_rad=rng.uniform(0.0, math.tau),
                    mat=kelp_mats[f % len(kelp_mats)],
                )
            counts['kelp_clusters'] += 1
            break

    # 2. Branching coral & tube sponge clusters (10 clusters)
    for c in range(10):
        for _ in range(30):
            x, y = rng.uniform(-hx, hx), rng.uniform(-hy, hy)
            if near_path(x, y, 1.15):
                continue
            z = height_fn(x, y, seabed_cfg) - 0.02
            mat = coral_mats[c % len(coral_mats)]
            cluster = f'{eco_root}/Coral_{c:02d}'
            UsdGeom.Xform.Define(seabed_stage, cluster)
            for b in range(rng.randint(4, 6)):
                ang = rng.uniform(0.0, math.tau)
                tilt = rng.uniform(12.0, 38.0)
                bh = rng.uniform(0.22, 0.50)
                br = rng.uniform(0.03, 0.06)
                cyl = UsdGeom.Cylinder.Define(seabed_stage, f'{cluster}/Branch_{b:02d}')
                cyl.CreateAxisAttr('Z')
                cyl.CreateRadiusAttr(float(br))
                cyl.CreateHeightAttr(float(bh))
                cyl.AddTranslateOp().Set(Gf.Vec3d(
                    x + 0.10 * math.cos(ang),
                    y + 0.10 * math.sin(ang),
                    z + 0.45 * bh,
                ))
                cyl.AddRotateXYZOp().Set(Gf.Vec3f(
                    float(tilt * math.sin(ang)),
                    float(tilt * math.cos(ang)),
                    float(math.degrees(ang)),
                ))
                UsdShade.MaterialBindingAPI.Apply(cyl.GetPrim()).Bind(mat)
            counts['coral_clusters'] += 1
            break

    # 3. Scattered seabed pebbles & small stones (45 stones across the seabed)
    for p in range(45):
        x, y = rng.uniform(-hx, hx), rng.uniform(-hy, hy)
        z = height_fn(x, y, seabed_cfg)
        sx = rng.uniform(0.08, 0.28)
        sy = rng.uniform(0.07, 0.24)
        sz = rng.uniform(0.04, 0.14)
        sph = UsdGeom.Sphere.Define(seabed_stage, f'{eco_root}/Pebble_{p:02d}')
        sph.CreateRadiusAttr(0.5)
        sph.AddTranslateOp().Set(Gf.Vec3d(x, y, z + 0.30 * sz))
        sph.AddRotateZOp().Set(float(rng.uniform(0.0, 180.0)))
        sph.AddScaleOp().Set(Gf.Vec3f(float(sx), float(sy), float(sz)))
        UsdShade.MaterialBindingAPI.Apply(sph.GetPrim()).Bind(pebble_mats[p % len(pebble_mats)])
        counts['pebbles'] += 1

    # 4. Subtle suspended bubbles / marine snow (30 tiny translucent spheres in mid-water)
    for b in range(30):
        x = rng.uniform(-hx, hx)
        y = rng.uniform(-hy, hy)
        z = rng.uniform(0.8, 3.8)
        bub = UsdGeom.Sphere.Define(seabed_stage, f'{eco_root}/Bubble_{b:02d}')
        bub.CreateRadiusAttr(float(rng.uniform(0.012, 0.028)))
        bub.AddTranslateOp().Set(Gf.Vec3d(x, y, z))
        UsdShade.MaterialBindingAPI.Apply(bub.GetPrim()).Bind(bubble_mat)
        counts['bubbles'] += 1

    return counts
