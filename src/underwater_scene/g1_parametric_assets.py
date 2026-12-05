"""Parametric G1 underwater structure assemblies (reef, jacket, culvert, suspended lines, rocky cave, dam/sluice)."""

import itertools
import math
import random
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, UsdGeom, UsdPhysics, UsdShade

from .acoustic_mesh import compute_vertex_normals
from .g1 import member
from .g1_shells import panel


ROOT = Path(__file__).resolve().parents[2]
BEAM_ASSET = ROOT / 'assets/library-v1/beam_braced.usda'

G1_FAMILIES = {
    'g1_artificial_reef': {
        'id': 'g1_artificial_reef',
        'family': 'artificial_reef',
        'category': 'g1_parametric_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['人工鱼礁', '鱼礁', '镂空鱼礁', '鱼礁框架'],
        'tags_en': ['artificial_reef', 'reef_frame', 'hollow_reef'],
        'params': {'unit_size_m': 2.6, 'member_width_m': 0.2},
        'footprint_m': [2.8, 2.8, 2.8],
        'color_rgb': (0.48, 0.50, 0.46),
        'roughness': 0.85,
        'metallic': 0.05,
        'acoustic_reflectivity': 0.72,
    },
    'g1_jacket': {
        'id': 'g1_jacket',
        'family': 'jacket',
        'category': 'g1_parametric_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['导管架', '海洋平台导管架', '钢架', '桁架'],
        'tags_en': ['jacket', 'offshore_jacket', 'truss_frame'],
        'params': {'leg_spacing_m': 3.0, 'height_m': 3.8, 'bays': 2, 'member_width_m': 0.18},
        'footprint_m': [3.2, 3.2, 4.0],
        'color_rgb': (0.28, 0.42, 0.48),
        'roughness': 0.55,
        'metallic': 0.45,
        'acoustic_reflectivity': 0.92,
    },
    'g1_culvert': {
        'id': 'g1_culvert',
        'family': 'culvert',
        'category': 'g1_parametric_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['涵洞', '水下涵洞', '隧道', '混凝土通道'],
        'tags_en': ['culvert', 'tunnel', 'underwater_culvert'],
        'params': {'length_m': 4.4, 'inner_width_m': 2.4, 'inner_height_m': 2.0, 'thickness_m': 0.22},
        'footprint_m': [4.4, 2.84, 2.44],
        'color_rgb': (0.52, 0.53, 0.50),
        'roughness': 0.90,
        'metallic': 0.0,
        'acoustic_reflectivity': 0.74,
    },
    'g1_suspended_lines': {
        'id': 'g1_suspended_lines',
        'family': 'suspended_lines',
        'category': 'g1_parametric_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['悬挂绳索', '绳索架', '养殖挂架', '垂吊绳索', '海带架'],
        'tags_en': ['suspended_lines', 'hanging_ropes', 'aquaculture_rack'],
        'params': {
            'row_spacing_m': 3.0,
            'columns': 3,
            'line_spacing_m': 1.5,
            'suspension_height_m': 3.8,
            'hanging_length_m': 2.4,
            'rope_width_m': 0.08,
            'bend_m': 0.20,
        },
        'footprint_m': [5.2, 3.3, 3.9],
        'color_rgb': (0.34, 0.38, 0.26),
        'roughness': 0.80,
        'metallic': 0.05,
        'acoustic_reflectivity': 0.55,
    },
    'g1_underwater_cave': {
        'id': 'g1_underwater_cave',
        'family': 'underwater_cave',
        'category': 'g1_parametric_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['洞穴', '水下洞穴', '溶洞', '岩洞', '岩石隧道'],
        'tags_en': ['underwater_cave', 'cave', 'rock_tunnel', 'cavern'],
        'params': {'length_m': 7.2, 'inner_width_m': 3.6, 'inner_height_m': 3.0, 'wall_thickness_m': 0.85, 'relief_m': 0.32},
        'footprint_m': [7.2, 5.3, 3.85],
        'color_rgb': (0.20, 0.23, 0.22),
        'roughness': 0.92,
        'metallic': 0.02,
        'acoustic_reflectivity': 0.80,
    },
    'g1_dam_sluice': {
        'id': 'g1_dam_sluice',
        'family': 'dam_sluice',
        'category': 'g1_parametric_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['大坝', '水闸', '大坝水闸', '混凝土墙', '闸门', '桩基群'],
        'tags_en': ['dam', 'sluice', 'dam_sluice', 'concrete_wall', 'piles'],
        'params': {'wall_width_m': 7.6, 'wall_height_m': 3.8, 'wall_thickness_m': 0.7, 'gate_width_m': 2.6, 'gate_height_m': 2.4},
        'footprint_m': [3.4, 7.6, 3.8],
        'color_rgb': (0.46, 0.48, 0.46),
        'roughness': 0.88,
        'metallic': 0.04,
        'acoustic_reflectivity': 0.78,
    },
}


