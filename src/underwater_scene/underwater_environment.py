"""Rich underwater environment & ecology dressing (water dome, extended seabed, kelp, corals, pebbles, bubbles)."""

import json
import math
import random
from pathlib import Path

from pxr import Gf, Sdf, UsdGeom, UsdLux, UsdShade


WATER_LIGHTING = {
    'clear': {
        'turbidity': 0.15,
        'dome_color': (0.28, 0.62, 0.80),
        'dome_intensity': 1500.0,
        'sun_color': (0.78, 0.94, 0.98),
        'sun_intensity': 3200.0,
        'far_seabed_color': (0.14, 0.34, 0.44),
        'sun_elevation_deg': 60.0,
        'sun_azimuth_deg': -20.0,
        'atten_coeff': (0.08, 0.04, 0.02),
        'backscatter_coeff': (0.02, 0.02, 0.02),
        'backscatter_value': (0.0, 0.08, 0.12),
    },
    'coastal': {
        'turbidity': 0.45,
        'dome_color': (0.22, 0.54, 0.62),
        'dome_intensity': 1400.0,
        'sun_color': (0.72, 0.92, 0.90),
        'sun_intensity': 2800.0,
        'far_seabed_color': (0.12, 0.30, 0.34),
        'sun_elevation_deg': 55.0,
        'sun_azimuth_deg': -20.0,
        'atten_coeff': (0.15, 0.07, 0.04),
        'backscatter_coeff': (0.05, 0.05, 0.05),
        'backscatter_value': (0.0, 0.15, 0.20),
    },
    'turbid': {
        'turbidity': 0.85,
        'dome_color': (0.16, 0.40, 0.38),
        'dome_intensity': 1100.0,
        'sun_color': (0.60, 0.80, 0.74),
        'sun_intensity': 2000.0,
        'far_seabed_color': (0.09, 0.22, 0.20),
        'sun_elevation_deg': 48.0,
        'sun_azimuth_deg': -20.0,
        'atten_coeff': (0.40, 0.25, 0.18),
        'backscatter_coeff': (0.15, 0.15, 0.15),
        'backscatter_value': (0.03, 0.20, 0.22),
    },
}

# Piecewise-linear anchors across full turbidity [0.0, 1.0]
_TURBIDITY_CURVE = (
    (0.00, {
        'dome_color': (0.32, 0.68, 0.88),
        'dome_intensity': 1600.0,
        'sun_color': (0.84, 0.96, 1.00),
        'sun_intensity': 3500.0,
        'far_seabed_color': (0.16, 0.38, 0.50),
        'atten_coeff': (0.05, 0.025, 0.012),
        'backscatter_coeff': (0.01, 0.01, 0.01),
        'backscatter_value': (0.0, 0.05, 0.09),
    }),
    (0.15, WATER_LIGHTING['clear']),
    (0.45, WATER_LIGHTING['coastal']),
    (0.85, WATER_LIGHTING['turbid']),
    (1.00, {
        'dome_color': (0.13, 0.33, 0.28),
        'dome_intensity': 900.0,
        'sun_color': (0.52, 0.70, 0.60),
        'sun_intensity': 1500.0,
        'far_seabed_color': (0.07, 0.17, 0.14),
        'atten_coeff': (0.55, 0.36, 0.26),
        'backscatter_coeff': (0.22, 0.22, 0.22),
        'backscatter_value': (0.05, 0.23, 0.22),
    }),
)


def _clamp(val, lo, hi):
    return max(lo, min(hi, float(val)))


def _lerp_vec(a, b, t):
    return tuple(round(float(a[i]) + (float(b[i]) - float(a[i])) * t, 4) for i in range(len(a)))


