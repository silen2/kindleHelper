from __future__ import annotations

import datetime as dt
import platform
import shutil
import socket
import sys
import uuid
from pathlib import Path

from ...domain.ports.config_repository import ConfigRepository
from ...domain.value_objects import CheckStatus, PreflightItem, PreflightReport
from ..media.archive_pdf_ingestor import find_external_extractor
from ..paths import APP_DIR, DATA_DIR, OUTPUT_DIR


def _check_webview2_installed() -> tuple[bool, str]:
    """Detect Microsoft Edge WebView2 Runtime on Windows via standard registry keys."""
    if sys.platform != "win32":
        return True, "非 Windows 平台跳过 WebView2 检测"
    try:
        import winreg

        guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
        locations = [
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{guid}"),
        ]
        for root, subkey in locations:
            try:
                with winreg.OpenKey(root, subkey) as key:
                    ver, _ = winreg.QueryValueEx(key, "pv")
                    if ver and str(ver) != "0.0.0.0":
                        return True, f"WebView2 Runtime v{ver}"
            except OSError:
                continue
    except Exception:
        pass
    return False, ""


def check_app_dir_writable(app_dir: Path | None = None) -> tuple[bool, str]:
    """Quick write-permission check for portable data/ and output/ directories."""
    target = app_dir or APP_DIR
    try:
        probe_dir = target / "data"
        probe_dir.mkdir(parents=True, exist_ok=True)
        probe_file = probe_dir / f".write_test_{uuid.uuid4().hex[:8]}"
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink(missing_ok=True)
        return True, str(target)
    except Exception as exc:
        return False, f"目录 {target} 无写入权限：{exc}"


