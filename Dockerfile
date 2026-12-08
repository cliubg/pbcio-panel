# syntax=docker/dockerfile:1
# PBCIO 工作台的界面和后端由同一个容器提供。
# 可选:构建网络无法直连官方源时,传入 --build-arg USE_CN_MIRROR=1 启用国内镜像
ARG USE_CN_MIRROR=1
ARG NPM_REGISTRY=https://registry.npmmirror.com
ARG PYPI_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple
# 备用 PyPI 源:主源同步延迟/故障时自动兜底(阿里云与清华互为补充)
ARG PYPI_FALLBACK=https://mirrors.aliyun.com/pypi/simple
ARG BACKEND_EXTRAS=
ARG CODEX_CLI_VERSION=0.144.3

# === Stage 1: 前端构建 ===
FROM node:20-alpine AS frontend-builder
ARG USE_CN_MIRROR=1
ARG NPM_REGISTRY=https://registry.npmmirror.com
WORKDIR /build
# 关键:corepack 不读 npm 的 registry 配置,且跨 RUN 不保留环境变量,
# 因此国内网络下最稳的做法是直接用 npm 安装 pnpm(npm 会读取 .npmrc 镜像源),
# 彻底绕开 corepack 再次联网下载 pnpm 的问题。
RUN if [ "$USE_CN_MIRROR" = "1" ]; then npm config set registry "$NPM_REGISTRY"; fi && \
    npm install -g pnpm@9.10.0
# 让 pnpm 走镜像源安装依赖
RUN if [ "$USE_CN_MIRROR" = "1" ]; then pnpm config set registry "$NPM_REGISTRY"; fi
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
COPY packaging/third-party-notices /packaging/third-party-notices
RUN pnpm build

# === Stage 1c: Codex CLI ===
# 固定版本保证镜像可复现；只复制安装产物到运行镜像，不保留 npm。
FROM node:20-bookworm-slim AS codex-builder
ARG USE_CN_MIRROR=1
ARG NPM_REGISTRY=https://registry.npmmirror.com
# 版本由顶层 ARG CODEX_CLI_VERSION 提供, 这里仅声明以继承, 不再重复默认值。
ARG CODEX_CLI_VERSION
RUN if [ "$USE_CN_MIRROR" = "1" ]; then npm config set registry "$NPM_REGISTRY"; fi \
    && npm install --global --prefix /opt/codex "@openai/codex@${CODEX_CLI_VERSION}" \
    && CODEX_NATIVE="$(find /opt/codex -type f -path '*/vendor/*/bin/codex' -print -quit)" \
    && test -n "$CODEX_NATIVE" \
    && cp "$CODEX_NATIVE" /opt/codex-native \
    && chmod +x /opt/codex-native \
    && /opt/codex-native --version

# === Stage 2: Python 运行时 ===
FROM python:3.12-slim-bookworm AS runtime
ARG USE_CN_MIRROR=1
ARG PYPI_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple
ARG PYPI_FALLBACK=https://mirrors.aliyun.com/pypi/simple
ARG BACKEND_EXTRAS=
WORKDIR /app

# Codex CLI 从官方 npm 包提取原生二进制，不依赖运行时 Node.js。
# 国内构建换 apt 阿里云镜像 (bookworm deb822 格式)。官方 python slim 镜像的
# sources 指向 deb.debian.org, 部分国内网络下 apt 极慢(实测阿里云 ECS 拉官方源
# 单阶段可达 8 分钟以上); USE_CN_MIRROR 与 npm/pypi 的换源开关注一脉相承。
# tesseract-ocr: 自选截图导入（始终安装）
RUN if [ "$USE_CN_MIRROR" = "1" ]; then \
        sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources /etc/apt/sources.list 2>/dev/null || true; \
    fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && tesseract --version

