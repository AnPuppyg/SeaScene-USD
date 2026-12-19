"""Launch the local Underwater USD Scene Visual Studio Web server."""

import argparse
import sys
import threading
import webbrowser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
    sys.path.insert(0, str(ROOT / 'src'))

from underwater_scene.studio_server import DEFAULT_PACK_DIR, StudioHTTPServer, StudioService


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', type=str, default='127.0.0.1', help='Bind host (default: 127.0.0.1)')
    parser.add_argument('--port', type=int, default=8765, help='Bind port (default: 8765, 0 for ephemeral)')
    parser.add_argument('--pack-dir', type=Path, default=DEFAULT_PACK_DIR, help='Verified PolyHaven USD asset pack')
    parser.add_argument('--outputs-dir', type=Path, default=ROOT / 'outputs', help='Output scenes root directory')
    parser.add_argument('--open-browser', action='store_true', help='Open default browser automatically on startup')
    parser.add_argument('--check-only', action='store_true', help='Verify asset registry & UI bundle without serving')
    args = parser.parse_args(argv)

    service = StudioService(pack_dir=args.pack_dir, outputs_dir=args.outputs_dir)
    if args.check_only:
        meta = service.get_meta()
        print(f"Underwater USD Studio ready: {len(meta['templates'])} templates, {len(meta['assets'])} assets.")
        return 0

    server = StudioHTTPServer((args.host, args.port), service)
    actual_host, actual_port = server.server_address[:2]
    url = f'http://{actual_host}:{actual_port}'
    print('=' * 68, flush=True)
    print('🌊 水下 USD 场景可视化生成工作室 (Underwater USD Scene Studio)', flush=True)
    print(f'   本地访问地址: {url}', flush=True)
    print(f'   场景输出目录: {service.outputs_dir}', flush=True)
    print('   按 Ctrl+C 停止服务', flush=True)
    print('=' * 68, flush=True)

    if args.open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n正在关闭服务...', flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
