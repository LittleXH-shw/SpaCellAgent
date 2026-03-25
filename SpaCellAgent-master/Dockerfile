FROM python:3.11-slim

WORKDIR /app

# 安装系统依赖（scanpy/scipy 需要）
RUN apt-get update && apt-get install -y \
    gcc g++ \
    libhdf5-dev \
    && rm -rf /var/lib/apt/lists/*

# 安装 Python 依赖
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 安装 Jupyter python3 kernel
RUN python -m ipykernel install --user --name python3

# 复制项目文件
COPY . .

# 创建必要目录
RUN mkdir -p uploads reports logs examples/notebooks

EXPOSE 8000

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
