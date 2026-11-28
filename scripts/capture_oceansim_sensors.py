"""Capture native OceanSim underwater optical (clear/coastal/turbid) & imaging sonar data on a 7-layer USD scene."""

import argparse
import hashlib
import json
import time
import traceback
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION = 'standard-scene-oceansim-0.1.0'
WATER_CONFIG_PATH = ROOT / 'configs/d-water.json'


def _write_water_yaml(path, params):
    lines = [
        f"backscatter_value: {json.dumps(params['backscatter_value'])}",
        f"atten_coeff: {json.dumps(params['atten_coeff'])}",
        f"backscatter_coeff: {json.dumps(params['backscatter_coeff'])}",
    ]
    path.write_text('\n'.join(lines) + '\n')


def _save_composite_panel(out_dir, raw_img, uw_images, sonar_img, panel_path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 3, figsize=(15, 8.5), dpi=130)
    fig.suptitle('Underwater Optics (OceanSim UW_Camera) & Acoustics (ImagingSonarSensor)', fontsize=13)

    panels = [
        (axes[0, 0], raw_img, 'Raw RTX RGB (No Water)'),
        (axes[0, 1], uw_images.get('clear'), 'OceanSim: clear'),
        (axes[0, 2], uw_images.get('coastal'), 'OceanSim: coastal'),
        (axes[1, 0], uw_images.get('turbid'), 'OceanSim: turbid'),
        (axes[1, 1], sonar_img, 'OceanSim Native Imaging Sonar (0.2-14m)'),
    ]
    for ax, img, title in panels:
        if img is not None:
            ax.imshow(img)
        ax.set_title(title, fontsize=10)
        ax.axis('off')

    axes[1, 2].axis('off')
    axes[1, 2].text(
        0.05, 0.5,
        'Water Presets (configs/d-water.json):\n\n'
        'clear:\n  atten=[0.08, 0.04, 0.02] /m\n  backscatter=[0.0, 0.08, 0.12]\n\n'
        'coastal:\n  atten=[0.15, 0.07, 0.04] /m\n  backscatter=[0.0, 0.15, 0.20]\n\n'
        'turbid:\n  atten=[0.40, 0.25, 0.18] /m\n  backscatter=[0.03, 0.20, 0.22]\n\n'
        'Sonar:\n  FOV 80°×30°, 0.2-14.0m, 0.1m bin\n'
        '  Material reflectivity: sand=0.35,\n  props=0.60, structures=0.85',
        va='center', ha='left', fontsize=9, family='monospace',
        bbox=dict(boxstyle='round,pad=0.6', facecolor='#f4f6f8', edgecolor='#cbd5e1'),
    )
    plt.tight_layout()
    fig.savefig(panel_path)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene', type=Path, required=True, help='Path to scene_standard.usda')
    parser.add_argument('--output', type=Path, required=True, help='New output directory')
    parser.add_argument('--presets', nargs='+', default=['clear', 'coastal', 'turbid'],
                        choices=['clear', 'coastal', 'turbid'])
    parser.add_argument('--resolution', nargs=2, type=int, default=[640, 480], metavar=('W', 'H'))
    parser.add_argument('--sonar-max-range', type=float, default=14.0)
    args = parser.parse_args()

    scene_path = args.scene.resolve()
    if not scene_path.is_file():
        parser.error('Scene not found: ' + str(scene_path))
    if args.output.exists():
        parser.error('Output directory exists; choose a new directory: ' + str(args.output))
    args.output.mkdir(parents=True, exist_ok=False)
    report_path = args.output / 'sensor-report.json'
    water_table = json.loads(WATER_CONFIG_PATH.read_text())

    from marinegym import init_simulation_app

    started = time.monotonic()
    application = init_simulation_app({'headless': True, 'enable_livestream': False})
    report = {
        'version': VERSION,
        'scene': str(scene_path),
        'app_start_s': round(time.monotonic() - started, 3),
        'resolution': list(args.resolution),
        'presets': list(args.presets),
        'scope': 'Pinned OceanSim native UW_Camera (3 water presets) + ImagingSonarSensor on 7-layer standard USD scene; uncalibrated reflectivity semantics',
        'optical': {},
        'acoustic': {},
    }

    try:
        import numpy as np
        import omni.kit.app
        import omni.replicator.core as rep
        import omni.usd
        import warp as wp
        from PIL import Image
        from pxr import Gf, Usd, UsdGeom, UsdLux
        from isaacsim.core.utils.semantics import add_update_semantics
        from underwater_scene.perception import sonar_clearance

        manager = omni.kit.app.get_app().get_extension_manager()
        manager.add_path(str(ROOT / 'external'))
        enabled = manager.set_extension_enabled_immediate('OceanSim', True)
        if not enabled:
            raise RuntimeError('Failed to enable local OceanSim extension')

        from isaacsim.oceansim.sensors.UW_Camera import UW_Camera
        from isaacsim.oceansim.sensors.ImagingSonarSensor import ImagingSonarSensor

        open_started = time.monotonic()
        if not omni.usd.get_context().open_stage(str(scene_path)):
            raise RuntimeError('Failed to open stage: ' + str(scene_path))
        stage = omni.usd.get_context().get_stage()
        report['stage_open_s'] = round(time.monotonic() - open_started, 3)

        # Hide guide colliders for clean optical rendering
        for prim in stage.Traverse():
            if prim.IsA(UsdGeom.Imageable):
                img = UsdGeom.Imageable(prim)
                if img.GetPurposeAttr().Get() == UsdGeom.Tokens.guide:
                    img.MakeInvisible()

        # Hide ROV body so forward sensors mounted on its nose have an unobstructed view
        rov_model = stage.GetPrimAtPath('/World/ROV/Model')
        if rov_model and rov_model.IsA(UsdGeom.Imageable):
            UsdGeom.Imageable(rov_model).MakeInvisible()

        # Assign category-aware acoustic reflectivity semantics (sand < props < structures)
        seabed_prim = stage.GetPrimAtPath('/World/Seabed')
        if seabed_prim:
            add_update_semantics(seabed_prim, type_label='reflectivity', semantic_label='0.35')
        structures_prim = stage.GetPrimAtPath('/World/Structures')
        if structures_prim:
            add_update_semantics(structures_prim, type_label='reflectivity', semantic_label='0.85')
        targets_prim = stage.GetPrimAtPath('/World/Targets')
        if targets_prim:
            add_update_semantics(targets_prim, type_label='reflectivity', semantic_label='0.65')

        # Session-only underwater ambient + directional sunlight
        dome = UsdLux.DomeLight.Define(stage, '/SessionLights/DomeLight')
        dome.CreateIntensityAttr(1200.0)
        dome.CreateColorAttr(Gf.Vec3f(0.75, 0.90, 0.96))
        sun = UsdLux.DistantLight.Define(stage, '/SessionLights/SunLight')
        sun.CreateIntensityAttr(2400.0)
        UsdGeom.Xformable(sun.GetPrim()).AddRotateXYZOp().Set(Gf.Vec3f(35.0, -25.0, 20.0))

        # Compute sensor world position from ROV start pose + (0.3, 0, 0) mount offset
        rov_prim = stage.GetPrimAtPath('/World/ROV')
        rov_pos = UsdGeom.Xformable(rov_prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default()).ExtractTranslation()
        sensor_pos = np.array([float(rov_pos[0]) + 0.3, float(rov_pos[1]), float(rov_pos[2])], dtype=float)
        sensor_orient = np.array([1.0, 0.0, 0.0, 0.0], dtype=float)  # world +X forward, +Y left, +Z up
        report['sensor_pose'] = {'position_m': sensor_pos.tolist(), 'orientation_wxyz': sensor_orient.tolist()}

        # Warm up stage rendering
        for _ in range(12):
            application.update()

        # 1. Capture OceanSim UW_Camera across all requested water presets (single camera instance)
        raw_img = None
        uw_images = {}
        w, h = int(args.resolution[0]), int(args.resolution[1])
        first_preset = args.presets[0]
        yaml_path = args.output / f'{first_preset}.yaml'
        _write_water_yaml(yaml_path, water_table[first_preset])

        cam = UW_Camera(
            '/SessionSensors/UWCamera',
            name='UWCamera',
            resolution=(w, h),
            position=sensor_pos,
            orientation=sensor_orient,
        )
        cam.initialize(viewport=False, writing_dir=str(args.output), UW_yaml_path=str(yaml_path))
        rep.orchestrator.step(rt_subframes=16)

        for idx, preset in enumerate(args.presets):
            params = water_table[preset]
            cam._backscatter_value = wp.vec3f(*params['backscatter_value'])
            cam._atten_coeff = wp.vec3f(*params['atten_coeff'])
            cam._backscatter_coeff = wp.vec3f(*params['backscatter_coeff'])
            rep.orchestrator.step(rt_subframes=8)
            cam.render()
            rep.BackendDispatch.wait_until_done()

            uw_file = args.output / f'UW_image_{idx}.png'
            if not uw_file.is_file():
                raise RuntimeError('OceanSim UW_Camera did not output ' + str(uw_file))
            uw_arr = np.asarray(Image.open(uw_file))[..., :3].copy()
            raw_rgba = cam._rgba_annot.get_data().numpy()[..., :3].copy()
            if raw_img is None:
                raw_img = raw_rgba
                raw_path = args.output / 'raw_rgb.png'
                Image.fromarray(raw_img).save(raw_path)
                report['optical']['raw_rgb'] = {
                    'image': str(raw_path.resolve()),
                    'sha256': hashlib.sha256(raw_path.read_bytes()).hexdigest(),
                    'rgb_mean': [round(float(raw_img[..., c].mean()), 2) for c in range(3)],
                }

            delta = float(np.abs(raw_rgba.astype(float) - uw_arr.astype(float)).mean())
            if delta <= 0.5:
                raise RuntimeError(f'Optical attenuation had no effect for {preset}: delta={delta}')
            uw_out = args.output / f'uw_{preset}.png'
            Image.fromarray(uw_arr).save(uw_out)
            uw_images[preset] = uw_arr
            report['optical'][preset] = {
                'water_params': params,
                'image': str(uw_out.resolve()),
                'sha256': hashlib.sha256(uw_out.read_bytes()).hexdigest(),
                'rgb_mean': [round(float(uw_arr[..., c].mean()), 2) for c in range(3)],
                'optical_delta_vs_raw': round(delta, 2),
            }
            print(f'Captured UW_Camera [{preset}] -> {uw_out} (delta={delta:.2f})', flush=True)
        cam.close()

        # 2. Capture OceanSim native ImagingSonarSensor
        sonar = ImagingSonarSensor(
            '/SessionSensors/ImagingSonar',
            name='ImagingSonar',
            position=sensor_pos,
            orientation=sensor_orient,
            min_range=0.2,
            max_range=float(args.sonar_max_range),
            range_res=0.1,
            hori_fov=80,
            vert_fov=30,
            angular_res=1.0,
            hori_res=256,
        )
        sonar.set_clipping_range(near_distance=0.3, far_distance=float(args.sonar_max_range) - 0.3)
        sonar.sonar_initialize(viewport=False, include_unlabelled=False)
        rep.orchestrator.step(rt_subframes=12)
        sonar.make_sonar_data(gau_noise_param=0.0, ray_noise_param=0.0)
        wp.synchronize()

        sonar_map = sonar.sonar_map.numpy()
        bins = sonar.bin_count.numpy()
        binned_intensity = sonar.binned_intensity.numpy()
        sonar_img = sonar.make_sonar_image().numpy()
        input_points = int(sonar.scan_data['pcl'].shape[0])

        if not (np.isfinite(sonar_map).all() and np.isfinite(binned_intensity).all()):
            raise RuntimeError('Non-finite sonar output')
        if int(bins.sum()) <= 0 or float(binned_intensity.max()) <= 0:
            raise RuntimeError('Zero valid sonar echoes')

        clearance_m = sonar_clearance(binned_intensity, float(args.sonar_max_range), min_range_m=0.2)
        np.save(args.output / 'imaging_sonar_map.npy', sonar_map)
        np.save(args.output / 'imaging_sonar_intensity.npy', binned_intensity)
        np.save(args.output / 'imaging_sonar_bin_count.npy', bins)

        sonar_png = args.output / 'imaging_sonar.png'
        sonar_u8 = np.clip(sonar_img, 0, 255).astype(np.uint8) if sonar_img.max() > 1.0 else np.clip(sonar_img * 255.0, 0, 255).astype(np.uint8)
        Image.fromarray(sonar_u8).save(sonar_png)
        sonar.close()

        report['acoustic'] = {
            'image': str(sonar_png.resolve()),
            'sha256': hashlib.sha256(sonar_png.read_bytes()).hexdigest(),
            'range_m': [0.2, float(args.sonar_max_range)],
            'fov_deg': [80, 30],
            'input_points': input_points,
            'valid_binned_points': int(bins.sum()),
            'binned_shape': list(binned_intensity.shape),
            'max_intensity': round(float(binned_intensity.max()), 4),
            'forward_clearance_m': round(float(clearance_m), 3),
        }
        print(f'Captured ImagingSonar -> {sonar_png} (pts={input_points}, bins={int(bins.sum())}, clearance={clearance_m:.2f}m)', flush=True)

        # 3. Save side-by-side showcase panel
        panel_path = args.output / 'optics_acoustics_panel.png'
        _save_composite_panel(args.output, raw_img, uw_images, sonar_u8, panel_path)
        report['panel'] = {
            'image': str(panel_path.resolve()),
            'sha256': hashlib.sha256(panel_path.read_bytes()).hexdigest(),
        }
        report['checks_passed_before_close'] = True
    except BaseException:
        report['traceback'] = traceback.format_exc()
        traceback.print_exc()
    finally:
        report['total_s'] = round(time.monotonic() - started, 3)
        report['close_requested'] = True
        report['status'] = 'checks_passed_pending_exit' if report.get('checks_passed_before_close') else 'failed'
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
        application.close()


if __name__ == '__main__':
    main()
