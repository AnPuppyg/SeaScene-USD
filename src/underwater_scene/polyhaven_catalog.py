"""Build normalized, physics-ready USD asset packs and semantic catalogs from Poly Haven glTF 2.0 sources."""

import hashlib
import json
import math
import os
import struct
from pathlib import Path
from urllib.parse import unquote, urlsplit

from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdPhysics, UsdShade, UsdUtils


VERSION = 'polyhaven-asset-pack-0.3.0'
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE_ROOT = ROOT / 'assets/external/polyhaven-underwater-20261126-v2'

# Declarative asset pack recipes: each entry extracts one clean, reusable USD asset
# with bottom-centered pivot (0, 0, z_min=0), Z-up meters, and a low-poly collider.
ASSET_SPECS = (
    {
        'id': 'rock_outcrop_coastal',
        'source_asset': 'coast_rocks_03',
        'nodes': None,
        'scale': 0.14,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'box',
        'category': 'terrain_feature',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['礁石', '岩石', '岩块', '海底岩石', '障碍物'],
        'tags_en': ['rock', 'boulder', 'reef', 'outcrop', 'obstacle'],
    },
    {
        'id': 'pipe_straight_long',
        'source_asset': 'modular_industrial_pipes_01',
        'nodes': ['modular_industrial_pipes_01_pipe02'],
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 90.0, 0.0),
        'collider': 'box',
        'category': 'industrial_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['管道', '直管', '工业管道', '海底管线'],
        'tags_en': ['pipe', 'pipeline', 'straight_pipe', 'industrial'],
    },
    {
        'id': 'pipe_straight_short',
        'source_asset': 'modular_industrial_pipes_01',
        'nodes': ['modular_industrial_pipes_01_pipe01'],
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 90.0, 0.0),
        'collider': 'box',
        'category': 'industrial_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['短管', '管道', '直管', '工业管道'],
        'tags_en': ['short_pipe', 'pipe', 'pipeline', 'industrial'],
    },
    {
        'id': 'pipe_elbow',
        'source_asset': 'modular_industrial_pipes_01',
        'nodes': ['modular_industrial_pipes_01_pipe03'],
        'scale': 1.0,
        'rotate_xyz_deg': (90.0, 0.0, 0.0),
        'collider': 'box',
        'category': 'industrial_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['弯管', '管件', '管道', '工业管道'],
        'tags_en': ['pipe_elbow', 'curved_pipe', 'pipe', 'industrial'],
    },
    {
        'id': 'pipe_valve',
        'source_asset': 'modular_industrial_pipes_01',
        'nodes': ['modular_industrial_pipes_01_pipe08'],
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'box',
        'category': 'industrial_structure',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['阀门', '管阀', '工业管件'],
        'tags_en': ['valve', 'pipe_valve', 'industrial'],
    },
    {
        'id': 'wooden_barrel_intact',
        'source_asset': 'wooden_barrels_01',
        'nodes': ['wooden_barrels_01_barrel01'],
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'cylinder',
        'category': 'container_prop',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['木桶', '圆桶', '沉船杂物', '容器'],
        'tags_en': ['barrel', 'wooden_barrel', 'cask', 'prop'],
    },
    {
        'id': 'wooden_barrel_weathered',
        'source_asset': 'wooden_barrels_01',
        'nodes': ['wooden_barrels_01_barrel02'],
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'cylinder',
        'category': 'container_prop',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['旧木桶', '木桶', '沉船杂物'],
        'tags_en': ['weathered_barrel', 'wooden_barrel', 'prop'],
    },
    {
        'id': 'wooden_crate',
        'source_asset': 'wooden_crate_02',
        'nodes': None,
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'box',
        'category': 'container_prop',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['木箱', '货箱', '沉底箱子'],
        'tags_en': ['wooden_crate', 'crate', 'box', 'cargo'],
    },
    {
        'id': 'plastic_crate',
        'source_asset': 'plastic_crate_01',
        'nodes': None,
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'box',
        'category': 'target_object',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['塑料箱', '周转箱', '目标物', '海洋垃圾'],
        'tags_en': ['plastic_crate', 'crate', 'target', 'debris'],
    },
    {
        'id': 'bleach_bottle',
        'source_asset': 'bleach_bottle',
        'nodes': None,
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'box',
        'category': 'target_object',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['塑料瓶', '漂白剂瓶', '小型目标', '水下垃圾'],
        'tags_en': ['bottle', 'bleach_bottle', 'target', 'debris'],
    },
    {
        'id': 'lifebuoy',
        'source_asset': 'lifebuoy',
        'nodes': None,
        'scale': 1.0,
        'rotate_xyz_deg': (90.0, 0.0, 0.0),
        'collider': 'box',
        'category': 'marine_prop',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['救生圈', '沉底救生圈', '搜救目标'],
        'tags_en': ['lifebuoy', 'life_ring', 'rescue_target', 'marine'],
    },
    {
        'id': 'treasure_chest',
        'source_asset': 'treasure_chest',
        'nodes': None,
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'box',
        'category': 'container_prop',
        'placement_rule': 'seabed_grounded',
        'tags_zh': ['宝箱', '沉船箱', '箱子', '考古目标'],
        'tags_en': ['treasure_chest', 'chest', 'wreck_prop', 'archaeology'],
    },
    {
        'id': 'ocean_buoy',
        'source_asset': 'ocean_buoy',
        'nodes': None,
        'scale': 1.0,
        'rotate_xyz_deg': (0.0, 0.0, 0.0),
        'collider': 'cylinder',
        'category': 'marine_structure',
        'placement_rule': 'buoyant_or_moored',
        'tags_zh': ['浮标', '海洋浮标', '航标', '水下结构'],
        'tags_en': ['ocean_buoy', 'buoy', 'beacon', 'marine_structure'],
    },
)


