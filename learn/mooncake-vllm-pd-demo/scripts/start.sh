#!/usr/bin/env bash
set -e
set -x

# 检查 GPU 环境
if ! command -v nvidia-smi &>/dev/null; then
    echo "错误: 未找到 nvidia-smi, 请确保安装了 NVIDIA 驱动及 nvidia-container-toolkit!"
    exit 1
fi

GPU_COUNT=$(nvidia-smi --query-gpu=name --format=csv,noheader | wc -l)
if [ "$GPU_COUNT" -lt 2 ]; then
    echo "警告: 检测到当前仅有 $GPU_COUNT 块 GPU, 单机模拟建议至少 2 块 GPU!"
fi

echo "==> 1. 构建镜像与启动容器..."
docker compose build
docker compose up -d

echo "==> 2. 等待 Prefill (:8010) 与 Decode (:8020) 引擎完全初始化就绪..."
for port in 8010 8020 8000; do
    while ! curl -s "http://127.0.0.1:${port}/health" >/dev/null; do
        echo "等待端口 ${port} 服务响应中..."
        sleep 3
    done
done

echo "==> 全部服务初始化完成! API 网关运行在: http://127.0.0.1:8000"