def build_g1_members(asset_id, seed=42):
    """Return (members_list, local_obstacle_boxes_xy) for all G1 parametric structures."""
    spec = G1_FAMILIES[asset_id]
    p = spec['params']
    family = spec['family']
    parts = []
    obstacle_boxes = []

    if family == 'artificial_reef':
        size = p['unit_size_m']
        w = p['member_width_m']
        half = 0.5 * size
        nodes = {}
        for i, (x, y, z) in enumerate(itertools.product((-half, half), (-half, half), (0.0, size))):
            nodes[i] = [x, y, z]
        for a, b in itertools.combinations(range(8), 2):
            if sum(x != y for x, y in zip(nodes[a], nodes[b])) == 1:
                parts.append(member(f'reef_{len(parts):02d}', nodes[a], nodes[b], w, 'reef_frame'))
        for sx, sy in itertools.product((-half, half), (-half, half)):
            obstacle_boxes.append((sx - w, sy - w, sx + w, sy + w))

    elif family == 'jacket':
        spacing = p['leg_spacing_m']
        height = p['height_m']
        bays = p['bays']
        w = p['member_width_m']
        half = 0.5 * spacing
        nodes = {}
        for level in range(bays + 1):
            for corner, (sx, sy) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
                nodes[(level, corner)] = [sx * half, sy * half, level * height / bays]
        for level in range(bays + 1):
            for corner in range(4):
                parts.append(member(f'ring_{len(parts):02d}', nodes[(level, corner)], nodes[(level, (corner + 1) % 4)], w, 'ring'))
        for level in range(bays):
            for corner in range(4):
                parts.append(member(f'leg_{len(parts):02d}', nodes[(level, corner)], nodes[(level + 1, corner)], w, 'leg'))
                first, second = (corner, (corner + 1) % 4) if level % 2 == 0 else ((corner + 1) % 4, corner)
                parts.append(member(f'brace_{len(parts):02d}', nodes[(level, first)], nodes[(level + 1, second)], w, 'brace'))
        obstacle_boxes.append((-half - w, -half - w, half + w, half + w))

    elif family == 'culvert':
        length = p['length_m']
        width = p['inner_width_m']
        height = p['inner_height_m']
        t = p['thickness_m']
        outer_w = width + 2 * t
        parts.append(panel('floor', family, [0.0, 0.0, 0.5 * t], [length, outer_w, t], 'floor'))
        parts.append(panel('roof', family, [0.0, 0.0, t + height + 0.5 * t], [length, outer_w, t], 'roof'))
        for sign, name in ((-1, 'left_wall'), (1, 'right_wall')):
            wy = sign * 0.5 * (width + t)
            parts.append(panel(name, family, [0.0, wy, t + 0.5 * height], [length, t, height + t], 'wall'))
            obstacle_boxes.append((-0.5 * length, wy - 0.5 * t, 0.5 * length, wy + 0.5 * t))

    elif family == 'suspended_lines':
        rng = random.Random(f'g1-suspended:{seed}')
        cols = p['columns']
        span = (cols - 1) * p['line_spacing_m']
        height = p['suspension_height_m']
        hang = p['hanging_length_m']
        rw = p['rope_width_m']
        bend = p['bend_m']
        ys = [-0.5 * p['row_spacing_m'], 0.5 * p['row_spacing_m']]
        xs = [-0.5 * span - 0.8] + [(i - 0.5 * (cols - 1)) * p['line_spacing_m'] for i in range(cols)] + [0.5 * span + 0.8]
        nodes = {}
        for row, y in enumerate(ys):
            for i, x in enumerate(xs):
                nodes[(row, i)] = [x, y, height]
            for i in range(len(xs) - 1):
                parts.append(member(f'rail_{len(parts):02d}', nodes[(row, i)], nodes[(row, i + 1)], 0.16, 'support_rail'))
            for i in (0, len(xs) - 1):
                foot = [xs[i], y, 0.0]
                parts.append(member(f'post_{len(parts):02d}', foot, nodes[(row, i)], 0.20, 'ground_post'))
                obstacle_boxes.append((xs[i] - 0.15, y - 0.15, xs[i] + 0.15, y + 0.15))
            for col in range(cols):
                prev = nodes[(row, col + 1)]
                x = xs[col + 1]
                for knot in range(1, 4):
                    frac = knot / 3.0
                    cur = [
                        x + rng.uniform(-1.0, 1.0) * bend * math.sin(math.pi * frac),
                        y + rng.uniform(-1.0, 1.0) * bend * math.sin(math.pi * frac),
                        height - hang * frac,
                    ]
                    parts.append(member(f'rope_{len(parts):02d}', prev, cur, rw, 'static_line'))
                    prev = cur
                obstacle_boxes.append((x - 0.25, y - 0.25, x + 0.25, y + 0.25))
        for i in (0, len(xs) - 1):
            parts.append(member(f'cross_{len(parts):02d}', nodes[(0, i)], nodes[(1, i)], 0.16, 'cross_rail'))

    elif family == 'underwater_cave':
        # Enclosed rocky arch cave: left & right rock walls block 2D A*, center 3.6m tunnel stays open!
        length = p['length_m']
        iw = p['inner_width_m']
        wt = p['wall_thickness_m']
        for sign in (-1, 1):
            y0 = sign * (0.5 * iw)
            y1 = sign * (0.5 * iw + wt)
            obstacle_boxes.append((-0.5 * length, min(y0, y1), 0.5 * length, max(y0, y1)))
        # Mesh-based geometry is emitted directly in compose_g1_assembly; return sentinel descriptor
        parts = [{'id': 'cave_arch_mesh', 'structural_role': 'rock_cave_arch'}]

    elif family == 'dam_sluice':
        # Concrete dam wall with passable 2.6m central sluice opening + 4 front piles!
        ww = p['wall_width_m']
        wh = p['wall_height_m']
        wt = p['wall_thickness_m']
        gw = p['gate_width_m']
        gh = p['gate_height_m']
        side_w = 0.5 * (ww - gw)
        # Left & right dam walls (block 2D A*)
        for sign, name in ((-1, 'dam_wall_right'), (1, 'dam_wall_left')):
            wy = sign * (0.5 * gw + 0.5 * side_w)
            parts.append(panel(name, family, [0.0, wy, 0.5 * wh], [wt, side_w, wh], 'concrete_wall'))
            obstacle_boxes.append((-0.5 * wt, wy - 0.5 * side_w, 0.5 * wt, wy + 0.5 * side_w))
        # Upper sluice lintel above the 2.4m tall opening (ROV flies under it!)
        lintel_h = wh - gh
        parts.append(panel('sluice_lintel', family, [0.0, 0.0, gh + 0.5 * lintel_h], [wt, gw + 0.2, lintel_h], 'sluice_lintel'))
        # 4 concrete piles in front of the dam (2 on each side of the central channel, leaving 3.0m clear aisle)
        for ix, px in enumerate((-1.4, -0.8)):
            for sy, sname in ((-2.2, 'R'), (2.2, 'L')):
                parts.append(panel(f'pile_{ix}_{sname}', family, [px, sy, 0.5 * (wh - 0.4)], [0.36, 0.36, wh - 0.4], 'dam_pile'))
                obstacle_boxes.append((px - 0.20, sy - 0.20, px + 0.20, sy + 0.20))
    else:
        raise ValueError('Unsupported G1 family: ' + str(family))

    return parts, obstacle_boxes


