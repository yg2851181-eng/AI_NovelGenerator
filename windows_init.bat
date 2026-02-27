@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

REM ==================================================
REM AI_NovelGenerator Windows 一键初始化脚本
REM 功能：检查 Python -> 创建虚拟环境 -> 安装依赖 -> 启动程序
REM ==================================================

cd /d "%~dp0"

echo.
echo [1/5] 正在检查 Python 环境...
where py >nul 2>nul
if %errorlevel%==0 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set "PY_CMD=python"
    ) else (
        echo [错误] 未检测到 Python，请先安装 Python 3.9+ 并勾选 Add Python to PATH。
        pause
        exit /b 1
    )
)

%PY_CMD% --version
if errorlevel 1 (
    echo [错误] Python 无法正常运行。
    pause
    exit /b 1
)

echo.
echo [2/5] 检查并创建虚拟环境 .venv ...
if not exist ".venv\Scripts\python.exe" (
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [错误] 创建虚拟环境失败。
        pause
        exit /b 1
    )
) else (
    echo 已存在 .venv，跳过创建。
)

echo.
echo [3/5] 激活虚拟环境...
call ".venv\Scripts\activate.bat"
if errorlevel 1 (
    echo [错误] 激活虚拟环境失败。
    pause
    exit /b 1
)

echo.
echo [4/5] 升级 pip 并安装依赖...
python -m pip install --upgrade pip
if errorlevel 1 (
    echo [错误] pip 升级失败，请检查网络或 Python 配置。
    pause
    exit /b 1
)

if not exist "requirements.txt" (
    echo [错误] 未找到 requirements.txt，请确认脚本在项目根目录。
    pause
    exit /b 1
)

pip install -r requirements.txt
if errorlevel 1 (
    echo [错误] 依赖安装失败。
    echo 提示：可尝试安装 Visual Studio Build Tools（C++ 桌面开发）后重试。
    pause
    exit /b 1
)

echo.
echo [5/5] 启动程序 main.py ...
python main.py
if errorlevel 1 (
    echo.
    echo [警告] 程序退出或启动失败，请检查报错日志。
)

echo.
echo 已执行完成，按任意键退出。
pause >nul
exit /b 0
