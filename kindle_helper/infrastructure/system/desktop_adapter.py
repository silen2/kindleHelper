from __future__ import annotations

import json
import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Callable, Literal, Optional


def run_native_dialog(
    mode: Literal["files", "folder"],
    dialog_provider: Optional[Callable[[Literal["files", "folder"]], list[str]]] = None,
) -> list[str]:
    """Open a native OS file/folder dialog safely in both frozen EXE and dev Python modes."""
    if dialog_provider is not None:
        return dialog_provider(mode)

    if sys.platform == "win32":
        if mode == "folder":
            ps_script = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$owner = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; "
                "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$dlg.Description = '选择包含漫画图片/压缩包的文件夹'; "
                "$dlg.UseDescriptionForTitle = $true; "
                "if ($dlg.ShowDialog($owner) -eq 'OK' -and $dlg.SelectedPath) { "
                "  ConvertTo-Json -Compress @($dlg.SelectedPath) "
                "} else { '[]' }; "
                "$owner.Dispose()"
            )
        else:
            ps_script = (
                "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$owner = New-Object System.Windows.Forms.Form -Property @{TopMost = $true}; "
                "$dlg = New-Object System.Windows.Forms.OpenFileDialog; "
                "$dlg.Title = '选择漫画压缩包、PDF 或图片（可多选）'; "
                "$dlg.Multiselect = $true; "
                "$dlg.Filter = '全部支持格式|*.zip;*.cbz;*.rar;*.cbr;*.7z;*.cb7;*.tar;*.tgz;*.pdf;*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif;*.tif;*.tiff|压缩包|*.zip;*.cbz;*.rar;*.cbr;*.7z;*.cb7;*.tar;*.tgz|PDF文档|*.pdf|图片文件|*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif|所有文件|*.*'; "
                "if ($dlg.ShowDialog($owner) -eq 'OK' -and $dlg.FileNames.Length -gt 0) { "
                "  ConvertTo-Json -Compress @($dlg.FileNames) "
                "} else { '[]' }; "
                "$owner.Dispose()"
            )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=300,
            creationflags=creationflags,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        try:
            parsed = json.loads(res.stdout.strip().splitlines()[-1])
            if isinstance(parsed, str):
                return [parsed] if parsed else []
            return [str(p) for p in parsed if p]
        except Exception:
            return []

    return []


def reveal_file_in_explorer(file_path: Path) -> None:
    if not file_path.exists():
        open_path_in_explorer(file_path.parent)
        return
    if sys.platform == "win32":
        subprocess.Popen(["explorer", f"/select,{file_path}"])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(file_path)])
    else:
        subprocess.Popen(["xdg-open", str(file_path.parent)])


def open_path_in_explorer(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def open_external_url(url: str) -> None:
    webbrowser.open(url)
