@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [KindleHelper] 首次启动，正在创建 Python 虚拟环境并安装依赖...
    python -m venv .venv
    if errorlevel 1 (
        echo [错误] 未检测到 Python，请先安装 Python 3.10+。
        pause
        exit /b 1
    )
    .venv\Scripts\pip.exe install -r requirements.txt
)

echo [KindleHelper] 正在启动本地服务...
.venv\Scripts\python.exe run.py
pause