def _define_g1_material(stage, scope_path, name, color_rgb, roughness, metallic):
    UsdGeom.Scope.Define(stage, scope_path)
    mat_path = f'{scope_path}/{name}'
    existing = stage.GetPrimAtPath(mat_path)
    if existing:
        return UsdShade.Material(existing)
    mat = UsdShade.Material.Define(stage, mat_path)
    shader = UsdShade.Shader.Define(stage, mat_path + '/Shader')
    shader.CreateIdAttr('UsdPreviewSurface')
    shader.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color_rgb))
    shader.CreateInput('roughness', Sdf.ValueTypeNames.Float).Set(float(roughness))
    shader.CreateInput('metallic', Sdf.ValueTypeNames.Float).Set(float(metallic))
    shader.CreateOutput('surface', Sdf.ValueTypeNames.Token)
    mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), 'surface')
    return mat


def _build_rocky_cave_mesh(stage, prim_path, params, seed, mat):
    """Build a high-relief 3D displaced rocky cave arch mesh (rich vertex detail for realistic sonar echoes!)."""
    length = float(params['length_m'])
    ry = 0.5 * float(params['inner_width_m'])
    rz = float(params['inner_height_m'])
    wt = float(params['wall_thickness_m'])
    relief = float(params['relief_m'])
    phase = (int(seed) % 97) * 0.13

    nx, ntheta = 36, 26  # ~3,500+ triangles: rich rocky relief for sonar, fast for ray-tracing!
    xs = np.linspace(-0.5 * length, 0.5 * length, nx)
    thetas = np.linspace(0.0, math.pi, ntheta)

    def rock_disp(x, th, scale=1.0):
        return scale * relief * (
            0.50 * math.sin(1.4 * x + 3.0 * th + phase) * math.cos(0.9 * x - 2.0 * th)
            + 0.30 * math.sin(2.9 * x - 5.0 * th + 1.7 * phase)
            + 0.20 * math.cos(4.3 * x + 7.0 * th)
        )

    pts = []
    # Inner shell (0 .. nx*ntheta-1) and outer shell (nx*ntheta .. 2*nx*ntheta-1)
    for shell_idx in range(2):
        for x in xs:
            for th in thetas:
                # Taper relief to 0 near floor contact (th=0, pi) so cave sits flush on seabed
                floor_blend = math.sin(th) ** 0.5
                d_in = rock_disp(x, th, 1.0) * floor_blend
                d_out = rock_disp(x, th, 1.3) * floor_blend
                if shell_idx == 0:
                    y = (ry + d_in) * math.cos(th)
                    z = max(0.0, (rz + d_in) * math.sin(th))
                else:
                    y = (ry + wt + d_out) * math.cos(th)
                    z = max(0.0, (rz + wt + d_out) * math.sin(th))
                pts.append([x, y, z])

    pts_np = np.asarray(pts, dtype=np.float64)
    tris = []
    stride = nx * ntheta

    # Inner arch faces (normals pointing inward into cave)
    for ix in range(nx - 1):
        for it in range(ntheta - 1):
            a = ix * ntheta + it
            b = (ix + 1) * ntheta + it
            c = (ix + 1) * ntheta + (it + 1)
            d = ix * ntheta + (it + 1)
            tris.append([a, c, b])
            tris.append([a, d, c])

    # Outer arch faces (normals pointing outward)
    for ix in range(nx - 1):
        for it in range(ntheta - 1):
            a = stride + ix * ntheta + it
            b = stride + (ix + 1) * ntheta + it
            c = stride + (ix + 1) * ntheta + (it + 1)
            d = stride + ix * ntheta + (it + 1)
            tris.append([a, b, c])
            tris.append([a, c, d])

    # Stitch front & back arch rims (ix = 0 and ix = nx - 1)
    for ix, flip in ((0, False), (nx - 1, True)):
        for it in range(ntheta - 1):
            i0 = ix * ntheta + it
            i1 = ix * ntheta + it + 1
            o0 = stride + i0
            o1 = stride + i1
            if flip:
                tris.extend([[i0, o0, o1], [i0, o1, i1]])
            else:
                tris.extend([[i0, o1, o0], [i0, i1, o1]])

    tris_np = np.asarray(tris, dtype=np.int32)
    normals = compute_vertex_normals(pts_np, tris_np)

    mesh = UsdGeom.Mesh.Define(stage, prim_path)
    usd_pts = [Gf.Vec3f(float(p[0]), float(p[1]), float(p[2])) for p in pts_np]
    usd_nrm = [Gf.Vec3f(float(n[0]), float(n[1]), float(n[2])) for n in normals]
    mesh.CreatePointsAttr(usd_pts)
    mesh.CreateFaceVertexCountsAttr([3] * len(tris_np))
    mesh.CreateFaceVertexIndicesAttr(tris_np.reshape(-1).tolist())
    mesh.CreateNormalsAttr(usd_nrm)
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    mesh.CreateDoubleSidedAttr(True)
    mesh.CreateSubdivisionSchemeAttr('none')
    mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(usd_pts))
    UsdPhysics.CollisionAPI.Apply(mesh.GetPrim()).CreateCollisionEnabledAttr(True)
    UsdPhysics.MeshCollisionAPI.Apply(mesh.GetPrim()).CreateApproximationAttr('none')
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat)
    mesh.GetPrim().CreateAttribute('g1:role', Sdf.ValueTypeNames.String).Set('rock_cave_arch')
    return len(tris_np)


