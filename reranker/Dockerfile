# bge-reranker-v2-m3 本地重排服务（plan/17 D2 构建并探针验证）
# 模型从只读挂载的 /models/bge-reranker-v2-m3 加载；禁止联网下载。
FROM python:3.12-slim-bookworm

ENV PIP_ROOT_USER_ACTION=ignore \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

WORKDIR /app

# torch 仅 CPU：单独走 PyTorch CPU 索引，避免拉入 CUDA 大包
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# server.py 在 D2 提供；单工作进程，模型一次加载常驻
COPY server.py ./

EXPOSE 8081
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8081", "--workers", "1"]
