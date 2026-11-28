"""Export any generated underwater USD scene into a 100% self-contained, relative-path portable bundle."""

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path

from pxr import Sdf, Usd, UsdUtils


VERSION = 'portable-usd-bundle-0.1.0'


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def export_portable_bundle(scene_usd, output_dir):
    """Collect a USD scene + all transitive USD layers and textures into a self-contained directory."""
    scene_usd = Path(scene_usd).resolve()
    output_dir = Path(output_dir).resolve()
    if not scene_usd.is_file():
        raise FileNotFoundError(f'Scene USD not found: {scene_usd}')
    if output_dir.exists():
        raise FileExistsError(f'Output directory already exists; choose a new path: {output_dir}')

    layers, assets, unresolved = UsdUtils.ComputeAllDependencies(str(scene_usd))
    real_unresolved = [u for u in unresolved if u != 'OmniPBR.mdl']
    if real_unresolved:
        raise ValueError(f'Source scene has unresolved dependencies: {real_unresolved}')

    output_dir.mkdir(parents=True, exist_ok=False)
    assets_dir = output_dir / 'assets'
    textures_dir = output_dir / 'textures'
    assets_dir.mkdir()
    textures_dir.mkdir()

    # Map every source file -> destination path inside output_dir
    src_to_dst = {}
    used_names = {'root': set(), 'assets': set(), 'textures': set()}

    def alloc_name(bucket, base_dir, src_path):
        name = src_path.name
        stem, suffix = src_path.stem, src_path.suffix
        idx = 1
        while name in used_names[bucket]:
            name = f'{stem}_{idx}{suffix}'
            idx += 1
        used_names[bucket].add(name)
        return base_dir / name

    # Place root scene and its sibling sublayers at bundle root; other USD files in assets/; textures in textures/
    scene_dir = scene_usd.parent
    for layer in layers:
        src = Path(layer.realPath).resolve()
        if src in src_to_dst:
            continue
        if src.parent == scene_dir:
            src_to_dst[src] = alloc_name('root', output_dir, src)
        else:
            src_to_dst[src] = alloc_name('assets', assets_dir, src)

    for dep in assets:
        src = Path(dep).resolve()
        if src in src_to_dst or not src.is_file():
            continue
        if src.suffix.lower() in {'.usd', '.usda', '.usdc', '.usdz'}:
            src_to_dst[src] = alloc_name('assets', assets_dir, src)
        else:
            src_to_dst[src] = alloc_name('textures', textures_dir, src)

    # Copy all files first
    for src, dst in src_to_dst.items():
        shutil.copy2(src, dst)

    # Rewrite asset & sublayer paths inside every copied USD layer to clean relative paths
    for layer in layers:
        src_layer_path = Path(layer.realPath).resolve()
        dst_layer_path = src_to_dst[src_layer_path]
        sdf_layer = Sdf.Layer.FindOrOpen(str(dst_layer_path))
        if not sdf_layer:
            raise RuntimeError(f'Cannot reopen copied USD layer: {dst_layer_path}')

        def rewrite(asset_path):
            if not asset_path or asset_path == 'OmniPBR.mdl':
                return asset_path
            candidate = Path(asset_path)
            resolved = candidate.resolve() if candidate.is_absolute() else (src_layer_path.parent / candidate).resolve()
            if resolved in src_to_dst:
                return os.path.relpath(src_to_dst[resolved], dst_layer_path.parent)
            return asset_path

        UsdUtils.ModifyAssetPaths(sdf_layer, rewrite)
        sdf_layer.Save()

    # Copy optional scene metadata JSONs if present alongside the scene
    for meta_name in ('scene_spec.json', 'layout_solution.json', 'verification.json', 'layout_preview.png'):
        meta_src = scene_dir / meta_name
        if meta_src.is_file() and not (output_dir / meta_name).exists():
            shutil.copy2(meta_src, output_dir / meta_name)

    # Verify the exported bundle has ZERO unresolved dependencies (except known runtime OmniPBR.mdl if robot included)
    bundle_entry = src_to_dst[scene_usd]
    v_layers, v_assets, v_missing = UsdUtils.ComputeAllDependencies(str(bundle_entry))
    unexpected = [m for m in v_missing if m != 'OmniPBR.mdl']
    if unexpected:
        raise RuntimeError(f'Exported portable bundle has unresolved dependencies: {unexpected}')

    # Verify all dependencies stay strictly inside output_dir
    for lyr in v_layers:
        if not Path(lyr.realPath).resolve().is_relative_to(output_dir):
            raise RuntimeError(f'Layer escapes portable bundle: {lyr.realPath}')
    for dep in v_assets:
        if not Path(dep).resolve().is_relative_to(output_dir):
            raise RuntimeError(f'Asset escapes portable bundle: {dep}')

    # Confirm stage opens cleanly with zero composition errors
    stage = Usd.Stage.Open(str(bundle_entry))
    if not stage:
        raise RuntimeError('Cannot open exported portable bundle stage')
    for prim in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()):
        if prim.GetPrimIndex().localErrors:
            raise RuntimeError(f'Composition error in portable bundle: {prim.GetPath()}')

    manifest = {
        'version': VERSION,
        'entry_usd': bundle_entry.name,
        'source_scene': str(scene_usd),
        'layer_count': len(v_layers),
        'asset_count': len(v_assets),
        'known_runtime_mdl_gaps': sorted(set(m for m in v_missing if m == 'OmniPBR.mdl')),
        'files': {
            str(p.relative_to(output_dir)): {
                'bytes': p.stat().st_size,
                'sha256': sha256_file(p),
            }
            for p in sorted(output_dir.rglob('*')) if p.is_file()
        },
        'status': 'portable_bundle_verified',
    }
    (output_dir / 'manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene', type=Path, required=True,
                        help='Path to environment_only.usda or scene_standard.usda')
    parser.add_argument('--output', type=Path, required=True,
                        help='New output directory for the self-contained portable bundle')
    args = parser.parse_args()

    manifest = export_portable_bundle(args.scene, args.output)
    print(json.dumps({
        'status': manifest['status'],
        'entry_usd': manifest['entry_usd'],
        'layer_count': manifest['layer_count'],
        'asset_count': manifest['asset_count'],
        'total_files': len(manifest['files']),
        'known_runtime_mdl_gaps': manifest['known_runtime_mdl_gaps'],
        'output': str(args.output.resolve()),
    }, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
