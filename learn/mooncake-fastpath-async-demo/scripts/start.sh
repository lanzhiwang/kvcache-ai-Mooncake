#!/usr/bin/env bash
set -e

echo "==> 检查 GPU 设备与环境..."
if ! command -v nvidia-smi &>/dev/null; then
    echo "错误: 未检测到 nvidia-smi!"
    exit 1
fi

echo "==> 1. 构建镜像并拉起统一容器拓扑..."
docker compose build
docker compose up -d

echo "==> 2. 等待 Mooncake Master 与 vLLM 实例加载权重并就绪..."
for port in 8005 8010 8020 8000; do
    while ! curl -s "http://127.0.0.1:${port}/health" >/dev/null; do
        echo "等待端口 ${port} 服务就绪..."
        sleep 4
    done
done

echo "==> 全部系统初始化完毕! 网关运行在: http://127.0.0.1:8000"