def digest(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def local_file(root, uri):
    parsed = urlsplit(uri)
    relative = Path(unquote(parsed.path))
    if (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or '\\' in uri
            or relative.is_absolute() or '..' in relative.parts):
        raise ValueError('Only local asset-relative URIs supported')
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError('Missing or escaping asset dependency: ' + str(uri))
    return path


def accessor_values(document, binary, accessor_index):
    accessor = document['accessors'][accessor_index]
    if 'sparse' in accessor or accessor.get('normalized'):
        raise ValueError('Sparse/normalized accessors unsupported')
    view = document['bufferViews'][accessor['bufferView']]
    if view.get('buffer', 0) != 0:
        raise ValueError('Only single-buffer assets supported')
    component_format, component_size, component_count = {
        (5121, 'SCALAR'): ('B', 1, 1), (5123, 'SCALAR'): ('H', 2, 1),
        (5125, 'SCALAR'): ('I', 4, 1), (5126, 'VEC2'): ('f', 4, 2),
        (5126, 'VEC3'): ('f', 4, 3),
    }[(accessor['componentType'], accessor['type'])]
    stride = view.get('byteStride', component_size * component_count)
    start = view.get('byteOffset', 0) + accessor.get('byteOffset', 0)
    end = start + (accessor['count'] - 1) * stride + component_size * component_count
    if (accessor['count'] <= 0 or stride < component_size * component_count or start < 0
            or end > view.get('byteOffset', 0) + view['byteLength'] or end > len(binary)):
        raise ValueError('Invalid accessor byte bounds')
    values = []
    for index in range(accessor['count']):
        offset = start + index * stride
        data = struct.unpack_from('<' + component_format * component_count, binary, offset)
        values.append(data[0] if component_count == 1 else data)
    return values


def matrix_for_node(node):
    if 'matrix' in node:
        if any(key in node for key in ('translation', 'rotation', 'scale')):
            raise ValueError('Matrix and TRS cannot coexist')
        values = node['matrix']
        return Gf.Matrix4d(*[values[index:index + 4] for index in range(0, 16, 4)])
    translation = Gf.Vec3d(*(node.get('translation') or (0, 0, 0)))
    scale = Gf.Vec3d(*(node.get('scale') or (1, 1, 1)))
    rotation = node.get('rotation') or (0, 0, 0, 1)
    quaternion = Gf.Quatd(rotation[3], Gf.Vec3d(rotation[0], rotation[1], rotation[2]))
    return (Gf.Matrix4d().SetScale(scale)
            * Gf.Matrix4d().SetRotate(Gf.Rotation(quaternion))
            * Gf.Matrix4d().SetTranslate(translation))


def _bind_material(stage, root_path, document, material_index, source_path):
    source = document.get('materials', [])[material_index] if material_index is not None else {}
    unsupported_ext = set(source.get('extensions', {})) - {'KHR_materials_emissive_strength'}
    if (unsupported_ext or source.get('alphaMode', 'OPAQUE') != 'OPAQUE'
            or source.get('occlusionTexture')):
        raise ValueError('Unsupported material feature: ' + str(unsupported_ext or source.get('alphaMode')))
    name = 'Material_' + str(material_index if material_index is not None else 'Default')
    UsdGeom.Scope.Define(stage, root_path + '/Looks')
    material_prim = UsdShade.Material.Define(stage, root_path + '/Looks/' + name)
    shader = UsdShade.Shader.Define(stage, root_path + '/Looks/' + name + '/Shader')
    shader.CreateIdAttr('UsdPreviewSurface')
    pbr = source.get('pbrMetallicRoughness', {})
    color = pbr.get('baseColorFactor', [1, 1, 1, 1])
    shader.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color[:3]))
    shader.CreateInput('roughness', Sdf.ValueTypeNames.Float).Set(float(pbr.get('roughnessFactor', 1)))
    shader.CreateInput('metallic', Sdf.ValueTypeNames.Float).Set(float(pbr.get('metallicFactor', 1)))
    shader.CreateOutput('surface', Sdf.ValueTypeNames.Token)
    material_prim.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), 'surface')
    reader = UsdShade.Shader.Define(stage, root_path + '/Looks/' + name + '/UV')
    reader.CreateIdAttr('UsdPrimvarReader_float2')
    reader.CreateInput('varname', Sdf.ValueTypeNames.Token).Set('st')
    reader.CreateOutput('result', Sdf.ValueTypeNames.Float2)

    def texture(info, texture_name, color_space, scale, bias=(0, 0, 0, 0)):
        if info.get('texCoord', 0) != 0 or info.get('extensions'):
            raise ValueError('Only untransformed TEXCOORD_0 supported')
        data = document['textures'][info['index']]
        filename = local_file(source_path.parent, document['images'][data['source']]['uri'])
        relative = os.path.relpath(filename, Path(stage.GetRootLayer().realPath).parent)
        tex = UsdShade.Shader.Define(stage, root_path + '/Looks/' + name + '/' + texture_name)
        tex.CreateIdAttr('UsdUVTexture')
        tex.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(relative))
        tex.CreateInput('sourceColorSpace', Sdf.ValueTypeNames.Token).Set(color_space)
        tex.CreateInput('st', Sdf.ValueTypeNames.Float2).ConnectToSource(reader.ConnectableAPI(), 'result')
        tex.CreateInput('scale', Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(*scale))
        tex.CreateInput('bias', Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(*bias))
        sampler = document.get('samplers', [])[data['sampler']] if 'sampler' in data else {}
        for suffix, key in (('S', 'wrapS'), ('T', 'wrapT')):
            tex.CreateInput('wrap' + suffix, Sdf.ValueTypeNames.Token).Set(
                {10497: 'repeat', 33071: 'clamp', 33648: 'mirror'}[sampler.get(key, 10497)])
        for channel in ('r', 'g', 'b'):
            tex.CreateOutput(channel, Sdf.ValueTypeNames.Float)
        tex.CreateOutput('rgb', Sdf.ValueTypeNames.Float3)
        return tex

    if 'baseColorTexture' in pbr:
        tex = texture(pbr['baseColorTexture'], 'BaseColor', 'sRGB', color)
        shader.GetInput('diffuseColor').ConnectToSource(tex.ConnectableAPI(), 'rgb')
    if 'metallicRoughnessTexture' in pbr:
        tex = texture(pbr['metallicRoughnessTexture'], 'MetalRough', 'raw',
                      (1, pbr.get('roughnessFactor', 1), pbr.get('metallicFactor', 1), 1))
        shader.GetInput('roughness').ConnectToSource(tex.ConnectableAPI(), 'g')
        shader.GetInput('metallic').ConnectToSource(tex.ConnectableAPI(), 'b')
    if 'normalTexture' in source:
        normal_scale = float(source['normalTexture'].get('scale', 1))
        tex = texture(source['normalTexture'], 'Normal', 'raw',
                      (2 * normal_scale, 2 * normal_scale, 2, 1), (-normal_scale, -normal_scale, -1, 0))
        shader.CreateInput('normal', Sdf.ValueTypeNames.Normal3f).ConnectToSource(tex.ConnectableAPI(), 'rgb')
    if 'emissiveTexture' in source:
        emissive_factor = source.get('emissiveFactor', [1.0, 1.0, 1.0])
        strength = float(source.get('extensions', {}).get('KHR_materials_emissive_strength', {}).get('emissiveStrength', 1.0))
        emissive_scale = (
            float(emissive_factor[0]) * strength,
            float(emissive_factor[1]) * strength,
            float(emissive_factor[2]) * strength,
            1.0,
        )
        tex = texture(source['emissiveTexture'], 'Emissive', 'sRGB', emissive_scale)
        shader.CreateInput('emissiveColor', Sdf.ValueTypeNames.Color3f).ConnectToSource(tex.ConnectableAPI(), 'rgb')
    return material_prim


