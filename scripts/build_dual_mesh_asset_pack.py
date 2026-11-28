"""Build a dual-mesh (high-res Optical Visual + decimated Acoustic Mesh) Poly Haven asset pack."""

import argparse
import json
from pathlib import Path

from pxr import Usd

from underwater_scene.acoustic_mesh import collect_visual_triangles, decimate_mesh_voxel, write_acoustic_mesh
from underwater_scene.polyhaven_catalog import DEFAULT_SOURCE_ROOT, build_asset_pack, digest


ASSET_REFLECTIVITY = {
    'rock_outcrop_coastal': 0.78,
    'pipe_straight_long': 0.92,
    'pipe_straight_short': 0.92,
    'pipe_elbow': 0.92,
    'pipe_valve': 0.92,
    'wooden_barrel_intact': 0.48,
    'wooden_barrel_weathered': 0.46,
    'wooden_crate': 0.48,
    'plastic_crate': 0.52,
    'bleach_bottle': 0.50,
    'lifebuoy': 0.45,
    'treasure_chest': 0.62,
    'ocean_buoy': 0.90,
}


def build_dual_mesh_pack(output_root, source_root=DEFAULT_SOURCE_ROOT, target_acoustic_tris=10000):
    catalog = build_asset_pack(output_root, source_root=source_root)
    output_root = Path(output_root).resolve()

    for item in catalog['assets']:
        aid = item['id']
        refl = ASSET_REFLECTIVITY.get(aid, 0.65)
        usd_path = Path(item['usd_path'])
        stage = Usd.Stage.Open(str(usd_path))
        pts, tris = collect_visual_triangles(stage, '/Asset/Visual')
        vis_tris = len(tris)
        a_pts, a_tris = decimate_mesh_voxel(pts, tris, target_triangles=target_acoustic_tris, max_triangles=15000)
        acoustic_tris = write_acoustic_mesh(stage, a_pts, a_tris, reflectivity=refl)
        stage.GetRootLayer().Save()

        item['acoustic_reflectivity'] = refl
        item['visual_triangles'] = vis_tris
        item['acoustic_triangles'] = acoustic_tris
        item['acoustic_reduction_ratio'] = round(vis_tris / max(1, acoustic_tris), 2)
        item['sha256'] = digest(usd_path)

    catalog['version'] = 'polyhaven-dual-mesh-pack-0.4.0'
    catalog['acoustic_dual_mesh'] = True
    (output_root / 'catalog.json').write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + '\n')
    return catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New output directory for dual-mesh asset pack')
    parser.add_argument('--source-root', type=Path, default=DEFAULT_SOURCE_ROOT)
    parser.add_argument('--target-acoustic-tris', type=int, default=10000)
    args = parser.parse_args()

    catalog = build_dual_mesh_pack(args.output, args.source_root, args.target_acoustic_tris)
    print(json.dumps({
        'status': catalog['status'],
        'version': catalog['version'],
        'acoustic_dual_mesh': True,
        'assets': [
            {
                'id': a['id'],
                'visual_tris': a['visual_triangles'],
                'acoustic_tris': a['acoustic_triangles'],
                'reduction_x': a['acoustic_reduction_ratio'],
                'reflectivity': a['acoustic_reflectivity'],
            }
            for a in catalog['assets']
        ],
    }, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
