import json
import struct
import tempfile
import unittest
from pathlib import Path

from pxr import Gf, Usd, UsdGeom, UsdPhysics, UsdShade

from underwater_scene.polyhaven_catalog import (
    ASSET_SPECS,
    build_asset_from_spec,
    build_sand_material,
)
from underwater_scene.standard_scene_polyhaven import build as build_scene, check as check_scene, new_layer


def _write_sample_gltf(asset_dir, name, with_emissive=False):
    asset_dir.mkdir(parents=True, exist_ok=True)
    # Two nodes: part_a (cube-ish triangle at y in [1,2]) and part_b (at x=5)
    binary = struct.pack(
        '<9f6f3H9f6f3H',
        0, 1, 0, 1, 1, 0, 0, 2, 0, 0, 0, 1, 0, 0, 1, 0, 1, 2,
        5, 1, 0, 6, 1, 0, 5, 2, 0, 0, 0, 1, 0, 0, 1, 0, 1, 2,
    )
    (asset_dir / (name + '.bin')).write_bytes(binary)
    (asset_dir / 'tex.jpg').write_bytes(b'placeholder')
    material = {
        'pbrMetallicRoughness': {
            'baseColorTexture': {'index': 0},
            'metallicRoughnessTexture': {'index': 0},
            'metallicFactor': 0.0,
        },
        'normalTexture': {'index': 0},
    }
    doc = {
        'asset': {'version': '2.0'},
        'buffers': [{'uri': name + '.bin', 'byteLength': len(binary)}],
        'bufferViews': [
            {'buffer': 0, 'byteOffset': 0, 'byteLength': 36},
            {'buffer': 0, 'byteOffset': 36, 'byteLength': 24},
            {'buffer': 0, 'byteOffset': 60, 'byteLength': 6},
            {'buffer': 0, 'byteOffset': 66, 'byteLength': 36},
            {'buffer': 0, 'byteOffset': 102, 'byteLength': 24},
            {'buffer': 0, 'byteOffset': 126, 'byteLength': 6},
        ],
        'accessors': [
            {'bufferView': 0, 'count': 3, 'componentType': 5126, 'type': 'VEC3'},
            {'bufferView': 1, 'count': 3, 'componentType': 5126, 'type': 'VEC2'},
            {'bufferView': 2, 'count': 3, 'componentType': 5123, 'type': 'SCALAR'},
            {'bufferView': 3, 'count': 3, 'componentType': 5126, 'type': 'VEC3'},
            {'bufferView': 4, 'count': 3, 'componentType': 5126, 'type': 'VEC2'},
            {'bufferView': 5, 'count': 3, 'componentType': 5123, 'type': 'SCALAR'},
        ],
        'images': [{'uri': 'tex.jpg'}],
        'textures': [{'source': 0}],
        'materials': [material],
        'meshes': [
            {'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}, 'indices': 2, 'material': 0}]},
            {'primitives': [{'attributes': {'POSITION': 3, 'TEXCOORD_0': 4}, 'indices': 5, 'material': 0}]},
        ],
        'nodes': [
            {'name': 'part_a', 'mesh': 0},
            {'name': 'part_b', 'mesh': 1},
        ],
        'scenes': [{'nodes': [0, 1]}],
        'scene': 0,
    }
    if with_emissive:
        doc['extensionsUsed'] = ['KHR_materials_emissive_strength']
        material['emissiveTexture'] = {'index': 0}
        material['emissiveFactor'] = [1.0, 1.0, 1.0]
        material['extensions'] = {'KHR_materials_emissive_strength': {'emissiveStrength': 2.0}}
    (asset_dir / (name + '_2k.gltf')).write_text(json.dumps(doc))


class PolyhavenAssetPackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_part_extraction_grounding_and_collider(self):
        src = self.root / 'src'
        _write_sample_gltf(src / 'multi', 'multi')
        spec = {
            'id': 'only_part_a',
            'source_asset': 'multi',
            'nodes': ['part_a'],
            'scale': 0.5,
            'rotate_xyz_deg': (0.0, 0.0, 0.0),
            'collider': 'box',
            'category': 'prop',
            'placement_rule': 'seabed_grounded',
            'tags_zh': ['测试'],
            'tags_en': ['test'],
        }
        entry = build_asset_from_spec(spec, self.root / 'pack', src)
        self.assertEqual(entry['mesh_primitives'], 1)
        self.assertAlmostEqual(entry['bounds_m'][0][2], 0.0, places=5)
        self.assertAlmostEqual(entry['size_m'][0], 0.5, places=5)
        stage = Usd.Stage.Open(entry['usd_path'])
        coll = stage.GetPrimAtPath('/Asset/Collision')
        self.assertTrue(coll.HasAPI(UsdPhysics.CollisionAPI))
        self.assertTrue(UsdPhysics.CollisionAPI(coll).GetCollisionEnabledAttr().Get())

    def test_emissive_material_supported(self):
        src = self.root / 'src'
        _write_sample_gltf(src / 'buoy', 'buoy', with_emissive=True)
        spec = {
            'id': 'buoy_test',
            'source_asset': 'buoy',
            'nodes': None,
            'scale': 1.0,
            'rotate_xyz_deg': (0.0, 0.0, 0.0),
            'collider': 'cylinder',
            'category': 'marine_structure',
            'placement_rule': 'buoyant_or_moored',
            'tags_zh': ['浮标'],
            'tags_en': ['buoy'],
        }
        entry = build_asset_from_spec(spec, self.root / 'pack', src)
        stage = Usd.Stage.Open(entry['usd_path'])
        shader = UsdShade.Shader(stage.GetPrimAtPath('/Asset/Looks/Material_0/Shader'))
        self.assertTrue(shader.GetInput('emissiveColor').HasConnectedSource())

    def test_sand_material_relative_textures(self):
        src = self.root / 'src'
        sand = src / 'coast_sand_03'
        sand.mkdir(parents=True)
        for fname in ('coast_sand_03_diff_2k.jpg', 'coast_sand_03_rough_2k.jpg', 'coast_sand_03_nor_gl_2k.jpg'):
            (sand / fname).write_bytes(b'placeholder')
        info = build_sand_material(self.root / 'pack', src)
        self.assertEqual(len(info['texture_dependencies']), 3)
        stage = Usd.Stage.Open(info['usd_path'])
        tex = UsdShade.Shader(stage.GetPrimAtPath('/SeabedSandMaterial/BaseColor'))
        self.assertFalse(Path(tex.GetInput('file').Get().path).is_absolute())

    def test_standard_scene_polyhaven_rejects_overlap_and_disabled_collider(self):
        # Build a synthetic mini pack matching all required IDs
        src = self.root / 'src'
        pack_dir = self.root / 'pack'
        _write_sample_gltf(src / 'dummy', 'dummy')
        sand = src / 'coast_sand_03'
        sand.mkdir(parents=True)
        for fname in ('coast_sand_03_diff_2k.jpg', 'coast_sand_03_rough_2k.jpg', 'coast_sand_03_nor_gl_2k.jpg'):
            (sand / fname).write_bytes(b'placeholder')
        assets = []
        for spec in ASSET_SPECS:
            mini_spec = dict(spec)
            mini_spec['source_asset'] = 'dummy'
            mini_spec['nodes'] = ['part_a']
            mini_spec['scale'] = 0.2
            assets.append(build_asset_from_spec(mini_spec, pack_dir, src))
        sand_info = build_sand_material(pack_dir, src)
        (pack_dir / 'catalog.json').write_text(json.dumps({
            'version': 'test', 'status': 'cpu_pack_verified', 'assets': assets, 'materials': [sand_info],
        }))

        robot = new_layer(self.root / 'robot.usda')
        UsdGeom.Xform.Define(robot, '/World/base_link')
        robot.GetRootLayer().Save()

        scene = build_scene(self.root / 'scene', self.root / 'robot.usda', pack_dir)
        report = check_scene(scene)
        self.assertEqual(report['cpu_composition'], 'passed')
        self.assertEqual(report['non_overlap_check'], 'passed')

        # Negative test: disabling a collider must fail check
        stage = Usd.Stage.Open(str(scene))
        UsdPhysics.CollisionAPI(stage.GetPrimAtPath('/World/Structures/Barrel01/Collision')).GetCollisionEnabledAttr().Set(False)
        stage.GetRootLayer().Save()
        with self.assertRaisesRegex(ValueError, 'disabled collider'):
            check_scene(scene)


if __name__ == '__main__':
    unittest.main()