def run_preflight_checks(
    config_store: ConfigRepository,
    check_network: bool = True,
    app_dir: Path | None = None,
) -> PreflightReport:
    target_dir = app_dir or APP_DIR
    is_frozen = bool(getattr(sys, "frozen", False))
    py_ver = platform.python_version()
    os_info = f"{platform.system()} {platform.release()}"
    items: list[PreflightItem] = []

    if is_frozen:
        items.append(
            PreflightItem(
                id="runtime",
                name="内置运行引擎（免装 Python）",
                status="ok",
                summary=f"独立免安装版（已内嵌 Python {py_ver}）",
                detail="所有运行环境已封装在 KindleHelper.exe 内部，本机无需安装 Python。",
            )
        )
    else:
        items.append(
            PreflightItem(
                id="runtime",
                name="运行环境（源码模式）",
                status="ok",
                summary=f"源码模式运行（Python {py_ver}）",
                detail="当前正通过本地 Python 运行；若需免装便携版请直接运行 dist\\KindleHelper.exe。",
            )
        )

    missing_libs: list[str] = []
    versions: list[str] = []
    for mod_name, label in (
        ("PIL", "Pillow"),
        ("pymupdf", "PyMuPDF"),
        ("py7zr", "py7zr"),
        ("numpy", "NumPy"),
    ):
        try:
            mod = __import__(mod_name)
            ver = getattr(mod, "__version__", "")
            versions.append(f"{label} {ver}".strip())
        except Exception:
            missing_libs.append(label)

    if not missing_libs:
        items.append(
            PreflightItem(
                id="core_libs",
                name="PDF / 图像 / ZIP / 7Z 清洗引擎",
                status="ok",
                summary="全部内置组件加载正常",
                detail=" · ".join(versions),
            )
        )
    else:
        items.append(
            PreflightItem(
                id="core_libs",
                name="PDF / 图像 / ZIP / 7Z 清洗引擎",
                status="error",
                summary=f"缺少核心库：{', '.join(missing_libs)}",
                detail="请重新下载完整的 KindleHelper.exe 或重新安装依赖。",
            )
        )

    wv_ok, wv_ver = _check_webview2_installed()
    if wv_ok:
        items.append(
            PreflightItem(
                id="webview2",
                name="独立桌面窗口（Edge WebView2）",
                status="ok",
                summary=f"已就绪（{wv_ver}）",
                detail="可直接使用原生独立桌面窗口，不占用系统浏览器标签页。",
            )
        )
    else:
        items.append(
            PreflightItem(
                id="webview2",
                name="独立桌面窗口（Edge WebView2）",
                status="warn",
                summary="未检测到 WebView2，将自动改用浏览器打开",
                detail="不影响任何清洗与推送功能；如希望以独立桌面窗口运行，可安装微软官方 WebView2 Runtime。",
                action_hint="下载 WebView2 运行时",
                action_url="https://developer.microsoft.com/microsoft-edge/webview2/",
            )
        )

    rar_tool = find_external_extractor("rar")
    if rar_tool:
        tool_type, tool_path = rar_tool
        label_map = {"unrar": "WinRAR / UnRAR", "7z": "7-Zip", "bsdtar": "Windows 内置 bsdtar"}
        items.append(
            PreflightItem(
                id="rar_extractor",
                name="RAR / CBR 压缩包解压支持",
                status="ok",
                summary=f"已就绪（{label_map.get(tool_type, tool_type)}）",
                detail=f"调用路径：{tool_path}（ZIP / 7Z / PDF / 图片均由软件内置引擎直接处理）",
            )
        )
    else:
        items.append(
            PreflightItem(
                id="rar_extractor",
                name="RAR / CBR 压缩包解压支持",
                status="warn",
                summary="未检测到系统 RAR 解压组件",
                detail="ZIP / CBZ / 7Z / PDF / 图片完全不受影响；如需解压 .rar/.cbr 文件，建议安装免费开源的 7-Zip。",
                action_hint="下载 7-Zip",
                action_url="https://www.7-zip.org/",
            )
        )

    writable, write_info = check_app_dir_writable(target_dir)
    if not writable:
        items.append(
            PreflightItem(
                id="storage",
                name="便携数据目录与磁盘空间",
                status="error",
                summary="当前目录无写入权限",
                detail=f"{write_info}。请勿将 KindleHelper.exe 放在 C:\\Program Files 等系统受保护目录，建议移至桌面或 D 盘。",
            )
        )
    else:
        free_mb = shutil.disk_usage(target_dir).free / (1024 * 1024)
        if free_mb < 500:
            items.append(
                PreflightItem(
                    id="storage",
                    name="便携数据目录与磁盘空间",
                    status="warn",
                    summary=f"磁盘可用空间偏低（剩余 {free_mb:.0f} MB）",
                    detail=f"便携目录：{target_dir}。处理超大漫画包建议预留 1 GB 以上空间。",
                )
            )
        else:
            free_gb = free_mb / 1024
            items.append(
                PreflightItem(
                    id="storage",
                    name="便携数据目录与磁盘空间",
                    status="ok",
                    summary=f"可正常读写（剩余 {free_gb:.1f} GB）",
                    detail=f"配置目录：{DATA_DIR} | 输出目录：{OUTPUT_DIR}",
                )
            )

    smtp_cfg, auth_code = config_store.get_smtp_secret()
    host = smtp_cfg.smtp_host or "smtp.qq.com"
    port = smtp_cfg.smtp_port or 465

    net_ok = True
    net_err = ""
    if check_network:
        try:
            with socket.create_connection((host, port), timeout=2.5):
                net_ok = True
        except Exception as exc:
            net_ok = False
            net_err = str(exc)

    if not net_ok:
        items.append(
            PreflightItem(
                id="smtp_net",
                name="发件邮箱网络与配置",
                status="warn",
                summary=f"无法连通 {host}:{port}",
                detail=f"本地清洗与生成 EPUB 不受影响，但邮箱推送需联网放行端口 {port}。错误：{net_err}",
            )
        )
    elif not (smtp_cfg.sender_email and smtp_cfg.kindle_email and auth_code):
        items.append(
            PreflightItem(
                id="smtp_net",
                name="发件邮箱网络与配置",
                status="warn",
                summary=f"{host}:{port} 网络畅通 · 尚未填写邮箱配置",
                detail="点击左下角「邮箱设置」填入 QQ 邮箱、16 位 SMTP 授权码与 KPW3 邮箱后即可一键推送。",
            )
        )
    else:
        extra = (
            "（注：@kindle.cn 仅在 amazon.com 有效账号下可用）"
            if smtp_cfg.kindle_email.lower().endswith("@kindle.cn")
            else ""
        )
        items.append(
            PreflightItem(
                id="smtp_net",
                name="发件邮箱网络与配置",
                status="ok",
                summary=f"{host}:{port} 畅通 · 邮箱已就绪",
                detail=f"{smtp_cfg.sender_email} → {smtp_cfg.kindle_email}{extra}（授权码已在本机加密保存）",
            )
        )

    statuses = {it.status for it in items}
    overall: CheckStatus = "error" if "error" in statuses else "warn" if "warn" in statuses else "ok"

    return PreflightReport(
        overall=overall,
        is_frozen_exe=is_frozen,
        python_version=py_ver,
        os_info=os_info,
        app_dir=str(target_dir),
        checked_at=dt.datetime.now().strftime("%H:%M:%S"),
        items=items,
    )


class WindowsPreflightChecker:
    """Concrete PreflightChecker adapter for Windows desktop & portable execution."""

    def check_app_dir_writable(self, app_dir: Path | None = None) -> tuple[bool, str]:
        return check_app_dir_writable(app_dir=app_dir)

    def run_checks(
        self,
        config_repo: ConfigRepository,
        check_network: bool = True,
        app_dir: Path | None = None,
    ) -> PreflightReport:
        return run_preflight_checks(
            config_store=config_repo,
            check_network=check_network,
            app_dir=app_dir,
        )
