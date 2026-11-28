"""Generate a verified 7-layer underwater USD scene from free-form text (LLM or rule parser) or SceneSpec JSON."""

import argparse
import datetime
import json
import subprocess
from pathlib import Path

from pxr import Usd, UsdGeom

from underwater_scene.llm_scene_planner import plan_scene_with_llm
from underwater_scene.text_to_scene import (
    compose_scene_from_layout,
    fingerprint,
    load_asset_registry,
    seabed_height,
    solve_layout,
    verify_generated_scene,
)


ROOT = Path(__file__).resolve().parents[1]


def render_layout_preview(scene_path, layout, preview_path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.patches import Rectangle

    stage = Usd.Stage.Open(str(scene_path))
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render', 'proxy', 'guide'], False, True)

    seabed_cfg = layout['seabed']
    w = float(seabed_cfg['width_m'])
    d = float(seabed_cfg['depth_m'])
    hx, hy = 0.5 * w, 0.5 * d

    fig, ax = plt.subplots(figsize=(9.5, 6.8), dpi=130)
    mode = seabed_cfg.get('terrain_mode', 'flat')
    ax.set_title(f'Text-to-Underwater-USD-Scene ({mode} seabed) - Layout & A* Path', fontsize=11)

    if mode == 'undulating':
        xs = np.linspace(-hx, hx, 60)
        ys = np.linspace(-hy, hy, 50)
        XX, YY = np.meshgrid(xs, ys)
        ZZ = np.vectorize(lambda x, y: seabed_height(x, y, seabed_cfg))(XX, YY)
        cs = ax.contourf(XX, YY, ZZ, levels=12, cmap='YlOrBr', alpha=0.35)
        ax.contour(XX, YY, ZZ, levels=8, colors='#8c7a56', linewidths=0.5, alpha=0.5)
        fig.colorbar(cs, ax=ax, shrink=0.75, label='Seabed Z (m)')
    else:
        ax.add_patch(Rectangle((-hx, -hy), w, d, facecolor='#f3ead8', edgecolor='#b5a482', lw=1.5))

    for g1 in layout.get('g1_placements', []):
        fx0, fy0, fx1, fy1 = g1['footprint_box_xy']
        ax.add_patch(Rectangle((fx0, fy0), fx1 - fx0, fy1 - fy0,
                               facecolor='none', edgecolor='#6f42c1', lw=1.4, linestyle=':'))
        for ox0, oy0, ox1, oy1 in g1['obstacle_boxes_xy']:
            ax.add_patch(Rectangle((ox0, oy0), ox1 - ox0, oy1 - oy0,
                                   facecolor='#6f42c1', alpha=0.65, edgecolor='#222', lw=0.8))
        ax.text(0.5 * (fx0 + fx1), fy1 + 0.25, g1['asset_id'], ha='center', va='bottom',
                fontsize=7.5, fontweight='bold', color='#4b2a88')

    for prim in stage.Traverse():
        p = str(prim.GetPath())
        if p.endswith('/Collision') and (p.startswith('/World/Structures/') or p.startswith('/World/Targets/')):
            label = prim.GetParent().GetName()
            b = cache.ComputeWorldBound(prim).ComputeAlignedRange()
            mn, mx = b.GetMin(), b.GetMax()
            color = '#d9534f' if p.startswith('/World/Targets/') else (
                '#5bc0de' if '/Pipeline' in p else ('#f0ad4e' if '/Frame/' in p else '#5cb85c')
            )
            ax.add_patch(Rectangle((mn[0], mn[1]), mx[0] - mn[0], mx[1] - mn[1],
                                   facecolor=color, alpha=0.68, edgecolor='#222', lw=1))
            ax.text(0.5 * (mn[0] + mx[0]), 0.5 * (mn[1] + mx[1]), label,
                    ha='center', va='center', fontsize=6.5, color='#111')

    path_xy = layout['reachability'].get('path_xy', [])
    if path_xy:
        ax.plot([pt[0] for pt in path_xy], [pt[1] for pt in path_xy],
                color='#0275d8', lw=2.0, linestyle='--',
                label=f"A* Path ({layout['reachability']['path_length_m']} m)")

    rov = layout['rov_start_m']
    ax.plot(rov[0], rov[1], marker='>', color='#0275d8', markersize=11, label='ROV Start')
    ax.set_xlim(-hx - 0.6, hx + 0.6)
    ax.set_ylim(-hy - 0.6, hy + 0.6)
    ax.set_aspect('equal')
    ax.set_xlabel('X (m)')
    ax.set_ylabel('Y (m)')
    ax.grid(True, linestyle='--', alpha=0.3)
    ax.legend(loc='upper left', fontsize=8)
    plt.tight_layout()
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(preview_path)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--prompt', type=str, help='Chinese or English underwater scene description')
    group.add_argument('--spec', type=Path, help='Pre-built SceneSpec JSON file')
    parser.add_argument('--planner', choices=['auto', 'llm', 'rule'], default='auto',
                        help='auto: use LLM if configured else rule parser; llm: require LLM; rule: offline parser only')
    parser.add_argument('--base-url', type=str, default=None, help='OpenAI-compatible base URL (e.g. http://localhost:11434/v1)')
    parser.add_argument('--model', type=str, default=None, help='LLM model name (e.g. deepseek-chat, qwen-plus, qwen2.5:7b)')
    parser.add_argument('--api-key', type=str, default=None, help='LLM API key (or set LLM_API_KEY/DEEPSEEK_API_KEY/OPENAI_API_KEY)')
    parser.add_argument('--pack-dir', type=Path, default=ROOT / 'assets/converted/polyhaven-pack-20261128-v1')
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--output', type=Path, default=None, help='New output directory (auto-timestamped under outputs/ if omitted)')
    parser.add_argument('--preview', action='store_true', help='Save a CPU 2D layout + A* path PNG')
    parser.add_argument('--no-robot', action='store_true', help='Do not reference local BlueROVHeavy (portable environment-only mode)')
    parser.add_argument('--dynamic-target', action='store_true', help='Enable RigidBodyAPI + MassAPI on Target001 for grasping/manipulation tasks')
    parser.add_argument('--open', dest='open_gui', action='store_true', help='Open generated scene in Isaac Sim GUI immediately after build')
    parser.add_argument('--render-isaac', action='store_true', help='Also run headless Isaac Sim RTX 3-view render (GPU)')
    parser.add_argument('--capture-oceansim', action='store_true', help='Also run OceanSim 3-water camera + imaging sonar (GPU)')
    args = parser.parse_args()

    if args.output is None:
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
        args.output = ROOT / 'outputs' / f'scene-{stamp}'
        suffix = 1
        while args.output.exists():
            args.output = ROOT / 'outputs' / f'scene-{stamp}-{suffix}'
            suffix += 1
    elif args.output.exists():
        parser.error('Output directory already exists; choose a new directory: ' + str(args.output))

    registry = load_asset_registry(args.pack_dir)
    if args.spec:
        spec = json.loads(args.spec.read_text())
    else:
        spec = plan_scene_with_llm(
            args.prompt,
            registry,
            seed=args.seed,
            mode=args.planner,
            base_url=args.base_url,
            model=args.model,
            api_key=args.api_key,
        )

    layout = solve_layout(spec, registry)

    robot_usd = None
    if not args.no_robot:
        audit_path = ROOT / 'reports/local-rov-static-20261126-v1.json'
        if audit_path.is_file():
            audit = json.loads(audit_path.read_text())
            heavy = audit['assets'][1]
            if Path(heavy['asset']).is_file():
                robot_usd = heavy['asset']

    scene_path = compose_scene_from_layout(args.output, robot_usd, registry, layout, dynamic_target=args.dynamic_target)
    verification = verify_generated_scene(scene_path, layout)
    verification['planner_meta'] = spec.get('planner_meta', {'mode': 'spec_file'})
    verification['water_preset'] = spec.get('water_preset', 'coastal')

    (args.output / 'scene_spec.json').write_text(json.dumps(spec, indent=2, ensure_ascii=False) + '\n')
    (args.output / 'layout_solution.json').write_text(json.dumps(layout, indent=2, ensure_ascii=False) + '\n')

    if args.preview:
        preview_path = args.output / 'layout_preview.png'
        render_layout_preview(scene_path, layout, preview_path)
        verification['preview_path'] = str(preview_path.resolve())

    if args.render_isaac:
        rtx_dir = args.output / 'isaac_rtx'
        subprocess.run(
            ['bash', str(ROOT / 'scripts/run_python.sh'), str(ROOT / 'scripts/render_standard_scene_isaac.py'),
             '--scene', str(scene_path), '--output', str(rtx_dir)],
            check=True,
        )
        verification['isaac_rtx_dir'] = str(rtx_dir.resolve())

    if args.capture_oceansim:
        os_dir = args.output / 'oceansim_sensors'
        subprocess.run(
            ['bash', str(ROOT / 'scripts/run_python.sh'), str(ROOT / 'scripts/capture_oceansim_sensors.py'),
             '--scene', str(scene_path), '--output', str(os_dir)],
            check=True,
        )
        verification['oceansim_sensors_dir'] = str(os_dir.resolve())

    (args.output / 'verification.json').write_text(json.dumps(verification, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(verification, indent=2, ensure_ascii=False))

    if args.open_gui:
        subprocess.run(['bash', str(ROOT / 'scripts/open_in_isaac.sh'), str(args.output)], check=True)


if __name__ == '__main__':
    main()