def _build_relief_concrete_box_mesh(stage, prim_path, pos, size_xyz, seed, mat, relief_m=0.028, role='concrete_wall'):
    """Build a subdivided, weathered concrete box UsdGeom.Mesh with surface relief for realistic FLS sonar & optics."""
    sx, sy, sz = float(size_xyz[0]), float(size_xyz[1]), float(size_xyz[2])
    hx, hy, hz = 0.5 * sx, 0.5 * sy, 0.5 * sz
    nx = max(3, min(14, int(round(sx / 0.35)) + 1))
    ny = max(3, min(18, int(round(sy / 0.35)) + 1))
    nz = max(3, min(14, int(round(sz / 0.35)) + 1))
    phase = (int(seed) % 101) * 0.17

    def concrete_disp(x, y, z):
        # Horizontal formwork seam ridges + weathered marine concrete roughness
        seam = 0.45 * math.sin(6.5 * z + phase)
        rough = 0.35 * math.sin(3.2 * x + 2.8 * y + phase) * math.cos(2.4 * z - 1.9 * y)
        micro = 0.20 * math.cos(7.1 * x - 6.3 * y + 5.2 * z)
        return relief_m * (seam + rough + micro)

    pts = []
    tris = []

    def add_face(u_vals, v_vals, to_xyz, normal_dir, flip=False):
        base = len(pts)
        nu, nv = len(u_vals), len(v_vals)
        for iu, u in enumerate(u_vals):
            for iv, v in enumerate(v_vals):
                x, y, z = to_xyz(u, v)
                # Keep edges flush so all 6 faces meet seamlessly without cracks
                on_edge = (iu == 0 or iu == nu - 1 or iv == 0 or iv == nv - 1)
                d = 0.0 if on_edge else concrete_disp(x, y, z)
                pts.append([
                    x + d * normal_dir[0],
                    y + d * normal_dir[1],
                    z + d * normal_dir[2],
                ])
        for iu in range(nu - 1):
            for iv in range(nv - 1):
                a = base + iu * nv + iv
                b = base + (iu + 1) * nv + iv
                c = base + (iu + 1) * nv + (iv + 1)
                d_idx = base + iu * nv + (iv + 1)
                if flip:
                    tris.append([a, c, b])
                    tris.append([a, d_idx, c])
                else:
                    tris.append([a, b, c])
                    tris.append([a, c, d_idx])

    xs = np.linspace(-hx, hx, nx)
    ys = np.linspace(-hy, hy, ny)
    zs = np.linspace(-hz, hz, nz)
    # +X and -X faces
    add_face(ys, zs, lambda y, z: (hx, y, z), (1.0, 0.0, 0.0), flip=False)
    add_face(ys, zs, lambda y, z: (-hx, y, z), (-1.0, 0.0, 0.0), flip=True)
    # +Y and -Y faces
    add_face(xs, zs, lambda x, z: (x, hy, z), (0.0, 1.0, 0.0), flip=True)
    add_face(xs, zs, lambda x, z: (x, -hy, z), (0.0, -1.0, 0.0), flip=False)
    # +Z and -Z faces
    add_face(xs, ys, lambda x, y: (x, y, hz), (0.0, 0.0, 1.0), flip=False)
    add_face(xs, ys, lambda x, y: (x, y, -hz), (0.0, 0.0, -1.0), flip=True)

    pts_np = np.asarray(pts, dtype=np.float64)
    tris_np = np.asarray(tris, dtype=np.int32)
    normals = compute_vertex_normals(pts_np, tris_np)

    mesh = UsdGeom.Mesh.Define(stage, prim_path)
    mesh.AddTranslateOp().Set(Gf.Vec3d(float(pos[0]), float(pos[1]), float(pos[2])))
    usd_pts = [Gf.Vec3f(float(p[0]), float(p[1]), float(p[2])) for p in pts_np]
    usd_nrm = [Gf.Vec3f(float(n[0]), float(n[1]), float(n[2])) for n in normals]
    mesh.CreatePointsAttr(usd_pts)
    mesh.CreateFaceVertexCountsAttr([3] * len(tris_np))
    mesh.CreateFaceVertexIndicesAttr(tris_np.reshape(-1).tolist())
    mesh.CreateNormalsAttr(usd_nrm)
    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
    mesh.CreateDoubleSidedAttr(True)
    mesh.CreateSubdivisionSchemeAttr('none')
    mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(usd_pts))
    UsdPhysics.CollisionAPI.Apply(mesh.GetPrim()).CreateCollisionEnabledAttr(True)
    UsdPhysics.MeshCollisionAPI.Apply(mesh.GetPrim()).CreateApproximationAttr('none')
    UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(mat)
    mesh.GetPrim().CreateAttribute('g1:role', Sdf.ValueTypeNames.String).Set(role)
    return len(tris_np)


