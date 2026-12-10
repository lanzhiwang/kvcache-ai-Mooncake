#!/usr/bin/env bash
set -e
set -x

echo "==> 检查 A100 GPU..."
if ! command -v nvidia-smi &>/dev/null; then
    echo "错误: 未找到 nvidia-smi!"
    exit 1
fi

echo "==> 1. 构建镜像并拉起 Mooncake Store 及双 vLLM 实例..."
docker compose build
docker compose up -d

echo "==> 2. 等待实例 A (:8010) 与 实例 B (:8020) 模型加载完成..."
for port in 8010 8020; do
    while ! curl -s "http://127.0.0.1:${port}/health" >/dev/null; do
        echo "等待端口 ${port} 服务就绪中..."
        sleep 5
    done
done

echo "==> 集群启动就绪!"
echo "  * 实例 A (GPU 0): http://127.0.0.1:8010"
echo "  * 实例 B (GPU 1): http://127.0.0.1:8020"
