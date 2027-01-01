# syntax=docker/dockerfile:1
# 不指定 platform：Windows／Intel Mac 會建 linux/amd64，Apple Silicon 會建 linux/arm64。
# digest 指向多架構索引，兩種架構都能解析到同一版本。
FROM ghcr.io/astral-sh/uv:0.9.30 AS uv

FROM python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254 AS base

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/tmp/mpl \
    NUMBA_CACHE_DIR=/tmp/numba \
    XDG_CACHE_HOME=/models

# ffmpeg 用於製作衍生測試片段，並以 ffprobe 獨立核對時間戳
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-cache

# ONNX Runtime 1.32 在 Linux／macOS 預設會把使用統計傳給微軟。實測設定後沒有任何對外連線
ENV ORT_DISABLE_TELEMETRY=1

CMD ["uvicorn", "fitness_poc.api:app", "--host", "0.0.0.0", "--port", "8000"]

# 選用：NVIDIA 顯示卡加速，由 compose.gpu.yaml 指定。只支援 linux/amd64
FROM base AS gpu
COPY requirements-gpu.txt ./
RUN uv pip uninstall --python /opt/venv onnxruntime \
    && uv pip install --python /opt/venv --no-cache --no-deps --require-hashes -r requirements-gpu.txt
COPY . .

# 預設：純 CPU，所有電腦通用
FROM base AS cpu
COPY . .
