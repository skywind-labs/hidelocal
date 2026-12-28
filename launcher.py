from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path


# 源码运行：资源、入口、默认数据目录都在 app/。
# PyInstaller onedir：只读资源位于 _internal（sys._MEIPASS），exe 同级目录保持可写。
FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
BUNDLE_DIR = (
    Path(getattr(sys, "_MEIPASS", APP_DIR)).resolve() if FROZEN else APP_DIR
)
if not FROZEN:
    SRC_DIR = APP_DIR / "src"
    if str(SRC_DIR) not in sys.path:
        sys.path.insert(0, str(SRC_DIR))

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def _port_is_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


def _open_when_ready(url: str, health_url: str, attempts: int = 80) -> None:
    for _ in range(attempts):
        try:
            with urllib.request.urlopen(health_url, timeout=0.4) as response:
                if response.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.15)
    print("服务已启动，但浏览器未能自动打开。请手动复制上面的本机地址。", file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="离线文档脱敏工作台 · 本机启动器")
    parser.add_argument("--port", type=int, default=int(os.environ.get("OFFLINE_MASK_PORT", DEFAULT_PORT)))
    parser.add_argument("--data-dir", type=Path, default=APP_DIR / "data")
    parser.add_argument("--no-open", action="store_true", help="只启动服务，不打开默认浏览器")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not (1 <= args.port <= 65535):
        print("端口号必须在 1 到 65535 之间。", file=sys.stderr)
        return 2

    static_dir = BUNDLE_DIR / "ui" / "dist"
    if not (static_dir / "index.html").is_file():
        print(
            "未找到已构建的界面。请在 app/ui 中离线安装已锁定的依赖并构建：\n"
            "  npm ci --offline\n"
            "  npm run build",
            file=sys.stderr,
        )
        return 2
    if not _port_is_available(DEFAULT_HOST, args.port):
        print(f"端口 {args.port} 已被占用，请使用 --port 指定其他端口。", file=sys.stderr)
        return 2

    try:
        import uvicorn

        from offline_mask.web.app import create_app
    except ImportError as exc:
        print(
            f"缺少本机运行依赖：{exc.name}。请先按 app/requirements.txt 安装依赖。",
            file=sys.stderr,
        )
        return 2

    data_dir = args.data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    # 显式 Host 白名单 + 随机一次性交换令牌；只监听回环地址，不开放局域网访问。
    allowed_hosts = {f"127.0.0.1:{args.port}", f"localhost:{args.port}"}
    app = create_app(
        data_dir,
        static_dir=static_dir,
        allowed_hosts=allowed_hosts,
        session_token=os.environ.get("OFFLINE_MASK_SESSION_TOKEN") or None,
    )
    token = app.state.guard.start_token
    # 令牌放在 URL fragment：浏览器不会把它发给服务端或写入 Referer。
    # 前端 api.ts 的 readStartupToken() 从 hash 读取，换取 HttpOnly 会话后立即抹除。
    url = f"http://{DEFAULT_HOST}:{args.port}/#token={token}"
    health_url = f"http://{DEFAULT_HOST}:{args.port}/api/health"

    print("离线文档脱敏工作台已准备启动", flush=True)
    print(f"打开地址：{url}", flush=True)
    print("仅本机可访问；按 Ctrl+C 结束。私密映射与导出文件位于：", data_dir / "runtime", flush=True)
    if not args.no_open:
        threading.Thread(target=_open_when_ready, args=(url, health_url), daemon=True).start()
    try:
        uvicorn.run(app, host=DEFAULT_HOST, port=args.port, log_level="warning", access_log=False)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
