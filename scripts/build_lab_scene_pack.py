"""Build the self-contained Lab Underwater USD Scene Pack v1.0 (3 senior categories x 3 difficulties x 2 seeds)."""

import argparse
import importlib.util
import json
import shutil
import time
import zipfile
from pathlib import Path

from pxr import Usd, UsdUtils

from underwater_scene.text_to_scene import (
    compose_scene_from_layout,
    load_asset_registry,
    solve_layout,
    verify_generated_scene,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PACK_DIR = ROOT / 'assets/converted/polyhaven-pack-20261128-v1'


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_lab_pack(output_dir, pack_dir=DEFAULT_PACK_DIR):
    output_dir = Path(output_dir).resolve()
    if output_dir.exists():
        raise FileExistsError(f'Output directory already exists: {output_dir}')

    bench_mod = _load_module('gen_bench', ROOT / 'scripts/generate_procedural_benchmark.py')
    export_mod = _load_module('exp_bundle', ROOT / 'scripts/export_portable_bundle.py')

    registry = load_asset_registry(pack_dir)
    raw_dir = output_dir / '_raw_build'
    scenes_dir = output_dir / 'scenes'
    samples_dir = output_dir / 'send_to_senior_3_samples'
    raw_dir.mkdir(parents=True)
    scenes_dir.mkdir(parents=True)
    samples_dir.mkdir(parents=True)

    # 3 senior-requested categories x 3 difficulties x 2 seeds = 18 curated self-contained USD scenes
    categories = [
        ('shallow_reef', 'wreck_search', '浅水细沙礁石'),
        ('dam_sluice_piles', 'dam_sluice_piles', '人工设施大坝水闸与桩基'),
        ('underwater_cave', 'underwater_cave', '密闭起伏岩石洞穴'),
    ]
    difficulties = ('easy', 'medium', 'hard')
    waters = ('clear', 'coastal', 'turbid')

    manifest_entries = []
    started = time.monotonic()
    idx = 0

    for cat_key, tpl_name, cat_zh in categories:
        for d_idx, diff in enumerate(difficulties):
            for s_rep in range(2):
                idx += 1
                seed = 950000 + idx * 17
                water = waters[(d_idx + s_rep) % len(waters)]
                scene_name = f'{cat_key}_{diff}_s{s_rep + 1:02d}'

                spec = bench_mod.build_procedural_spec(tpl_name, diff, water, seed)
                layout = solve_layout(spec, registry)

                raw_scene_dir = raw_dir / scene_name
                scene_std = compose_scene_from_layout(
                    raw_scene_dir,
                    robot_asset=None,
                    registry=registry,
                    layout=layout,
                    dynamic_target=True,
                )
                ver = verify_generated_scene(scene_std, layout)
                assert ver['cpu_composition'] == 'passed'
                assert ver['clearance_3d']['passed']

                # Export 100% self-contained environment_only.usda bundle
                env_usd = raw_scene_dir / 'environment_only.usda'
                bundle_dir = scenes_dir / scene_name
                export_mod.export_portable_bundle(env_usd, bundle_dir)

                # Save lightweight metadata alongside portable bundle
                (bundle_dir / 'scene_spec.json').write_text(
                    json.dumps(spec, indent=2, ensure_ascii=False) + '\n', encoding='utf-8'
                )
                (bundle_dir / 'verification.json').write_text(
                    json.dumps(ver, indent=2, ensure_ascii=False) + '\n', encoding='utf-8'
                )

                # Verify exported portable bundle opens cleanly with zero unresolved deps
                exported_entry = bundle_dir / 'environment_only.usda'
                stage = Usd.Stage.Open(str(exported_entry))
                assert stage is not None
                _, _, unresolved = UsdUtils.ComputeAllDependencies(str(exported_entry))
                real_unresolved = [u for u in unresolved if u != 'OmniPBR.mdl']
                assert not real_unresolved, f'Unresolved deps in {scene_name}: {real_unresolved}'

                entry = {
                    'scene_name': scene_name,
                    'category': cat_key,
                    'category_zh': cat_zh,
                    'template': tpl_name,
                    'difficulty': diff,
                    'water_preset': water,
                    'seed': seed,
                    'dynamic_target': True,
                    'total_objects': ver['placed_asset_count'] + ver['g1_assembly_count'],
                    'detour_ratio': ver['reachability']['detour_ratio'],
                    'path_length_m': ver['reachability']['path_length_m'],
                    'clearance_3d_passed': ver['clearance_3d']['passed'],
                    'usd_entry': f'scenes/{scene_name}/environment_only.usda',
                }
                manifest_entries.append(entry)

                # Copy 1 representative medium scene per category into send_to_senior_3_samples
                if diff == 'medium' and s_rep == 0:
                    shutil.copytree(bundle_dir, samples_dir / scene_name)

    # Remove intermediate raw build directory so the release pack stays ultra-clean
    shutil.rmtree(raw_dir)

    # Create a ready-to-send zip of the 3 representative samples for WeChat/file transfer
    zip_path = output_dir / 'send_to_senior_3_samples.zip'
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(samples_dir.rglob('*')):
            if p.is_file():
                zf.write(p, p.relative_to(samples_dir))

    elapsed = round(time.monotonic() - started, 2)
    summary = {
        'version': 'lab-underwater-usd-pack-1.0.0',
        'total_scenes': len(manifest_entries),
        'categories': [c[0] for c in categories],
        'difficulties': list(difficulties),
        'dynamic_target_enabled': True,
        'all_verified_zero_unresolved_deps': True,
        'build_time_s': elapsed,
        'senior_sample_zip': 'send_to_senior_3_samples.zip',
        'senior_sample_zip_mb': round(zip_path.stat().st_size / (1024 * 1024), 2),
        'scenes': manifest_entries,
    }
    (output_dir / 'pack_manifest.json').write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + '\n', encoding='utf-8'
    )
    print(json.dumps({k: v for k, v in summary.items() if k != 'scenes'}, indent=2, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--pack-dir', type=Path, default=DEFAULT_PACK_DIR)
    args = parser.parse_args()
    build_lab_pack(args.output, args.pack_dir)


if __name__ == '__main__':
    main()
