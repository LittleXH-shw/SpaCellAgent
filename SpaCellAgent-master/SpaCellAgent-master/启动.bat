@echo off
chcp 65001 >nul
title SpaCellAgent

echo.
echo  ╔══════════════════════════════════════╗
echo  ║        SpaCellAgent 启动中...        ║
echo  ╚══════════════════════════════════════╝
echo.

:: 检查 Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.9+
    echo 下载地址：https://www.python.org/downloads/
    pause
    exit /b 1
)

:: 切换到脚本所在目录
cd /d "%~dp0"

:: 检查并安装依赖
echo [1/3] 检查依赖...
pip show fastapi >nul 2>&1
if errorlevel 1 (
    echo 正在安装依赖，首次运行需要几分钟...
    pip install -r requirements.txt
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请检查网络或手动运行: pip install -r requirements.txt
        pause
        exit /b 1
    )
)

:: 检查 .env 配置
if not exist ".env" (
    echo.
    echo [提示] 未检测到 .env 配置文件
    echo 请在启动后访问 http://localhost:8000 的"设置"页面配置 LLM API Key
    echo.
)

:: 启动服务（后台）
echo [2/3] 启动服务...
start /b uvicorn api:app --host 0.0.0.0 --port 8000

:: 等待服务就绪
echo [3/3] 等待服务启动...
timeout /t 3 /nobreak >nul

:: 自动打开浏览器
echo 正在打开浏览器...
start http://localhost:8000

echo.
echo  ✓ SpaCellAgent 已启动！
echo  ✓ 访问地址：http://localhost:8000
echo  ✓ 关闭此窗口将停止服务
echo.
echo 按任意键停止服务...
pause >nul

:: 关闭 uvicorn
taskkill /f /im uvicorn.exe >nul 2>&1
echo 服务已停止。
