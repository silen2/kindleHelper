from __future__ import annotations

import argparse
import ctypes
import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path
from typing import Literal

import uvicorn

from kindle_helper.config import APP_DIR, DATA_DIR, RESOURCE_DIR
from kindle_helper.preflight import check_app_dir_writable
from kindle_helper.server import app


def _find_free_port(preferred: int = 8765) -> int:
    # Try preferred port first; fall back to an ephemeral OS-assigned port if occupied
    for candidate in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", candidate))
                return int(s.getsockname()[1])
            except OSError:
                continue
    return 8765


def _wait_server_ready(url: str, timeout: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout
    health_url = f"{url}/api/meta"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.12)
    return False


def _show_error_box(title: str, message: str) -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
            return
        except Exception:
            pass
    print(f"[{title}] {message}", file=sys.stderr)


def _write_crash_log(exc_text: str) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    log_path = DATA_DIR / "app.log"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
        f.write(exc_text)
    return log_path


def _run_desktop_window(url: str, server: uvicorn.Server) -> bool:
    """Launch native Edge WebView2 desktop window via pywebview. Returns False if unavailable."""
    try:
        import webview
    except Exception:
        return False

    icon_path = RESOURCE_DIR / "assets" / "icon.ico"
    cache_dir = DATA_DIR / "webview_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    window = webview.create_window(
        title="KindleHelper · KPW3 漫画清洗与推送助手",
        url=url,
        width=1280,
        height=840,
        min_size=(960, 640),
        background_color="#f5f2eb",
        text_select=True,
    )
    if window is None:
        return False

    def _webview_dialog(mode: Literal["files", "folder"]) -> list[str]:
        if mode == "folder":
            res = window.create_file_dialog(webview.FileDialog.FOLDER)
        else:
            file_types = (
                "全部支持格式 (*.zip;*.cbz;*.rar;*.cbr;*.7z;*.cb7;*.tar;*.tgz;*.pdf;*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif;*.tif;*.tiff)",
                "压缩包 (*.zip;*.cbz;*.rar;*.cbr;*.7z;*.cb7;*.tar;*.tgz)",
                "PDF 文档 (*.pdf)",
                "图片文件 (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif)",
                "所有文件 (*.*)",
            )
            res = window.create_file_dialog(
                webview.FileDialog.OPEN,
                allow_multiple=True,
                file_types=file_types,
            )
        if not res:
            return []
        if isinstance(res, str):
            return [res]
        return [str(p) for p in res if p]

    app.state.dialog_provider = _webview_dialog

    try:
        webview.start(
            gui="edgechromium" if sys.platform == "win32" else None,
            private_mode=False,
            storage_path=str(cache_dir),
            icon=str(icon_path) if icon_path.is_file() else None,
        )
        return True
    except Exception:
        _write_crash_log("pywebview startup failed, falling back to browser:\n" + traceback.format_exc())
        app.state.dialog_provider = None
        return False
    finally:
        server.should_exit = True
        app.state.job_manager.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(description="KindleHelper — KPW3 漫画清洗打包与 QQ 邮箱推送助手")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=0, help="端口（默认自动分配空闲端口）")
    parser.add_argument("--browser", action="store_true", help="使用系统默认浏览器打开而不是独立桌面窗口")
    parser.add_argument("--no-browser", action="store_true", help="仅启动后端服务，不打开窗口或浏览器")
    args = parser.parse_args()

    # Early startup preflight guard: catch read-only install directories (e.g. Program Files) immediately
    writable, write_detail = check_app_dir_writable(APP_DIR)
    if not writable:
        _show_error_box(
            "KindleHelper 目录权限不足",
            f"检测到当前所在目录无法写入数据与配置：\n{write_detail}\n\n"
            "请将 KindleHelper.exe 移动到桌面或 D 盘等普通文件夹后再双击运行。",
        )
        return

    port = args.port if args.port > 0 else _find_free_port(8765)
    url = f"http://{args.host}:{port}"

    # log_config=None avoids Uvicorn crashing when packaged with console=False (sys.stderr is None)
    uvi_config = uvicorn.Config(
        app,
        host=args.host,
        port=port,
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(uvi_config)

    if args.no_browser:
        server.run()
        return

    server_thread = threading.Thread(target=server.run, daemon=True, name="kindle-uvicorn")
    server_thread.start()

    if not _wait_server_ready(url):
        log_path = _write_crash_log("Local backend server did not become ready within timeout.\n")
        _show_error_box("KindleHelper 启动失败", f"本地引擎启动超时，请查看日志：\n{log_path}")
        return

    if not args.browser:
        launched = _run_desktop_window(url, server)
        if launched:
            server_thread.join(timeout=0.8)
            # Ensure .NET/WebView2 background threads never leave a lingering process after window close
            os._exit(0)

    # Fallback: browser mode
    webbrowser.open(url)
    try:
        while server_thread.is_alive():
            server_thread.join(timeout=0.5)
    except KeyboardInterrupt:
        server.should_exit = True
        app.state.job_manager.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        tb = traceback.format_exc()
        log_file = _write_crash_log(tb)
        _show_error_box("KindleHelper 异常退出", f"程序发生未预期错误，详情已写入：\n{log_file}")
        sys.exit(1)