# 工作台和 macOS 安装包都从锁文件安装主程序所需依赖。
COPY README.md /README.md
COPY backend/pyproject.toml backend/uv.lock ./
COPY packages/pbcio-host-core /packages/pbcio-host-core
RUN if [ "$USE_CN_MIRROR" = "1" ]; then \
      export UV_DEFAULT_INDEX="$PYPI_INDEX" UV_INDEX="$PYPI_FALLBACK"; \
    fi; \
    case "$BACKEND_EXTRAS" in \
      "") set -- ;; \
      legacy-cpu) set -- --extra legacy-cpu ;; \
      *) echo "PBCIO 容器的 BACKEND_EXTRAS 只接受 legacy-cpu 或空值。" >&2; exit 2 ;; \
    esac; \
    if [ "$USE_CN_MIRROR" = "1" ]; then \
      pip install --no-cache-dir 'uv==0.11.7' -i "$PYPI_INDEX" \
        || pip install --no-cache-dir 'uv==0.11.7' -i "$PYPI_FALLBACK" \
        || pip install --no-cache-dir 'uv==0.11.7' || exit 1; \
    else \
      pip install --no-cache-dir 'uv==0.11.7' || exit 1; \
    fi; \
    uv sync --frozen --no-default-groups --no-editable --no-install-project "$@"

# Backend code
# 注意:Docker 里 WORKDIR=/app, 而 config.py 的 _PROJECT_ROOT 是按开发布局
# (<root>/backend/app/) 推导的, 容器内会错算到 /。这里用环境变量显式指定
# 三个关键路径；TSP_DOCKER 也确保 env_file 中的相对 DATA_DIR 按 /app 解析。
COPY backend/app ./app
COPY tiers.yaml /app/tiers.yaml
COPY frontend/package.json /app/frontend/package.json
COPY PBCIO_VERSION LICENSE ./
ENV STATIC_DIR=/app/static \
    TIERS_YAML=/app/tiers.yaml \
    DATA_DIR=/app/data \
    TSP_DOCKER=1 \
    TICKFLOW_ENV_FILE=/app/.env

# Frontend 静态产物
COPY --from=frontend-builder /build/dist ./static

# 由程序清单生成构建身份，供设置和升级保护读取。
COPY scripts/generate_manifest.py /tmp/generate_manifest.py
ARG PBCIO_COMMIT=source-archive
RUN python -B - <<'PYTHON'
import json
import os
import platform
import sys
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, "/tmp")
from generate_manifest import generate

root = Path("/app")
version = (root / "PBCIO_VERSION").read_text().strip()
upstream = json.loads((root / "frontend/package.json").read_text())["version"]
manifest = generate(root, version=version)
build_inputs = {
    "files": manifest["files"],
    "machine": platform.machine(),
    "extra": os.environ["BACKEND_EXTRAS"],
}
build_id = sha256(json.dumps(build_inputs, sort_keys=True).encode()).hexdigest()
identity = {
    "product": "PBCIO", "product_version": version, "upstream_version": upstream,
    "profile": "workbench", "commit": os.environ["PBCIO_COMMIT"], "build_id": build_id,
}
marker = root / "app/pbcio-build.json"
marker_bytes = json.dumps(identity).encode()
marker.write_bytes(marker_bytes)
manifest["files"]["app/pbcio-build.json"] = sha256(marker_bytes).hexdigest()
manifest["file_count"] = len(manifest["files"])
(root / "app/upgrade_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
PYTHON

# Codex CLI 使用官方 npm 包携带的当前平台原生二进制，无需运行时 Node.js。
COPY --from=codex-builder /opt/codex-native /usr/local/bin/codex
RUN codex --version

ENV PYTHONPATH=/app
# 兜底时区: 交易时段判断已在代码里显式用北京时间 (app/market_time.py),
# 此处让日志时间戳等其余 naive 时间也对齐北京时间。
ENV TZ=Asia/Shanghai
EXPOSE 3018
CMD ["/app/.venv/bin/python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "3018"]
