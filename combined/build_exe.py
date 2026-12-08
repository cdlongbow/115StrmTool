import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path


def main():
    p115client_spec = find_spec("p115client")
    if p115client_spec is None or not p115client_spec.submodule_search_locations:
        raise RuntimeError("p115client package is unavailable")
    p115client_dir = Path(next(iter(p115client_spec.submodule_search_locations)))
    hidden = [
        "admin_api",
        "api_routes",
        "app_metadata",
        "app_ver",
        "checkin_scheduler",
        "config_manager",
        "database",
        "exceptions",
        "external_players",
        "logger",
        "p115_client_wrapper",
        "proxy_app",
        "redirect_service",
        "strm_generator",
        "utils",
        "windows_tray",
        "httpx",
        "websockets",
        "aiohttp",
        "magnet2torrent",
        "p115client",
        "p115cipher",
        "p115pickcode",
        "pystray",
        "PIL",
        "qrcode",
        "full_strm_sync",
        "tkinter",
        "tkinter.filedialog",
        "urllib3_future",
    ]
    if Path("_build_version.py").exists():
        hidden.append("_build_version")
    args = [
        "pyinstaller",
        "--name", "115网盘STRM生成与302工具",
        "--onefile",
        "--add-data", "web:web",
        "--collect-all", "fastapi",
        "--collect-all", "starlette",
        "--collect-all", "uvicorn",
        "--collect-all", "full_strm_sync",
        "--collect-submodules", "p115client",
        "--add-data", f"{p115client_dir}:p115client",
        "--copy-metadata", "p115client",
        "--copy-metadata", "full_strm_sync",
        "--noconsole",
        "--noconfirm",
    ]
    for h in hidden:
        args.extend(["--hidden-import", h])
    args.append("main.py")
    print("Building ...")
    result = subprocess.run(args, capture_output=False)
    if result.returncode == 0:
        print("Build successful!")
    else:
        print("Build failed!")
        sys.exit(1)


if __name__ == "__main__":
    main()
