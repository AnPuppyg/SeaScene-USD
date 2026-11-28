"""CLI entry point to build the normalized Poly Haven underwater USD asset pack."""

import argparse
import json
from pathlib import Path

from underwater_scene.polyhaven_catalog import DEFAULT_SOURCE_ROOT, build_asset_pack


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New output directory for the USD asset pack')
    parser.add_argument('--source-root', type=Path, default=DEFAULT_SOURCE_ROOT)
    args = parser.parse_args()
    catalog = build_asset_pack(args.output, args.source_root)
    summary = {
        'status': catalog['status'],
        'version': catalog['version'],
        'output': str(args.output.resolve()),
        'asset_count': len(catalog['assets']),
        'material_count': len(catalog['materials']),
        'source_unchanged': catalog['source_unchanged'],
        'assets': [
            {
                'id': item['id'],
                'size_m': [round(v, 3) for v in item['size_m']],
                'triangles': item['triangles'],
                'collider_type': item['collider_type'],
            }
            for item in catalog['assets']
        ],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
