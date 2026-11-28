"""Headless Isaac Sim RTX load & multi-view render verification for standard scene v0.3.0."""

import argparse
import hashlib
import json
import time
import traceback
from pathlib import Path


VERSION = 'standard-scene-isaac-render-0.1.0'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene', type=Path, required=True, help='Path to scene_standard.usda')
    parser.add_argument('--output', type=Path, required=True, help='New output directory for renders and report')
    parser.add_argument('--width', type=int, default=1280)
    parser.add_argument('--height', type=int, default=720)
    parser.add_argument('--subframes', type=int, default=32)
    args = parser.parse_args()

    scene_path = args.scene.resolve()
    if not scene_path.is_file():
        parser.error('Scene not found: ' + str(scene_path))
    if args.output.exists():
        parser.error('Output directory already exists; choose a new directory: ' + str(args.output))
    args.output.mkdir(parents=True, exist_ok=False)
    report_path = args.output / 'render-report.json'

    from marinegym import init_simulation_app

    started = time.monotonic()
    application = init_simulation_app({'headless': True, 'enable_livestream': False})
    report = {
        'version': VERSION,
        'scene': str(scene_path),
        'app_start_s': round(time.monotonic() - started, 3),
        'resolution': [args.width, args.height],
        'rt_subframes': args.subframes,
        'scope': 'Isaac Sim 4.5 headless RTX visual/material load check; session-only lighting, no underwater optical attenuation or physics stepping',
        'views': [],
    }
    try:
        import numpy as np
        import omni.replicator.core as rep
        import omni.usd
        from PIL import Image
        from pxr import Gf, UsdGeom, UsdLux

        open_started = time.monotonic()
        ok = omni.usd.get_context().open_stage(str(scene_path))
        if not ok:
            raise RuntimeError('omni.usd.get_context().open_stage returned False')
        stage = omni.usd.get_context().get_stage()
        report['stage_open_s'] = round(time.monotonic() - open_started, 3)

        # Hide guide colliders during visual inspection so we see the actual textured visual meshes
        hidden_guides = 0
        for prim in stage.Traverse():
            if prim.IsA(UsdGeom.Imageable):
                img = UsdGeom.Imageable(prim)
                if img.GetPurposeAttr().Get() == UsdGeom.Tokens.guide:
                    img.MakeInvisible()
                    hidden_guides += 1
        report['hidden_guide_colliders'] = hidden_guides

        # Session-only lighting ONLY if the scene does not already embed its own UnderwaterEnv dome
        if not stage.GetPrimAtPath('/World/Seabed/UnderwaterEnv/UnderwaterDome'):
            dome = UsdLux.DomeLight.Define(stage, '/SessionLights/DomeLight')
            dome.CreateIntensityAttr(1200.0)
            dome.CreateColorAttr(Gf.Vec3f(0.80, 0.92, 0.98))

            sun = UsdLux.DistantLight.Define(stage, '/SessionLights/SunLight')
            sun.CreateIntensityAttr(2500.0)
            sun.CreateColorAttr(Gf.Vec3f(1.0, 0.98, 0.94))
            UsdGeom.Xformable(sun.GetPrim()).AddRotateXYZOp().Set(Gf.Vec3f(35.0, -25.0, 20.0))

        # Define two session inspection cameras + reuse onboard ROV camera
        cam_specs = [
            (
                'overview_persp',
                '/SessionCameras/OverviewPersp',
                Gf.Vec3d(-8.2, -7.8, 5.4),
                Gf.Vec3d(0.6, 0.0, 0.6),
                24.0,
            ),
            (
                'closeup_assets',
                '/SessionCameras/CloseupAssets',
                Gf.Vec3d(-1.0, -4.6, 1.9),
                Gf.Vec3d(1.6, 0.3, 0.45),
                28.0,
            ),
            (
                'rov_pov',
                '/World/ROV/Model/base_link/SensorMount/Camera',
                None,
                None,
                None,
            ),
        ]

        for name, cam_path, eye, target, focal in cam_specs:
            if eye is not None:
                cam = UsdGeom.Camera.Define(stage, cam_path)
                cam.CreateFocalLengthAttr(focal)
                cam.CreateHorizontalApertureAttr(36.0)
                cam.CreateVerticalApertureAttr(20.25)
                cam.CreateClippingRangeAttr(Gf.Vec2f(0.05, 100.0))
                view = Gf.Matrix4d().SetLookAt(eye, target, Gf.Vec3d(0, 0, 1))
                UsdGeom.Xformable(cam.GetPrim()).AddTransformOp().Set(view.GetInverse())
            else:
                if not stage.GetPrimAtPath(cam_path):
                    raise RuntimeError('Missing onboard ROV camera: ' + cam_path)

        # Warm up kit updates for texture/shader compilation
        for _ in range(10):
            application.update()

        for name, cam_path, eye, target, _ in cam_specs:
            render_started = time.monotonic()
            product = rep.create.render_product(cam_path, (args.width, args.height))
            rgb = rep.AnnotatorRegistry.get_annotator('rgb')
            rgb.attach([product])
            rep.orchestrator.step(rt_subframes=args.subframes)
            data = np.asarray(rgb.get_data()).copy()
            rgb.detach([product.path])
            product.destroy()

            if data.ndim != 3 or data.shape[0] != args.height or data.shape[1] != args.width:
                raise RuntimeError(f'Unexpected image shape for {name}: {data.shape}')
            std_val = float(data[..., :3].std())
            if std_val <= 1.0:
                raise RuntimeError(f'Blank render for {name}: std={std_val}')

            img_path = args.output / (name + '.png')
            Image.fromarray(data).save(img_path)
            report['views'].append({
                'name': name,
                'camera_path': cam_path,
                'eye_m': list(eye) if eye is not None else 'onboard_mount',
                'target_m': list(target) if target is not None else 'onboard_forward',
                'image': str(img_path.resolve()),
                'sha256': hashlib.sha256(img_path.read_bytes()).hexdigest(),
                'rgb_mean': [round(float(data[..., c].mean()), 2) for c in range(3)],
                'rgb_std': round(std_val, 2),
                'render_s': round(time.monotonic() - render_started, 3),
            })
            print(f'Rendered {name} -> {img_path} (std={std_val:.2f})', flush=True)

        report['checks_passed_before_close'] = len(report['views']) == len(cam_specs)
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