def _interp_turbidity(turbidity):
    t = _clamp(turbidity, 0.0, 1.0)
    for idx in range(len(_TURBIDITY_CURVE) - 1):
        t0, p0 = _TURBIDITY_CURVE[idx]
        t1, p1 = _TURBIDITY_CURVE[idx + 1]
        if t <= t1 or idx == len(_TURBIDITY_CURVE) - 2:
            alpha = 0.0 if abs(t1 - t0) < 1e-9 else (t - t0) / (t1 - t0)
            alpha = _clamp(alpha, 0.0, 1.0)
            return {
                'dome_color': _lerp_vec(p0['dome_color'], p1['dome_color'], alpha),
                'dome_intensity': round(p0['dome_intensity'] + (p1['dome_intensity'] - p0['dome_intensity']) * alpha, 1),
                'sun_color': _lerp_vec(p0['sun_color'], p1['sun_color'], alpha),
                'sun_intensity': round(p0['sun_intensity'] + (p1['sun_intensity'] - p0['sun_intensity']) * alpha, 1),
                'far_seabed_color': _lerp_vec(p0['far_seabed_color'], p1['far_seabed_color'], alpha),
                'atten_coeff': _lerp_vec(p0['atten_coeff'], p1['atten_coeff'], alpha),
                'backscatter_coeff': _lerp_vec(p0['backscatter_coeff'], p1['backscatter_coeff'], alpha),
                'backscatter_value': _lerp_vec(p0['backscatter_value'], p1['backscatter_value'], alpha),
            }
    return dict(WATER_LIGHTING['coastal'])


def _parse_rgb_override(val):
    if isinstance(val, (list, tuple)) and len(val) == 3:
        return [round(_clamp(c, 0.0, 1.0), 4) for c in val]
    if isinstance(val, str):
        s = val.strip().lstrip('#')
        if len(s) == 6:
            try:
                return [round(int(s[i:i + 2], 16) / 255.0, 4) for i in (0, 2, 4)]
            except ValueError:
                return None
    return None


def resolve_environment_params(water_preset='coastal', env_overrides=None):
    """Resolve continuous underwater turbidity, lighting, OceanSim optics, and ecology settings."""
    preset_key = str(water_preset or 'coastal').lower()
    if preset_key not in WATER_LIGHTING:
        preset_key = 'coastal'
    base = WATER_LIGHTING[preset_key]
    overrides = dict(env_overrides or {})

    if 'turbidity' in overrides and overrides['turbidity'] is not None:
        turbidity = round(_clamp(overrides['turbidity'], 0.0, 1.0), 3)
        interp = _interp_turbidity(turbidity)
    else:
        turbidity = float(base['turbidity'])
        interp = {
            'dome_color': base['dome_color'],
            'dome_intensity': base['dome_intensity'],
            'sun_color': base['sun_color'],
            'sun_intensity': base['sun_intensity'],
            'far_seabed_color': base['far_seabed_color'],
            'atten_coeff': base['atten_coeff'],
            'backscatter_coeff': base['backscatter_coeff'],
            'backscatter_value': base['backscatter_value'],
        }

    dome_intensity = round(_clamp(overrides.get('dome_intensity', interp['dome_intensity']), 100.0, 5000.0), 1)
    sun_intensity = round(_clamp(overrides.get('sun_intensity', interp['sun_intensity']), 0.0, 10000.0), 1)
    sun_elevation = round(_clamp(overrides.get('sun_elevation_deg', base['sun_elevation_deg']), 5.0, 90.0), 1)
    sun_azimuth = round(_clamp(overrides.get('sun_azimuth_deg', base['sun_azimuth_deg']), -180.0, 180.0), 1)

    dome_color = list(interp['dome_color'])
    sun_color = list(interp['sun_color'])
    far_color = list(interp['far_seabed_color'])
    tint = _parse_rgb_override(overrides.get('water_tint'))
    if tint is not None:
        dome_color = list(_lerp_vec(dome_color, tint, 0.55))
        far_color = list(_lerp_vec(far_color, [c * 0.55 for c in tint], 0.5))

    ecology_enabled = bool(overrides.get('ecology_enabled', True))
    ecology_density = round(_clamp(overrides.get('ecology_density', 1.0), 0.0, 2.5), 2)
    if not ecology_enabled:
        ecology_density = 0.0

    # Approximate underwater optical visibility range (Koschmieder ~ 3.0 / mean_atten)
    mean_atten = max(1e-3, sum(interp['atten_coeff']) / 3.0)
    visibility_m = round(min(60.0, 3.0 / mean_atten), 1)

    return {
        'water_preset': preset_key,
        'turbidity': turbidity,
        'estimated_visibility_m': visibility_m,
        'dome_intensity': dome_intensity,
        'dome_color': [round(float(v), 4) for v in dome_color],
        'sun_intensity': sun_intensity,
        'sun_color': [round(float(v), 4) for v in sun_color],
        'sun_elevation_deg': sun_elevation,
        'sun_azimuth_deg': sun_azimuth,
        'far_seabed_color': [round(float(v), 4) for v in far_color],
        'water_tint': tint,
        'atten_coeff': [round(float(v), 4) for v in interp['atten_coeff']],
        'backscatter_coeff': [round(float(v), 4) for v in interp['backscatter_coeff']],
        'backscatter_value': [round(float(v), 4) for v in interp['backscatter_value']],
        'ecology_enabled': ecology_enabled,
        'ecology_density': ecology_density,
    }


