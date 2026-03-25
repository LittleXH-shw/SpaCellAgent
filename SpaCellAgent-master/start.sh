#!/bin/bash
echo ""
echo " ╔══════════════════════════════════════╗"
echo " ║        SpaCellAgent 启动中...        ║"
echo " ╚══════════════════════════════════════╝"
echo ""

# 切换到脚本所在目录
cd "$(dirname "$0")"

# 检查 Python
if ! command -v python3 &>/dev/null; then
    echo "[错误] 未检测到 Python，请先安装 Python 3.9+"
    exit 1
fi

# 检查并安装依赖
echo "[1/3] 检查依赖..."
if ! python3 -c "import fastapi" &>/dev/null; then
    echo "正在安装依赖，首次运行需要几分钟..."
    pip3 install -r requirements.txt
fi

# 启动服务
echo "[2/3] 启动服务..."
uvicorn api:app --host 0.0.0.0 --port 8000 &
UVICORN_PID=$!

# 等待服务就绪
echo "[3/3] 等待服务启动..."
sleep 3

# 自动打开浏览器
echo "正在打开浏览器..."
if command -v open &>/dev/null; then
    open http://localhost:8000          # macOS
elif command -v xdg-open &>/dev/null; then
    xdg-open http://localhost:8000     # Linux
fi

echo ""
echo " ✓ SpaCellAgent 已启动！"
echo " ✓ 访问地址：http://localhost:8000"
echo " ✓ 按 Ctrl+C 停止服务"
echo ""

# 等待中断信号
trap "kill $UVICORN_PID; echo '服务已停止'" EXIT
wait $UVICORN_PID
