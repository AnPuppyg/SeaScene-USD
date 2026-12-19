"""Keep-warm headless Isaac Sim 4.5 RTX 3D preview worker with underwater Beer-Lambert optical attenuation."""

import argparse
import http.server
import json
import math
import queue
import threading
import time
import traceback
from pathlib import Path


VERSION = 'studio-rtx-worker-0.1.0'


def _apply_underwater_optics(rgb_uint8, depth_m, atten_coeff, backscatter_coeff, backscatter_value):
    """Apply physical underwater attenuation + backscatter (Jaffe-McGlamery / OceanSim model) on RGB + depth."""
    import numpy as np

    rgb = rgb_uint8[..., :3].astype(np.float32) / 255.0
    d = np.asarray(depth_m, dtype=np.float32)
    if d.ndim == 3:
        d = d[..., 0]
    # Replace inf/nan sky pixels with far water horizon distance (28m)
    d = np.where(np.isfinite(d) & (d > 0.0), np.minimum(d, 28.0), 28.0)[..., None]

    atten = np.array(atten_coeff, dtype=np.float32).reshape((1, 1, 3))
    bs_c = np.array(backscatter_coeff, dtype=np.float32).reshape((1, 1, 3))
    bs_v = np.array(backscatter_value, dtype=np.float32).reshape((1, 1, 3))

    # Scale attenuation slightly gentler for high-altitude overview vs underwater POV, caller passes effective scale
    trans_direct = np.exp(-atten * d)
    trans_bs = np.exp(-bs_c * d)
    out = rgb * trans_direct + bs_v * (1.0 - trans_bs)
    out = np.clip(out * 255.0, 0.0, 255.0).astype(np.uint8)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--idle-timeout', type=float, default=600.0, help='Auto-shutdown after idle seconds')
    args = parser.parse_args()

    cmd_queue = queue.Queue()

    class WorkerHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            pass

        def _reply(self, code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == '/health':
                return self._reply(200, {'ok': True, 'version': VERSION})
            return self._reply(404, {'ok': False, 'error': 'not found'})

        def do_POST(self):
            length = int(self.headers.get('Content-Length', '0') or '0')
            body = json.loads(self.rfile.read(length).decode('utf-8')) if length > 0 else {}
            resp_q = queue.Queue(maxsize=1)
            cmd_queue.put((self.path, body, resp_q))
            status_code, result = resp_q.get()
            self._reply(status_code, result)

    from marinegym import init_simulation_app

    boot_t0 = time.monotonic()
    application = init_simulation_app({'headless': True, 'enable_livestream': False})

    import numpy as np
    import omni.replicator.core as rep
    import omni.usd
    from PIL import Image
    from pxr import Gf, Usd, UsdGeom, UsdLux

    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), WorkerHandler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    print(f'@@STUDIO_RTX_PORT@@ {port} boot_s={time.monotonic() - boot_t0:.2f}', flush=True)

    last_active = time.monotonic()

    def render_scene(req):
        t0 = time.monotonic()
        scene_path = Path(req['scene_path']).resolve()
        out_dir = Path(req['output_dir']).resolve()
        width = int(req.get('width', 960))
        height = int(req.get('height', 540))
        subframes = int(req.get('subframes', 14))
        out_dir.mkdir(parents=True, exist_ok=True)

        ctx = omni.usd.get_context()
        if not ctx.open_stage(str(scene_path)):
            raise RuntimeError(f'无法打开 USD Stage: {scene_path}')
        stage = ctx.get_stage()

        # Hide guide collision primitives so only textured visual geometry renders
        for prim in stage.Traverse():
            if prim.IsA(UsdGeom.Imageable):
                img = UsdGeom.Imageable(prim)
                if img.GetPurposeAttr().Get() == UsdGeom.Tokens.guide:
                    img.MakeInvisible()

        # Read continuous underwater optical parameters from stage
        atten = [0.15, 0.07, 0.04]
        bs_coeff = [0.05, 0.05, 0.05]
        bs_val = [0.0, 0.15, 0.20]
        turbidity = 0.45
        env_prim = stage.GetPrimAtPath('/World/Seabed/UnderwaterEnv')
        if env_prim:
            a_attr = env_prim.GetAttribute('uw:attenCoeff')
            bc_attr = env_prim.GetAttribute('uw:backscatterCoeff')
            bv_attr = env_prim.GetAttribute('uw:backscatterValue')
            tb_attr = env_prim.GetAttribute('uw:turbidity')
            if a_attr and a_attr.Get() is not None:
                atten = [float(x) for x in a_attr.Get()]
            if bc_attr and bc_attr.Get() is not None:
                bs_coeff = [float(x) for x in bc_attr.Get()]
            if bv_attr and bv_attr.Get() is not None:
                bs_val = [float(x) for x in bv_attr.Get()]
            if tb_attr and tb_attr.Get() is not None:
                turbidity = float(tb_attr.Get())
        else:
            dome = UsdLux.DomeLight.Define(stage, '/SessionLights/DomeLight')
            dome.CreateIntensityAttr(1300.0)
            dome.CreateColorAttr(Gf.Vec3f(0.24, 0.56, 0.66))
            sun = UsdLux.DistantLight.Define(stage, '/SessionLights/SunLight')
            sun.CreateIntensityAttr(2600.0)
            UsdGeom.Xformable(sun.GetPrim()).AddRotateXYZOp().Set(Gf.Vec3f(35.0, -20.0, 15.0))

        # Estimate seabed bounds to frame overview camera cleanly regardless of scene size
        bbox_cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), ['default', 'render'], False, True)
        seabed_prim = stage.GetPrimAtPath('/World/Seabed/SurfaceVisual')
        sw, sd = 16.0, 12.0
        if seabed_prim:
            rng = bbox_cache.ComputeWorldBound(seabed_prim).ComputeAlignedRange()
            if not rng.IsEmpty():
                sw = max(10.0, float(rng.GetMax()[0] - rng.GetMin()[0]))
                sd = max(10.0, float(rng.GetMax()[1] - rng.GetMin()[1]))

        overview_path = '/SessionCameras/StudioOverview'
        ov_cam = UsdGeom.Camera.Define(stage, overview_path)
        ov_cam.CreateFocalLengthAttr(23.0)
        ov_cam.CreateHorizontalApertureAttr(36.0)
        ov_cam.CreateVerticalApertureAttr(20.25)
        ov_cam.CreateClippingRangeAttr(Gf.Vec2f(0.05, 160.0))
        eye = Gf.Vec3d(-0.56 * sw, -0.64 * sd, max(5.2, 0.34 * max(sw, sd)))
        look_at = Gf.Vec3d(0.06 * sw, 0.0, 0.65)
        view_mat = Gf.Matrix4d().SetLookAt(eye, look_at, Gf.Vec3d(0, 0, 1))
        ov_xf = UsdGeom.Xformable(ov_cam.GetPrim())
        ov_xf.ClearXformOpOrder()
        ov_xf.AddTransformOp().Set(view_mat.GetInverse())

        views = [('overview', overview_path, 0.38)]  # gentler depth scale from high altitude so whole scene remains readable
        rov_cam_path = '/World/ROV/Model/base_link/SensorMount/Camera'
        if stage.GetPrimAtPath(rov_cam_path):
            views.append(('rov_pov', rov_cam_path, 0.92))  # realistic underwater POV attenuation

        for _ in range(8):
            application.update()

        rendered = []
        for vname, cam_path, depth_scale in views:
            product = rep.create.render_product(cam_path, (width, height))
            rgb_annot = rep.AnnotatorRegistry.get_annotator('rgb')
            depth_annot = rep.AnnotatorRegistry.get_annotator('distance_to_camera')
            rgb_annot.attach([product])
            depth_annot.attach([product])
            try:
                rep.orchestrator.step(rt_subframes=subframes)
                rgb_data = np.asarray(rgb_annot.get_data()).copy()
                depth_data = np.asarray(depth_annot.get_data()).copy()
            finally:
                rgb_annot.detach([product.path])
                depth_annot.detach([product.path])
                product.destroy()

            eff_atten = [c * depth_scale for c in atten]
            eff_bs_c = [c * depth_scale for c in bs_coeff]
            uw_rgb = _apply_underwater_optics(rgb_data, depth_data, eff_atten, eff_bs_c, bs_val)

            img_file = out_dir / f'{vname}.png'
            Image.fromarray(uw_rgb).save(img_file)
            rendered.append({
                'view': vname,
                'label': '全局俯视 3D' if vname == 'overview' else 'ROV 第一视角',
                'path': str(img_file),
            })

        return {
            'ok': True,
            'turbidity': round(turbidity, 3),
            'elapsed_s': round(time.monotonic() - t0, 2),
            'images': rendered,
        }

    try:
        while application.is_running():
            try:
                path, body, resp_q = cmd_queue.get(timeout=0.05)
            except queue.Empty:
                application.update()
                if time.monotonic() - last_active > args.idle_timeout:
                    print('Idle timeout reached; closing RTX worker.', flush=True)
                    break
                continue

            last_active = time.monotonic()
            if path == '/shutdown':
                resp_q.put((200, {'ok': True}))
                break
            elif path == '/render':
                try:
                    res = render_scene(body)
                    resp_q.put((200, res))
                except Exception as exc:
                    resp_q.put((500, {'ok': False, 'error': str(exc), 'trace': traceback.format_exc()}))
            else:
                resp_q.put((404, {'ok': False, 'error': f'unknown endpoint {path}'}))
    finally:
        httpd.shutdown()
        application.close()


if __name__ == '__main__':
    main()
