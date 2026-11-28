"""Parametric G1 underwater structure assemblies (reef, jacket, culvert, suspended lines) for unified USD scenes."""

import itertools
import math
import os
import random
from pathlib import Path

from pxr import Gf, Sdf, UsdGeom, UsdPhysics, UsdShade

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
    },
}


def build_g1_members(asset_id, seed=42):
    """Return (members_list, local_obstacle_boxes_xy) reusing G1 member/panel math."""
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
        # 4 vertical corner posts are the actual 2D obstacles (hollow center is open!)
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
        # Jacket is a braced 3D structure -> block its footprint in 2D A* so ROV navigates cleanly around it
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
            # Only the two side walls block 2D motion; the center tunnel is open!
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
                # Hanging line occupies a small column along the row; center aisle stays open!
                obstacle_boxes.append((x - 0.25, y - 0.25, x + 0.25, y + 0.25))
        for i in (0, len(xs) - 1):
            parts.append(member(f'cross_{len(parts):02d}', nodes[(0, i)], nodes[(1, i)], 0.16, 'cross_rail'))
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


def compose_g1_assembly(stage, prim_path, asset_id, position_xyz, yaw_deg, seed):
    """Write a parametric G1 multi-member assembly into `stage` with per-member colliders (no solid outer box)."""
    spec = G1_FAMILIES[asset_id]
    members, _ = build_g1_members(asset_id, seed=seed)

    root = UsdGeom.Xform.Define(stage, prim_path)
    root.AddTranslateOp().Set(Gf.Vec3d(*position_xyz))
    if abs(yaw_deg) > 1e-9:
        root.AddRotateZOp().Set(float(yaw_deg))
    root_prim = root.GetPrim()
    root_prim.CreateAttribute('asset:id', Sdf.ValueTypeNames.String).Set(asset_id)
    root_prim.CreateAttribute('asset:category', Sdf.ValueTypeNames.String).Set('g1_parametric_structure')
    root_prim.CreateAttribute('asset:memberCount', Sdf.ValueTypeNames.Int).Set(len(members))

    mat = _define_g1_material(
        stage,
        '/World/Structures/G1Looks',
        'Mat_' + spec['family'],
        spec['color_rgb'],
        spec['roughness'],
        spec['metallic'],
    )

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