def compose_g1_assembly(stage, prim_path, asset_id, position_xyz, yaw_deg, seed):
    """Write a parametric G1 assembly into `stage` with per-member colliders (no solid outer parent box)."""
    spec = G1_FAMILIES[asset_id]
    members, _ = build_g1_members(asset_id, seed=seed)

    root = UsdGeom.Xform.Define(stage, prim_path)
    root.AddTranslateOp().Set(Gf.Vec3d(*position_xyz))
    if abs(yaw_deg) > 1e-9:
        root.AddRotateZOp().Set(float(yaw_deg))
    root_prim = root.GetPrim()
    root_prim.CreateAttribute('asset:id', Sdf.ValueTypeNames.String).Set(asset_id)
    root_prim.CreateAttribute('asset:category', Sdf.ValueTypeNames.String).Set('g1_parametric_structure')
    root_prim.CreateAttribute('acoustic:reflectivity', Sdf.ValueTypeNames.Float).Set(float(spec.get('acoustic_reflectivity', 0.75)))

    mat = _define_g1_material(
        stage,
        '/World/Structures/G1Looks',
        'Mat_' + spec['family'],
        spec['color_rgb'],
        spec['roughness'],
        spec['metallic'],
    )

    if spec['family'] == 'underwater_cave':
        tris = _build_rocky_cave_mesh(stage, f'{prim_path}/CaveRockArch', spec['params'], seed, mat)
        root_prim.CreateAttribute('asset:memberCount', Sdf.ValueTypeNames.Int).Set(1)
        root_prim.CreateAttribute('asset:triangleCount', Sdf.ValueTypeNames.Int).Set(int(tris))
        return 1

    if spec['family'] == 'dam_sluice':
        total_tris = 0
        root_prim.CreateAttribute('asset:memberCount', Sdf.ValueTypeNames.Int).Set(len(members))
        for idx, item in enumerate(members):
            m_path = f"{prim_path}/{item['id']}"
            pos = item['pose']['position_m']
            sz = item['collision']['size_m']
            total_tris += _build_relief_concrete_box_mesh(
                stage,
                m_path,
                pos,
                sz,
                seed=int(seed) + idx * 13,
                mat=mat,
                relief_m=0.030 if item['structural_role'] == 'concrete_wall' else 0.018,
                role=item['structural_role'],
            )
        root_prim.CreateAttribute('asset:triangleCount', Sdf.ValueTypeNames.Int).Set(int(total_tris))
        return len(members)

    root_prim.CreateAttribute('asset:memberCount', Sdf.ValueTypeNames.Int).Set(len(members))
    for item in members:
        m_path = f"{prim_path}/{item['id']}"
        cube = UsdGeom.Cube.Define(stage, m_path)
        cube.CreateSizeAttr(1.0)
        pos = item['pose']['position_m']
        qw, qx, qy, qz = item['pose']['orientation_wxyz']
        sx, sy, sz = item['collision']['size_m']
        cube.AddTranslateOp().Set(Gf.Vec3d(*pos))
        cube.AddOrientOp().Set(Gf.Quatf(float(qw), float(qx), float(qy), float(qz)))
        cube.AddScaleOp().Set(Gf.Vec3f(float(sx), float(sy), float(sz)))
        UsdPhysics.CollisionAPI.Apply(cube.GetPrim()).CreateCollisionEnabledAttr(True)
        UsdShade.MaterialBindingAPI.Apply(cube.GetPrim()).Bind(mat)
        cube.GetPrim().CreateAttribute('g1:role', Sdf.ValueTypeNames.String).Set(item['structural_role'])

    return len(members)
