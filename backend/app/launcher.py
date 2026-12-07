"""Release-friendly local launcher for FinRisk Studio (zero Node runtime required once built)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser

import httpx
import uvicorn

from . import __version__
from .config import DEFAULT_DATA, ROOT, validate_data_dir

DEFAULT_PORT = 18761
ENV_TEMPLATE = (
    "# FinRisk Studio 本地私有模型配置（请勿提交到 Git）\n"
    "# 亦可在启动工作台后通过右上角「配置模型」界面可视化填写\n"
    "FINRISK_ENDPOINT=\n"
    "FINRISK_MODEL=\n"
    "FINRISK_API_KEY=\n"
    "FINRISK_BLACKLIST=\n"
)


def ensure_private_workspace(data_dir: Path = DEFAULT_DATA) -> Path:
    resolved = validate_data_dir(data_dir)
    resolved.mkdir(parents=True, exist_ok=True)
    env_file = resolved / ".env.local"
    if not env_file.exists():
        try:
            with env_file.open("x", encoding="utf-8") as fh:
                fh.write(ENV_TEMPLATE)
        except FileExistsError:
            pass
    return resolved


def ensure_frontend_dist(*, rebuild: bool = False) -> Path:
    dist_index = ROOT / "frontend" / "dist" / "index.html"
    if dist_index.exists() and not rebuild:
        return dist_index.parent
    npm = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm:
        raise RuntimeError("前端构建产物缺失且未检测到 npm，请先在开发环境执行 frontend 构建。")
    subprocess.run([npm, "run", "build"], cwd=ROOT / "frontend", check=True)
    if not dist_index.exists():
        raise RuntimeError("前端构建完成后仍未找到 frontend/dist/index.html")
    return dist_index.parent


def probe_running_studio(port: int) -> bool:
    url = f"http://127.0.0.1:{port}/api/settings/model"
    try:
        resp = httpx.get(url, timeout=0.8, trust_env=False, follow_redirects=False)
        return resp.status_code == 200 and "configured" in resp.json()
    except Exception:
        return False


def pick_loopback_port(preferred: int = DEFAULT_PORT) -> tuple[int, bool]:
    if preferred > 0 and probe_running_studio(preferred):
        return preferred, True
    if preferred > 0:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", preferred)) != 0:
                return preferred, False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1], False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="启动 FinRisk Studio 本地工作台")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="本地监听端口（默认 18761）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--rebuild", action="store_true", help="强制重新构建前端静态资源")
    args = parser.parse_args(argv)

    data_dir = Path(os.environ.get("FINRISK_DATA_DIR", DEFAULT_DATA))
    ensure_private_workspace(data_dir)
    ensure_frontend_dist(rebuild=args.rebuild)

    port, already_running = pick_loopback_port(args.port)
    url = f"http://127.0.0.1:{port}"
    if already_running:
        print(f"FinRisk Studio 已在运行：{url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    from .studio import create_app

    app = create_app(data_dir / "finrisk.db")
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )

    if not args.no_browser:
        def _open_when_ready():
            for _ in range(100):
                if server.started:
                    webbrowser.open(url)
                    return
                if server.should_exit:
                    return
                time.sleep(0.05)

        threading.Thread(target=_open_when_ready, daemon=True).start()

    print(
        f"FinRisk Studio v{__version__} 启动中：{url} （数据目录：{data_dir}，按 Ctrl+C 停止服务）",
        flush=True,
    )
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