def write_oceansim_water_yaml(path, env_params):
    """Write OceanSim-compatible water optical YAML file matching resolved turbidity."""
    resolved = resolve_environment_params(
        env_params.get('water_preset', 'coastal') if isinstance(env_params, dict) else 'coastal',
        env_params if isinstance(env_params, dict) else None,
    )
    lines = [
        f"backscatter_value: {json.dumps(resolved['backscatter_value'])}",
        f"atten_coeff: {json.dumps(resolved['atten_coeff'])}",
        f"backscatter_coeff: {json.dumps(resolved['backscatter_coeff'])}",
    ]
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('\n'.join(lines) + '\n')
    return target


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


def add_underwater_environment(seabed_stage, seabed_cfg, water_preset='coastal', env_cfg=None):
    """Add underwater dome lighting, directional sunbeam, far seabed apron, and continuous water optical attributes."""
    resolved = resolve_environment_params(water_preset, env_cfg)
    env_scope = UsdGeom.Scope.Define(seabed_stage, '/World/Seabed/UnderwaterEnv').GetPrim()
    env_scope.CreateAttribute('uw:waterPreset', Sdf.ValueTypeNames.String).Set(str(resolved['water_preset']))
    env_scope.CreateAttribute('uw:turbidity', Sdf.ValueTypeNames.Float).Set(float(resolved['turbidity']))
    env_scope.CreateAttribute('uw:estimatedVisibilityM', Sdf.ValueTypeNames.Float).Set(float(resolved['estimated_visibility_m']))
    env_scope.CreateAttribute('uw:attenCoeff', Sdf.ValueTypeNames.Float3).Set(Gf.Vec3f(*resolved['atten_coeff']))
    env_scope.CreateAttribute('uw:backscatterCoeff', Sdf.ValueTypeNames.Float3).Set(Gf.Vec3f(*resolved['backscatter_coeff']))
    env_scope.CreateAttribute('uw:backscatterValue', Sdf.ValueTypeNames.Float3).Set(Gf.Vec3f(*resolved['backscatter_value']))

    # 1. Deep blue-green underwater dome light (replaces harsh white air background in Isaac Sim!)
    dome = UsdLux.DomeLight.Define(seabed_stage, '/World/Seabed/UnderwaterEnv/UnderwaterDome')
    dome.CreateIntensityAttr(float(resolved['dome_intensity']))
    dome.CreateColorAttr(Gf.Vec3f(*resolved['dome_color']))

    # 2. Filtered overhead sunlight (elevation 90° -> straight down along -Z -> RotateX=0; lower elevation -> tilted)
    sun = UsdLux.DistantLight.Define(seabed_stage, '/World/Seabed/UnderwaterEnv/SurfaceSunlight')
    sun.CreateIntensityAttr(float(resolved['sun_intensity']))
    sun.CreateColorAttr(Gf.Vec3f(*resolved['sun_color']))
    sun.CreateAngleAttr(3.5)
    zenith_tilt = round(90.0 - float(resolved['sun_elevation_deg']), 2)
    azimuth = float(resolved['sun_azimuth_deg'])
    UsdGeom.Xformable(sun.GetPrim()).AddRotateXYZOp().Set(Gf.Vec3f(zenith_tilt, azimuth, 15.0))

    # 3. Far surrounding ocean floor apron (90x90m at z=-0.45m) so the active seabed never floats in empty space
    apron_mat = _make_pbr_mat(
        seabed_stage, '/World/Seabed/UnderwaterEnv/Looks', 'FarOceanFloor',
        resolved['far_seabed_color'], roughness=0.95,
    )
    apron = UsdGeom.Mesh.Define(seabed_stage, '/World/Seabed/UnderwaterEnv/FarOceanFloor')
    r = max(45.0, float(max(seabed_cfg.get('width_m', 16.0), seabed_cfg.get('depth_m', 12.0))) * 2.2)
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
    return resolved