def build_asset_from_spec(spec, output_root, source_root=DEFAULT_SOURCE_ROOT):
    asset_id = spec['id']
    source_asset = spec['source_asset']
    selected_nodes = set(spec['nodes']) if spec.get('nodes') else None
    scale = float(spec.get('scale', 1.0))
    rotate_xyz = tuple(float(v) for v in spec.get('rotate_xyz_deg', (0.0, 0.0, 0.0)))
    collider_type = spec.get('collider', 'box')

    source = Path(source_root) / source_asset / (source_asset + '_2k.gltf')
    document = json.loads(source.read_text())
    supported_extensions = {'KHR_materials_emissive_strength'}
    if (document['asset']['version'] != '2.0'
            or (set(document.get('extensionsUsed', [])) - supported_extensions)
            or (set(document.get('extensionsRequired', [])) - supported_extensions)
            or document.get('skins') or document.get('animations')):
        raise ValueError('Unsupported glTF extension/animation in ' + source_asset)
    if len(document['buffers']) != 1:
        raise ValueError('Only single-buffer assets supported')
    binary = local_file(source.parent, document['buffers'][0]['uri']).read_bytes()
    if len(binary) != document['buffers'][0]['byteLength']:
        raise ValueError('Buffer length mismatch')

    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    destination = output_root / (asset_id + '.usdc')
    if destination.exists():
        raise FileExistsError(destination)

    stage = Usd.Stage.CreateNew(str(destination))
    root_xform = UsdGeom.Xform.Define(stage, '/Asset')
    stage.SetDefaultPrim(root_xform.GetPrim())
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    UsdGeom.SetStageUpAxis(stage, 'Z')

    root_prim = root_xform.GetPrim()
    root_prim.CreateAttribute('asset:id', Sdf.ValueTypeNames.String).Set(asset_id)
    root_prim.CreateAttribute('asset:source', Sdf.ValueTypeNames.String).Set('Poly Haven ' + source_asset)
    root_prim.CreateAttribute('asset:license', Sdf.ValueTypeNames.String).Set('CC0-1.0')
    root_prim.CreateAttribute('asset:category', Sdf.ValueTypeNames.String).Set(spec['category'])
    root_prim.CreateAttribute('asset:placementRule', Sdf.ValueTypeNames.String).Set(spec['placement_rule'])
    root_prim.CreateAttribute('asset:collisionStatus', Sdf.ValueTypeNames.String).Set('conservative_lowpoly_ready')

    visual_root = UsdGeom.Xform.Define(stage, '/Asset/Visual')
    # Place user-specified orientation/scale/centering transform on /Asset/Visual,
    # and Y-up -> Z-up (+90 deg around X) on /Asset/Visual/ImportRoot.
    import_root = UsdGeom.Xform.Define(stage, '/Asset/Visual/ImportRoot')
    import_root.AddRotateXOp().Set(90.0)

    material_cache = {}
    visited = set()
    matched_nodes = set()
    mesh_count, triangle_count = 0, 0

    def visit(node_index, parent, ancestor_selected):
        nonlocal mesh_count, triangle_count
        if node_index in visited:
            raise ValueError('Repeated/cyclic scene node')
        visited.add(node_index)
        node = document['nodes'][node_index]
        if 'skin' in node or 'weights' in node:
            raise ValueError('Skinned/morphed nodes unsupported')
        node_name = node.get('name', 'Mesh')
        is_selected = ancestor_selected or (selected_nodes is None) or (node_name in selected_nodes)
        if selected_nodes is not None and node_name in selected_nodes:
            matched_nodes.add(node_name)

        node_path = parent + '/Node_' + str(node_index) + '_' + Tf.MakeValidIdentifier(node_name)
        transform = matrix_for_node(node)
        if not all(math.isfinite(value) for row in transform for value in row) or transform.GetDeterminant() <= 1e-12:
            raise ValueError('Nonfinite, mirrored or singular transform unsupported')

        if is_selected:
            UsdGeom.Xform.Define(stage, node_path).AddTransformOp().Set(transform)
            mesh_data = document['meshes'][node['mesh']] if 'mesh' in node else {'primitives': []}
            for primitive_index, primitive in enumerate(mesh_data['primitives']):
                if primitive.get('mode', 4) != 4 or primitive.get('targets') or primitive.get('extensions'):
                    raise ValueError(f'Unsupported primitive mode in {source_asset}')
                attributes = primitive['attributes']
                if 'POSITION' not in attributes or set(attributes) - {'POSITION', 'NORMAL', 'TEXCOORD_0'}:
                    raise ValueError(f'Missing POSITION or unsupported attr in {source_asset}')
                positions = accessor_values(document, binary, attributes['POSITION'])
                indices = (accessor_values(document, binary, primitive['indices'])
                           if 'indices' in primitive else list(range(len(positions))))
                if len(indices) % 3 or not all(isinstance(idx, int) and 0 <= idx < len(positions) for idx in indices):
                    raise ValueError(f'Invalid mesh indices in {source_asset}')
                if not all(len(pt) == 3 and all(math.isfinite(v) for v in pt) for pt in positions):
                    raise ValueError('Invalid mesh positions')
                points = [Gf.Vec3f(*pt) for pt in positions]
                path = node_path + '/Mesh_' + str(primitive_index)
                mesh = UsdGeom.Mesh.Define(stage, path)
                mesh.CreatePointsAttr(points)
                mesh.CreateFaceVertexCountsAttr([3] * (len(indices) // 3))
                mesh.CreateFaceVertexIndicesAttr(indices)
                mesh.CreateSubdivisionSchemeAttr('none')
                mesh.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(points))
                if 'NORMAL' in attributes:
                    normals = [Gf.Vec3f(*v) for v in accessor_values(document, binary, attributes['NORMAL'])]
                    if len(normals) != len(points) or not all(math.isfinite(v) for n in normals for v in n):
                        raise ValueError('Invalid mesh normals')
                    mesh.CreateNormalsAttr(normals)
                    mesh.SetNormalsInterpolation(UsdGeom.Tokens.vertex)
                if 'TEXCOORD_0' in attributes:
                    uvs = [Gf.Vec2f(v[0], 1.0 - v[1]) for v in accessor_values(document, binary, attributes['TEXCOORD_0'])]
                    if len(uvs) != len(points) or not all(math.isfinite(v) for uv in uvs for v in uv):
                        raise ValueError('Invalid mesh UV')
                    UsdGeom.PrimvarsAPI(mesh).CreatePrimvar(
                        'st', Sdf.ValueTypeNames.TexCoord2fArray, UsdGeom.Tokens.vertex).Set(uvs)
                material_index = primitive.get('material')
                if material_index not in material_cache:
                    material_cache[material_index] = _bind_material(stage, '/Asset', document, material_index, source)
                UsdShade.MaterialBindingAPI.Apply(mesh.GetPrim()).Bind(material_cache[material_index])
                if material_index is not None:
                    source_material = document['materials'][material_index]
                    mesh.CreateDoubleSidedAttr(source_material.get('doubleSided', False))
                mesh_count += 1
                triangle_count += len(indices) // 3
            next_parent = node_path
        else:
            next_parent = parent

        for child in node.get('children', []):
            visit(child, next_parent, is_selected)

    for node_index in document['scenes'][document.get('scene', 0)].get('nodes', []):
        visit(node_index, '/Asset/Visual/ImportRoot', False)

    if selected_nodes is not None and matched_nodes != selected_nodes:
        raise ValueError(f'Missing requested nodes in {source_asset}: {sorted(selected_nodes - matched_nodes)}')
    if not mesh_count:
        raise ValueError('No mesh nodes extracted for ' + asset_id)

    # Apply orientation & scale first on /Asset/Visual, then compute bounds to center XY and ground Z=0.
    if any(abs(v) > 1e-9 for v in rotate_xyz):
        visual_root.AddRotateXYZOp().Set(Gf.Vec3f(*rotate_xyz))
    if abs(scale - 1.0) > 1e-9:
        visual_root.AddScaleOp().Set(Gf.Vec3f(scale, scale, scale))

    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render'])
    raw_bounds = cache.ComputeWorldBound(visual_root.GetPrim()).ComputeAlignedRange()
    center_x = 0.5 * (raw_bounds.GetMin()[0] + raw_bounds.GetMax()[0])
    center_y = 0.5 * (raw_bounds.GetMin()[1] + raw_bounds.GetMax()[1])
    min_z = raw_bounds.GetMin()[2]

    # Rebuild xformOpOrder on /Asset/Visual as: translate(-cx, -cy, -min_z) * rotateXYZ * scale
    visual_root.ClearXformOpOrder()
    visual_root.AddTranslateOp().Set(Gf.Vec3d(-center_x, -center_y, -min_z))
    if any(abs(v) > 1e-9 for v in rotate_xyz):
        visual_root.AddRotateXYZOp().Set(Gf.Vec3f(*rotate_xyz))
    if abs(scale - 1.0) > 1e-9:
        visual_root.AddScaleOp().Set(Gf.Vec3f(scale, scale, scale))

    cache.Clear()
    norm_bounds = cache.ComputeWorldBound(visual_root.GetPrim()).ComputeAlignedRange()
    size = norm_bounds.GetSize()
    mid = norm_bounds.GetMidpoint()

    # Create conservative low-poly collider under /Asset/Collision
    if collider_type == 'cylinder':
        radius = 0.5 * max(size[0], size[1])
        height = size[2]
        collider = UsdGeom.Cylinder.Define(stage, '/Asset/Collision')
        collider.CreateAxisAttr('Z')
        collider.CreateRadiusAttr(float(radius))
        collider.CreateHeightAttr(float(height))
        collider.AddTranslateOp().Set(Gf.Vec3d(mid[0], mid[1], mid[2]))
    else:
        collider = UsdGeom.Cube.Define(stage, '/Asset/Collision')
        collider.CreateSizeAttr(1.0)
        collider.AddTranslateOp().Set(Gf.Vec3d(mid[0], mid[1], mid[2]))
        collider.AddScaleOp().Set(Gf.Vec3f(float(size[0]), float(size[1]), float(size[2])))
    collider.CreatePurposeAttr(UsdGeom.Tokens.guide)
    UsdPhysics.CollisionAPI.Apply(collider.GetPrim()).CreateCollisionEnabledAttr(True)

    # Create acoustic proxy placeholder for future acoustic stage
    acoustic = UsdGeom.Scope.Define(stage, '/Asset/Acoustic').GetPrim()
    acoustic.CreateAttribute('acoustic:status', Sdf.ValueTypeNames.String).Set('pending_proxy')

    stage.GetRootLayer().customLayerData = {
        'asset_id': asset_id,
        'source_asset': source_asset,
        'source_nodes': ','.join(spec['nodes']) if spec.get('nodes') else 'all',
        'license': 'CC0-1.0',
        'converter': VERSION,
        'pivot': 'bottom_center_z0',
        'collider_type': collider_type,
        'axis_conversion': '(x,y,z) -> (x,-z,y)',
    }
    stage.GetRootLayer().Save()

    # Reopen and strictly verify
    reopened = Usd.Stage.Open(str(destination))
    for prim in reopened.Traverse():
        if prim.GetPrimIndex().localErrors:
            raise ValueError('Composition error in ' + asset_id)
        if prim.IsA(UsdGeom.Mesh):
            mesh = UsdGeom.Mesh(prim)
            valid, reason = UsdGeom.Mesh.ValidateTopology(
                mesh.GetFaceVertexIndicesAttr().Get(),
                mesh.GetFaceVertexCountsAttr().Get(),
                len(mesh.GetPointsAttr().Get()),
            )
            if not valid:
                raise ValueError(reason)
    coll_prim = reopened.GetPrimAtPath('/Asset/Collision')
    if not coll_prim or not coll_prim.HasAPI(UsdPhysics.CollisionAPI) or not UsdPhysics.CollisionAPI(coll_prim).GetCollisionEnabledAttr().Get():
        raise ValueError('Collider missing or disabled in ' + asset_id)

    _, dependencies, missing = UsdUtils.ComputeAllDependencies(str(destination))
    if missing:
        raise ValueError('Missing USD dependencies: ' + str(missing))

    verify_cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render', 'guide'])
    v_bounds = verify_cache.ComputeWorldBound(reopened.GetPrimAtPath('/Asset/Visual')).ComputeAlignedRange()
    c_bounds = verify_cache.ComputeWorldBound(coll_prim).ComputeAlignedRange()
    if abs(v_bounds.GetMin()[2]) > 1e-4:
        raise ValueError(f'Asset {asset_id} not grounded at Z=0: z_min={v_bounds.GetMin()[2]}')
    for axis in range(3):
        if v_bounds.GetMin()[axis] < c_bounds.GetMin()[axis] - 1e-4 or v_bounds.GetMax()[axis] > c_bounds.GetMax()[axis] + 1e-4:
            raise ValueError(f'Visual exceeds collider on axis {axis} in {asset_id}')

    return {
        'id': asset_id,
        'usd_path': str(destination.resolve()),
        'usd_relpath': destination.name,
        'source_asset': source_asset,
        'source_nodes': spec.get('nodes') or ['*'],
        'category': spec['category'],
        'placement_rule': spec['placement_rule'],
        'tags_zh': list(spec['tags_zh']),
        'tags_en': list(spec['tags_en']),
        'scale_applied': scale,
        'rotate_xyz_deg': list(rotate_xyz),
        'collider_type': collider_type,
        'bounds_m': [list(v_bounds.GetMin()), list(v_bounds.GetMax())],
        'size_m': list(v_bounds.GetSize()),
        'collider_size_m': list(c_bounds.GetSize()),
        'mesh_primitives': mesh_count,
        'triangles': triangle_count,
        'materials': len(material_cache),
        'sha256': digest(destination),
        'texture_dependencies': sorted(str(p) for p in dependencies),
        'license': 'CC0-1.0',
        'cpu_reload': 'passed',
    }


def build_sand_material(output_root, source_root=DEFAULT_SOURCE_ROOT):
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    destination = output_root / 'seabed_coast_sand_03.usda'
    if destination.exists():
        raise FileExistsError(destination)

    sand_dir = Path(source_root) / 'coast_sand_03'
    diff = sand_dir / 'coast_sand_03_diff_2k.jpg'
    rough = sand_dir / 'coast_sand_03_rough_2k.jpg'
    nor = sand_dir / 'coast_sand_03_nor_gl_2k.jpg'
    for tex_path in (diff, rough, nor):
        if not tex_path.is_file():
            raise ValueError('Missing sand texture: ' + str(tex_path))

    stage = Usd.Stage.CreateNew(str(destination))
    UsdGeom.SetStageMetersPerUnit(stage, 1)
    UsdGeom.SetStageUpAxis(stage, 'Z')
    mat = UsdShade.Material.Define(stage, '/SeabedSandMaterial')
    stage.SetDefaultPrim(mat.GetPrim())

    shader = UsdShade.Shader.Define(stage, '/SeabedSandMaterial/Shader')
    shader.CreateIdAttr('UsdPreviewSurface')
    shader.CreateInput('metallic', Sdf.ValueTypeNames.Float).Set(0.0)
    shader.CreateOutput('surface', Sdf.ValueTypeNames.Token)
    mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), 'surface')

    reader = UsdShade.Shader.Define(stage, '/SeabedSandMaterial/UV')
    reader.CreateIdAttr('UsdPrimvarReader_float2')
    reader.CreateInput('varname', Sdf.ValueTypeNames.Token).Set('st')
    reader.CreateOutput('result', Sdf.ValueTypeNames.Float2)

    def add_tex(name, tex_path, color_space, scale=(1, 1, 1, 1), bias=(0, 0, 0, 0)):
        rel = os.path.relpath(tex_path.resolve(), output_root.resolve())
        tex = UsdShade.Shader.Define(stage, '/SeabedSandMaterial/' + name)
        tex.CreateIdAttr('UsdUVTexture')
        tex.CreateInput('file', Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(rel))
        tex.CreateInput('sourceColorSpace', Sdf.ValueTypeNames.Token).Set(color_space)
        tex.CreateInput('wrapS', Sdf.ValueTypeNames.Token).Set('repeat')
        tex.CreateInput('wrapT', Sdf.ValueTypeNames.Token).Set('repeat')
        tex.CreateInput('scale', Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(*scale))
        tex.CreateInput('bias', Sdf.ValueTypeNames.Float4).Set(Gf.Vec4f(*bias))
        tex.CreateInput('st', Sdf.ValueTypeNames.Float2).ConnectToSource(reader.ConnectableAPI(), 'result')
        tex.CreateOutput('rgb', Sdf.ValueTypeNames.Float3)
        tex.CreateOutput('r', Sdf.ValueTypeNames.Float)
        return tex

    t_diff = add_tex('BaseColor', diff, 'sRGB')
    shader.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).ConnectToSource(t_diff.ConnectableAPI(), 'rgb')

    t_rough = add_tex('Roughness', rough, 'raw')
    shader.CreateInput('roughness', Sdf.ValueTypeNames.Float).ConnectToSource(t_rough.ConnectableAPI(), 'r')

    t_nor = add_tex('Normal', nor, 'raw', scale=(2, 2, 2, 1), bias=(-1, -1, -1, 0))
    shader.CreateInput('normal', Sdf.ValueTypeNames.Normal3f).ConnectToSource(t_nor.ConnectableAPI(), 'rgb')

    stage.GetRootLayer().customLayerData = {
        'material_id': 'seabed_coast_sand_03',
        'source_asset': 'coast_sand_03',
        'license': 'CC0-1.0',
        'converter': VERSION,
    }
    stage.GetRootLayer().Save()

    _, dependencies, missing = UsdUtils.ComputeAllDependencies(str(destination))
    if missing:
        raise ValueError('Missing sand material dependencies: ' + str(missing))

    return {
        'id': 'seabed_coast_sand_03',
        'usd_path': str(destination.resolve()),
        'usd_relpath': destination.name,
        'source_asset': 'coast_sand_03',
        'category': 'seabed_material',
        'tags_zh': ['沙地', '海底沙地', '细沙材质'],
        'tags_en': ['sand', 'seabed', 'coastal_sand', 'material'],
        'sha256': digest(destination),
        'texture_dependencies': sorted(str(p) for p in dependencies),
        'license': 'CC0-1.0',
    }


