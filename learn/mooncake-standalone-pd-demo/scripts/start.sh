#!/usr/bin/env bash
set -e

echo "==> 1. 启动 Mooncake 独立服务编排 (按 Metadata -> Master -> Store P/D 顺序)..."
docker compose up -d --wait

echo "==> 2. 检查各服务运行状态..."
docker compose ps

echo "==> 3. 检查 Master 指标端点 (确认两个 Store 节点已挂载内存段)..."
curl -fsS http://127.0.0.1:9003/metrics/summary || true

echo -e "\n==========================================================="
echo "全部服务已按顺序健康启动!"
echo "  * HTTP Metadata Server : http://127.0.0.1:8005"
echo "  * Mooncake Master RPC  : 127.0.0.1:50051 (Metrics: :9003)"
echo "  * Store Node P (写入端) : http://127.0.0.1:8081 (Client Metrics: :9301)"
echo "  * Store Node D (拉取端) : http://127.0.0.1:8082 (Client Metrics: :9302)"
echo "==========================================================="
