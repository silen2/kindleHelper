@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\pyinstaller.exe" (
    echo [KindleHelper] 正在安装打包依赖...
    .venv\Scripts\pip.exe install pyinstaller pywebview
)

echo [KindleHelper] 生成应用图标...
.venv\Scripts\python.exe build_tools\make_icon.py

echo [KindleHelper] 正在封装免安装单文件应用程序 dist\KindleHelper.exe ...
.venv\Scripts\pyinstaller.exe --noconfirm --clean KindleHelper.spec
if errorlevel 1 (
    echo [错误] 打包失败，请查看上方日志。
    pause
    exit /b 1
)

echo.
echo [完成] 免安装程序已生成：dist\KindleHelper.exe
echo        可复制到任意目录双击直接运行！
pause
