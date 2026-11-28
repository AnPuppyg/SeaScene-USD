"""Open any generated 7-layer underwater USD scene in Isaac Sim GUI with session lighting & hidden guide colliders."""

import argparse
import json
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SCENE = ROOT / 'outputs/underwater-rich-showcase-20261128-v2/scene_standard.usda'


def resolve_scene_path(target):
    path = Path(target).expanduser().resolve()
    if path.is_dir():
        candidate = path / 'scene_standard.usda'
        if candidate.is_file():
            return candidate
        usds = sorted(path.glob('*.usd*'))
        if usds:
            return usds[0]
        raise FileNotFoundError(f'No scene_standard.usda or USD file found in directory: {path}')
    if not path.is_file():
        raise FileNotFoundError(f'USD scene file not found: {path}')
    return path


def launch_gui(scene_path, view_mode='overview', show_colliders=False):
    from marinegym import init_simulation_app

    application = init_simulation_app({'headless': False, 'enable_livestream': False})
    try:
        import omni.timeline
        import omni.usd
        from omni.kit.viewport.utility import get_active_viewport
        from pxr import Gf, UsdGeom, UsdLux

        context = omni.usd.get_context()
        if not context.open_stage(str(scene_path)):
            raise RuntimeError(f'Failed to open stage: {scene_path}')
        stage = context.get_stage()

        if not show_colliders:
            for prim in stage.Traverse():
                if prim.IsA(UsdGeom.Imageable):
                    img = UsdGeom.Imageable(prim)
                    if img.GetPurposeAttr().Get() == UsdGeom.Tokens.guide:
                        img.MakeInvisible()

        # Session-only lighting ONLY if the scene does not already embed its own UnderwaterEnv dome
        if not stage.GetPrimAtPath('/World/Seabed/UnderwaterEnv/UnderwaterDome'):
            dome = UsdLux.DomeLight.Define(stage, '/SessionLights/DomeLight')
            dome.CreateIntensityAttr(1200.0)
            dome.CreateColorAttr(Gf.Vec3f(0.80, 0.92, 0.98))

            sun = UsdLux.DistantLight.Define(stage, '/SessionLights/SunLight')
            sun.CreateIntensityAttr(2400.0)
            sun.CreateColorAttr(Gf.Vec3f(1.0, 0.98, 0.94))
            UsdGeom.Xformable(sun.GetPrim()).AddRotateXYZOp().Set(Gf.Vec3f(35.0, -25.0, 20.0))

        # Session overview camera
        overview_cam = UsdGeom.Camera.Define(stage, '/SessionCameras/Overview')
        overview_cam.CreateFocalLengthAttr(24.0)
        overview_cam.CreateClippingRangeAttr(Gf.Vec2f(0.05, 200.0))
        view = Gf.Matrix4d().SetLookAt(Gf.Vec3d(-11.0, -10.5, 7.0), Gf.Vec3d(0.5, 0.0, 0.8), Gf.Vec3d(0, 0, 1))
        UsdGeom.Xformable(overview_cam.GetPrim()).AddTransformOp().Set(view.GetInverse())

        omni.timeline.get_timeline_interface().stop()
        for _ in range(8):
            application.update()

        viewport = get_active_viewport()
        if viewport is not None:
            rov_cam_path = '/World/ROV/Model/base_link/SensorMount/Camera'
            if view_mode == 'rov' and stage.GetPrimAtPath(rov_cam_path):
                viewport.camera_path = rov_cam_path
            else:
                viewport.camera_path = str(overview_cam.GetPath())

        print(f'Opened in Isaac Sim GUI: {scene_path}', flush=True)
        print('Session lighting added & guide colliders hidden (source USD is NOT modified). Close window or Ctrl+C to exit.', flush=True)
        while application.is_running():
            application.update()
    except KeyboardInterrupt:
        pass
    finally:
        application.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene', nargs='?', default=str(DEFAULT_SCENE),
                        help='Path to scene_standard.usda or a generated scene directory')
    parser.add_argument('--view', choices=['overview', 'rov'], default='overview',
                        help='Initial viewport camera (overview or onboard rov)')
    parser.add_argument('--show-colliders', action='store_true',
                        help='Keep guide collision boxes visible')
    parser.add_argument('--check-only', action='store_true',
                        help='Resolve and print scene path without launching Isaac Sim GUI')
    args = parser.parse_args(argv)

    scene_path = resolve_scene_path(args.scene)
    if args.check_only:
        print(json.dumps({
            'status': 'ready',
            'scene': str(scene_path),
            'view': args.view,
            'hide_guide_colliders': not args.show_colliders,
            'display_available': bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')),
        }, indent=2, ensure_ascii=False))
        return

    if not os.environ.get('DISPLAY') and not os.environ.get('WAYLAND_DISPLAY'):
        sys.exit('Error: No desktop DISPLAY/WAYLAND_DISPLAY detected. Please run this command in a local desktop terminal.')
    launch_gui(scene_path, view_mode=args.view, show_colliders=args.show_colliders)


if __name__ == '__main__':
    main()