def add_underwater_ecology(seabed_stage, layout, height_fn, seed=42, env_cfg=None):
    """Populate visual-only underwater ecology (kelp clusters, corals, pebbles, bubbles) outside the ROV corridor."""
    resolved = resolve_environment_params(layout.get('water_preset', 'coastal'), env_cfg or layout.get('environment'))
    counts = {'kelp_clusters': 0, 'coral_clusters': 0, 'pebbles': 0, 'bubbles': 0}
    eco_root = '/World/Seabed/Ecology'
    UsdGeom.Scope.Define(seabed_stage, eco_root)
    density = float(resolved['ecology_density']) if resolved['ecology_enabled'] else 0.0
    if density <= 1e-3:
        return counts

    rng = random.Random(f'uw-ecology:{seed}')
    seabed_cfg = layout['seabed']
    w = float(seabed_cfg['width_m'])
    d = float(seabed_cfg['depth_m'])
    hx, hy = max(1.0, 0.5 * w - 0.8), max(1.0, 0.5 * d - 0.8)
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

    n_kelp = int(round(14 * density))
    n_coral = int(round(10 * density))
    n_pebbles = int(round(45 * density))
    n_bubbles = int(round(30 * density))

    # 1. Kelp / seagrass clusters
    for k in range(n_kelp):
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

    # 2. Branching coral & tube sponge clusters
    for c in range(n_coral):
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

    # 3. Scattered seabed pebbles & small stones
    for p in range(n_pebbles):
        x, y = rng.uniform(-hx, hx), rng.uniform(-hy, hy)
        z = height_fn(x, y, seabed_cfg)
        sx = rng.uniform(0.08, 0.28)
        sy = rng.uniform(0.07, 0.24)
        sz = rng.uniform(0.04, 0.14)
        sph = UsdGeom.Sphere.Define(seabed_stage, f'{eco_root}/Pebble_{p:03d}')
        sph.CreateRadiusAttr(0.5)
        sph.AddTranslateOp().Set(Gf.Vec3d(x, y, z + 0.30 * sz))
        sph.AddRotateZOp().Set(float(rng.uniform(0.0, 180.0)))
        sph.AddScaleOp().Set(Gf.Vec3f(float(sx), float(sy), float(sz)))
        UsdShade.MaterialBindingAPI.Apply(sph.GetPrim()).Bind(pebble_mats[p % len(pebble_mats)])
        counts['pebbles'] += 1

    # 4. Subtle suspended bubbles / marine snow
    for b in range(n_bubbles):
        x = rng.uniform(-hx, hx)
        y = rng.uniform(-hy, hy)
        z = rng.uniform(0.8, 3.8)
        bub = UsdGeom.Sphere.Define(seabed_stage, f'{eco_root}/Bubble_{b:03d}')
        bub.CreateRadiusAttr(float(rng.uniform(0.012, 0.028)))
        bub.AddTranslateOp().Set(Gf.Vec3d(x, y, z))
        UsdShade.MaterialBindingAPI.Apply(bub.GetPrim()).Bind(bubble_mat)
        counts['bubbles'] += 1

    return counts