def build_asset_pack(output_root, source_root=DEFAULT_SOURCE_ROOT, specs=ASSET_SPECS):
    output_root = Path(output_root)
    if output_root.exists():
        raise FileExistsError(output_root)
    output_root.mkdir(parents=True, exist_ok=False)

    manifest_path = Path(source_root) / 'manifest.json'
    source_sha256 = {}
    if manifest_path.is_file():
        intake = json.loads(manifest_path.read_text())
        if intake.get('status') != 'downloaded_verified':
            raise ValueError('Source manifest is not downloaded_verified')
        used_sources = {spec['source_asset'] for spec in specs} | {'coast_sand_03'}
        for item in intake['files']:
            if Path(item['path']).parts[0] in used_sources:
                fpath = Path(source_root) / item['path']
                if digest(fpath) != item['sha256']:
                    raise ValueError('Source fingerprint mismatch: ' + str(fpath))
                source_sha256[str(fpath)] = item['sha256']

    assets = []
    for spec in specs:
        assets.append(build_asset_from_spec(spec, output_root, source_root))
    sand_material = build_sand_material(output_root, source_root)

    source_unchanged = all(digest(path) == checksum for path, checksum in source_sha256.items())
    if not source_unchanged:
        raise ValueError('Source files changed during pack build')

    catalog = {
        'version': VERSION,
        'provider': 'Poly Haven',
        'license': 'CC0-1.0',
        'units': 'meters',
        'up_axis': 'Z',
        'pivot_convention': 'bottom_center_z0',
        'assets': assets,
        'materials': [sand_material],
        'source_sha256': source_sha256,
        'source_unchanged': source_unchanged,
        'status': 'cpu_pack_verified',
    }
    (output_root / 'catalog.json').write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + '\n')
    return catalog
