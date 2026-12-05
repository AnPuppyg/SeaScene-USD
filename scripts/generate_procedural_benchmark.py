"""Procedural Underwater USD Benchmark Generator & Diversity/Controllability Evaluator (CPU)."""

import argparse
import csv
import hashlib
import json
import time
from collections import defaultdict
from pathlib import Path

from underwater_scene.text_to_scene import (
    compose_scene_from_layout,
    load_asset_registry,
    seabed_height,
    solve_layout,
    verify_generated_scene,
)


VERSION = 'procedural-benchmark-0.1.0'
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PACK_DIR = ROOT / 'assets/converted/polyhaven-pack-20261128-v1'
TEMPLATES = (
    'pipeline_inspection',
    'culvert_reef',
    'aquaculture_lines',
    'wreck_search',
    'debris_field',
    'underwater_cave',
    'dam_sluice_piles',
)
DIFFICULTIES = ('easy', 'medium', 'hard')
WATER_PRESETS = ('clear', 'coastal', 'turbid')


def build_procedural_spec(template, difficulty, water_preset, seed):
    """Build a parameterized SceneSpec controlled by (template, difficulty, water_preset, seed)."""
    if template not in TEMPLATES:
        raise ValueError('Unknown template: ' + template)
    if difficulty not in DIFFICULTIES:
        raise ValueError('Unknown difficulty: ' + difficulty)
    if water_preset not in WATER_PRESETS:
        raise ValueError('Unknown water_preset: ' + water_preset)

    diff_idx = DIFFICULTIES.index(difficulty)  # 0=easy, 1=medium, 2=hard
    amp = (0.18, 0.32, 0.46)[diff_idx]
    extra_props = (0, 2, 4)[diff_idx]

    if template == 'pipeline_inspection':
        w, d, terrain_mode = 16.0, 12.0, 'flat' if diff_idx == 0 else 'undulating'
        items = [
            {'asset_id': 'portal_frame', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'pipeline_chain', 'count': 1, 'zone': 'left', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'rock_outcrop_coastal', 'count': 1, 'zone': 'left', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_barrel_intact', 'count': 1 + diff_idx, 'zone': 'right', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_crate', 'count': 1 + (1 if diff_idx >= 1 else 0), 'zone': 'right', 'pattern': 'in_row', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'bleach_bottle', 'count': 1, 'zone': 'behind_portal', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    elif template == 'culvert_reef':
        w, d, terrain_mode = 20.0, 16.0, 'undulating'
        items = [
            {'asset_id': 'g1_culvert', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'g1_artificial_reef', 'count': 1, 'zone': 'left', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_barrel_intact', 'count': 2 + diff_idx, 'zone': 'left', 'pattern': 'around', 'anchor_asset_id': 'g1_artificial_reef', 'role': 'structure'},
            {'asset_id': 'g1_jacket', 'count': 1, 'zone': 'right', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'plastic_crate', 'count': 2 + diff_idx, 'zone': 'right', 'pattern': 'in_row', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'lifebuoy', 'count': 1, 'zone': 'behind_portal', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    elif template == 'aquaculture_lines':
        w, d, terrain_mode = 18.0, 14.0, 'undulating'
        items = [
            {'asset_id': 'g1_suspended_lines', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_barrel_weathered', 'count': 2 + diff_idx, 'zone': 'left', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'ocean_buoy', 'count': 1, 'zone': 'right', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_crate', 'count': 1 + diff_idx, 'zone': 'right', 'pattern': 'in_row', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'treasure_chest', 'count': 1, 'zone': 'far', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    elif template == 'wreck_search':
        w, d, terrain_mode = 16.0, 12.0, 'undulating'
        items = [
            {'asset_id': 'rock_outcrop_coastal', 'count': 1, 'zone': 'left', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_barrel_weathered', 'count': 2 + diff_idx, 'zone': 'left', 'pattern': 'around', 'anchor_asset_id': 'rock_outcrop_coastal', 'role': 'structure'},
            {'asset_id': 'treasure_chest', 'count': 1, 'zone': 'right', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_crate', 'count': 1 + diff_idx, 'zone': 'right', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'lifebuoy', 'count': 1, 'zone': 'far', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    elif template == 'underwater_cave':
        w, d, terrain_mode = 20.0, 14.0, 'undulating'
        items = [
            {'asset_id': 'g1_underwater_cave', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_barrel_weathered', 'count': 1 + diff_idx, 'zone': 'left', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_crate', 'count': 1 + diff_idx, 'zone': 'right', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'lifebuoy', 'count': 1, 'zone': 'behind_portal', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    elif template == 'dam_sluice_piles':
        w, d, terrain_mode = 20.0, 16.0, 'undulating'
        items = [
            {'asset_id': 'g1_dam_sluice', 'count': 1, 'zone': 'center', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'pipeline_chain', 'count': 1, 'zone': 'left', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'wooden_barrel_intact', 'count': 1 + diff_idx, 'zone': 'right', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'bleach_bottle', 'count': 1, 'zone': 'behind_portal', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]
    else:  # debris_field
        w, d, terrain_mode = 16.0, 12.0, 'flat' if diff_idx == 0 else 'undulating'
        items = [
            {'asset_id': 'bleach_bottle', 'count': 2 + diff_idx * 2, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.8, 1.35]},
            {'asset_id': 'plastic_crate', 'count': 2 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure', 'scale_range': [0.85, 1.25]},
            {'asset_id': 'wooden_barrel_weathered', 'count': 1 + diff_idx, 'zone': 'any', 'pattern': 'scattered', 'anchor_asset_id': None, 'role': 'structure'},
            {'asset_id': 'lifebuoy', 'count': 1, 'zone': 'far', 'pattern': 'single', 'anchor_asset_id': None, 'role': 'target'},
        ]

    # Add difficulty-scaled extra clutter & navigation-corridor slalom obstacles on medium/hard
    # so both object count AND A* detour ratio scale monotonically (easy < medium < hard)
    if diff_idx >= 1 and template != 'debris_field':
        items.append({
            'asset_id': 'wooden_barrel_weathered',
            'count': 2 if diff_idx == 1 else 3,
            'zone': 'corridor',
            'pattern': 'scattered',
            'anchor_asset_id': None,
            'role': 'structure',
            'scale_range': [0.95, 1.15] if diff_idx == 1 else [1.05, 1.25],
        })
    if diff_idx == 2:
        items.append({
            'asset_id': 'wooden_crate',
            'count': 2,
            'zone': 'corridor',
            'pattern': 'scattered',
            'anchor_asset_id': None,
            'role': 'structure',
            'scale_range': [0.95, 1.15],
        })
    if extra_props > 0 and template != 'debris_field':
        items.append({
            'asset_id': 'plastic_crate' if template != 'culvert_reef' else 'bleach_bottle',
            'count': extra_props,
            'zone': 'any',
            'pattern': 'scattered',
            'anchor_asset_id': None,
            'role': 'structure',
            'scale_range': [0.8, 1.3],
        })

    seabed_cfg = {
        'width_m': w,
        'depth_m': d,
        'thickness_m': 0.2,
        'material_id': 'seabed_coast_sand_03',
        'terrain_mode': terrain_mode,
        'amplitude_m': amp if terrain_mode == 'undulating' else 0.0,
        'phase_rad': round((int(seed) % 100) * 0.0628, 3),
    }
    rov_x = round(-0.5 * w + 2.2, 2)
    rov_z = round(max(1.5, seabed_height(rov_x, 0.0, seabed_cfg) + 1.3), 3)

    return {
        'version': VERSION,
        'template': template,
        'difficulty': difficulty,
        'water_preset': water_preset,
        'seed': int(seed),
        'seabed': seabed_cfg,
        'rov_start_m': [rov_x, 0.0, rov_z],
        'items': items,
    }


def layout_fingerprint(layout):
    """Geometry-only fingerprint (independent of metadata/directory) for deduplication & leakage checks."""
    sig = {
        'seabed': [layout['seabed']['width_m'], layout['seabed']['depth_m'], layout['seabed']['terrain_mode'],
                   round(layout['seabed'].get('amplitude_m', 0.0), 3), round(layout['seabed'].get('phase_rad', 0.0), 3)],
        'g1': sorted((g['asset_id'], round(g['position'][0], 2), round(g['position'][1], 2)) for g in layout.get('g1_placements', [])),
        'assets': sorted((p['asset_id'], round(p['position'][0], 2), round(p['position'][1], 2), round(p['yaw_deg'], 1)) for p in layout['placements']),
    }
    return hashlib.sha256(json.dumps(sig, sort_keys=True).encode('utf-8')).hexdigest()


def assign_split(seed_index, total_seeds):
    if total_seeds <= 1:
        return 'train'
    if total_seeds == 2:
        return 'train' if seed_index == 0 else 'test'
    if seed_index == total_seeds - 1:
        return 'test'
    if seed_index == total_seeds - 2:
        return 'val'
    return 'train'


def plot_benchmark_stats(records, summary, png_path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np

    passed = [r for r in records if r['status'] == 'passed']
    fig, axes = plt.subplots(2, 2, figsize=(13, 8.8), dpi=130)
    fig.suptitle(
        f"SeaScene-USD Procedural Benchmark ({summary['passed']}/{summary['total']} passed | "
        f"Unique={summary['unique_layout_rate']*100:.1f}% | Leakage={summary['cross_split_leakage']})",
        fontsize=12.5,
    )

    # 1. Mean placed asset count by (template, difficulty) -> controllability proof!
    ax = axes[0, 0]
    x = np.arange(len(TEMPLATES))
    w = 0.25
    colors = {'easy': '#5cb85c', 'medium': '#f0ad4e', 'hard': '#d9534f'}
    for i, diff in enumerate(DIFFICULTIES):
        means = []
        for tpl in TEMPLATES:
            vals = [r['total_objects'] for r in passed if r['template'] == tpl and r['difficulty'] == diff]
            means.append(float(np.mean(vals)) if vals else 0.0)
        ax.bar(x + (i - 1) * w, means, width=w, label=diff, color=colors[diff], alpha=0.85)
    ax.set_title('Controllability: Mean Objects by Template & Difficulty')
    ax.set_xticks(x)
    ax.set_xticklabels([t.replace('_', '\n') for t in TEMPLATES], fontsize=8)
    ax.set_ylabel('Placed Objects (Assets + G1)')
    ax.legend(fontsize=8)
    ax.grid(axis='y', ls='--', alpha=0.35)

    # 2. A* Path Length & Detour Ratio by Template
    ax = axes[0, 1]
    data_len = [[r['path_length_m'] for r in passed if r['template'] == tpl] for tpl in TEMPLATES]
    ax.boxplot(data_len, labels=[t.replace('_', '\n') for t in TEMPLATES], patch_artist=True,
               boxprops=dict(facecolor='#5bc0de', alpha=0.65))
    ax.set_title('Navigability: A* Reference Path Length by Template')
    ax.set_ylabel('A* Path Length (m)')
    ax.tick_params(axis='x', labelsize=8)
    ax.grid(axis='y', ls='--', alpha=0.35)

    # 3. Split & Water Preset Distribution
    ax = axes[1, 0]
    splits = ('train', 'val', 'test')
    split_counts = [sum(1 for r in passed if r['split'] == s) for s in splits]
    water_counts = [sum(1 for r in passed if r['water_preset'] == wp) for wp in WATER_PRESETS]
    ax.bar([0, 1, 2], split_counts, width=0.35, color='#0275d8', alpha=0.8, label='Dataset Splits')
    ax.bar([3.8, 4.8, 5.8], water_counts, width=0.35, color='#20c997', alpha=0.8, label='Water Presets')
    ax.set_xticks([0, 1, 2, 3.8, 4.8, 5.8])
    ax.set_xticklabels(['train', 'val', 'test', 'clear', 'coastal', 'turbid'], fontsize=9)
    ax.set_title('Split Balance & Underwater Optical Preset Coverage')
    ax.set_ylabel('Scene Count')
    ax.legend(fontsize=8)
    ax.grid(axis='y', ls='--', alpha=0.35)

    # 4. Generation Time Distribution (CPU efficiency)
    ax = axes[1, 1]
    times_ms = [r['gen_time_s'] * 1000.0 for r in passed]
    ax.hist(times_ms, bins=12, color='#6f42c1', alpha=0.75, edgecolor='#222')
    ax.axvline(float(np.mean(times_ms)) if times_ms else 0.0, color='#d9534f', ls='--', lw=1.8,
               label=f"Mean = {np.mean(times_ms):.1f} ms/scene" if times_ms else '')
    ax.set_title('CPU Generation + Verification Speed')
    ax.set_xlabel('Time per 7-Layer USD Scene (ms)')
    ax.set_ylabel('Count')
    ax.legend(fontsize=8)
    ax.grid(axis='y', ls='--', alpha=0.35)

    plt.tight_layout()
    fig.savefig(png_path)
    plt.close(fig)


def run_benchmark(output_dir, pack_dir=DEFAULT_PACK_DIR, seeds_per_combo=3, base_seed=800001):
    output_dir = Path(output_dir).resolve()
    if output_dir.exists():
        raise FileExistsError(f'Output directory exists; choose a new directory: {output_dir}')
    output_dir.mkdir(parents=True, exist_ok=False)

    registry = load_asset_registry(pack_dir)
    records = []
    fingerprints_by_split = defaultdict(set)
    all_fingerprints = set()

    started_all = time.monotonic()
    slot_idx = 0
    for s_idx in range(seeds_per_combo):
        split = assign_split(s_idx, seeds_per_combo)
        parent_seed = base_seed + s_idx * 100
        for t_idx, template in enumerate(TEMPLATES):
            for d_idx, difficulty in enumerate(DIFFICULTIES):
                seed = parent_seed + t_idx * 10 + d_idx
                water_preset = WATER_PRESETS[(s_idx + t_idx + d_idx) % len(WATER_PRESETS)]
                scene_id = f'{split}-{template}-{difficulty}-s{seed}'
                scene_dir = output_dir / 'scenes' / scene_id
                t0 = time.monotonic()
                rec = {
                    'slot': slot_idx,
                    'scene_id': scene_id,
                    'split': split,
                    'parent_seed': parent_seed,
                    'seed': seed,
                    'template': template,
                    'difficulty': difficulty,
                    'water_preset': water_preset,
                    'status': 'failed',
                }
                try:
                    spec = build_procedural_spec(template, difficulty, water_preset, seed)
                    layout = solve_layout(spec, registry)
                    scene_path = compose_scene_from_layout(scene_dir, None, registry, layout)
                    ver = verify_generated_scene(scene_path, layout)
                    fp = layout_fingerprint(layout)
                    (scene_dir / 'scene_spec.json').write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n')
                    (scene_dir / 'layout_solution.json').write_text(json.dumps(layout, indent=2, ensure_ascii=False) + '\n')
                    (scene_dir / 'verification.json').write_text(json.dumps(ver, indent=2, ensure_ascii=False) + '\n')
                    rec.update({
                        'status': 'passed',
                        'environment_usd': str((scene_dir / 'environment_only.usda').relative_to(output_dir)),
                        'standard_usd': str(scene_path.relative_to(output_dir)),
                        'layout_fingerprint': fp,
                        'terrain_mode': ver['terrain_mode'],
                        'placed_asset_count': ver['placed_asset_count'],
                        'g1_assembly_count': ver['g1_assembly_count'],
                        'total_objects': ver['placed_asset_count'] + ver['g1_assembly_count'],
                        'path_length_m': ver['reachability']['path_length_m'],
                        'detour_ratio': ver['reachability']['detour_ratio'],
                        'gen_time_s': round(time.monotonic() - t0, 4),
                    })
                    fingerprints_by_split[split].add(fp)
                    all_fingerprints.add(fp)
                except Exception as exc:
                    rec['error'] = str(exc)
                    rec['gen_time_s'] = round(time.monotonic() - t0, 4)
                records.append(rec)
                slot_idx += 1

    total_s = round(time.monotonic() - started_all, 3)
    passed = [r for r in records if r['status'] == 'passed']

    # Cross-split leakage check
    leakage = 0
    split_names = list(fingerprints_by_split)
    for i, sa in enumerate(split_names):
        for sb in split_names[i + 1:]:
            leakage += len(fingerprints_by_split[sa] & fingerprints_by_split[sb])

    summary = {
        'version': VERSION,
        'total': len(records),
        'passed': len(passed),
        'failed': len(records) - len(passed),
        'validity_rate': round(len(passed) / max(1, len(records)), 4),
        'unique_layouts': len(all_fingerprints),
        'unique_layout_rate': round(len(all_fingerprints) / max(1, len(passed)), 4),
        'cross_split_leakage': leakage,
        'total_wall_s': total_s,
        'mean_scene_s': round(total_s / max(1, len(records)), 4),
        'by_difficulty': {
            diff: {
                'count': sum(1 for r in passed if r['difficulty'] == diff),
                'mean_total_objects': round(
                    sum(r['total_objects'] for r in passed if r['difficulty'] == diff)
                    / max(1, sum(1 for r in passed if r['difficulty'] == diff)), 2
                ),
                'mean_detour_ratio': round(
                    sum(r['detour_ratio'] for r in passed if r['difficulty'] == diff)
                    / max(1, sum(1 for r in passed if r['difficulty'] == diff)), 3
                ),
            }
            for diff in DIFFICULTIES
        },
        'by_split': {
            sp: sum(1 for r in passed if r['split'] == sp)
            for sp in ('train', 'val', 'test')
        },
    }

    (output_dir / 'dataset_index.json').write_text(json.dumps({'summary': summary, 'scenes': records}, indent=2, ensure_ascii=False) + '\n')
    (output_dir / 'benchmark_summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n')

    csv_fields = ['slot', 'scene_id', 'split', 'seed', 'template', 'difficulty', 'water_preset',
                  'status', 'terrain_mode', 'total_objects', 'path_length_m', 'detour_ratio', 'gen_time_s', 'layout_fingerprint']
    with (output_dir / 'benchmark_table.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=csv_fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(records)

    plot_benchmark_stats(records, summary, output_dir / 'benchmark_stats.png')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New output directory for benchmark dataset')
    parser.add_argument('--pack-dir', type=Path, default=DEFAULT_PACK_DIR)
    parser.add_argument('--seeds-per-combo', type=int, default=3,
                        help='Seeds per (template x difficulty) -> total scenes = 15 * seeds_per_combo')
    parser.add_argument('--base-seed', type=int, default=800001)
    args = parser.parse_args()

    summary = run_benchmark(args.output, args.pack_dir, args.seeds_per_combo, args.base_seed)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
