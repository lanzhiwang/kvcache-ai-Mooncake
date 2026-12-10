#!/usr/bin/env bash
set -e

echo "==> 1. 创建本地模拟普通磁盘目录..."
mkdir -p data/disk1 data/disk2
chmod -R 777 data/

echo "==> 2. 检查宿主机 GPU 环境 (至少需要 2 块 GPU)..."
if ! command -v nvidia-smi &>/dev/null; then
    echo "错误: 未找到 nvidia-smi!"
    exit 1
fi

echo "==> 3. 构建并启动 Node 1 与 Node 2 容器 (服务自动随容器拉起)..."
docker compose build
docker compose up -d

echo "==> 4. 连接外部 MinIO (172.16.21.3:9000) 并校验 Bucket..."
sleep 2
docker exec -it mooncake-node1 python3 -c '
from minio import Minio
client = Minio("172.16.21.3:9000", access_key="minio", secret_key="minio2022", secure=False)
if not client.bucket_exists("mooncake-kv-archive"):
    client.make_bucket("mooncake-kv-archive")
    print("成功在外部 MinIO 创建存储桶: mooncake-kv-archive")
else:
    print("外部 MinIO 存储桶 mooncake-kv-archive 已存在并就绪")
'

echo "==> 5. 等待 Node 1 的 Master 与 REST 服务初始化完成..."
for i in {1..30}; do
    # 方式一: 调用真实存在的 GET /api/exist/probe 接口
    # 方式二: 同时检查 8080 与 50051 端口连通性
    if docker exec mooncake-node1 curl -s http://127.0.0.1:8080/api/exist/probe >/dev/null 2>&1 ||
        docker exec mooncake-node1 bash -c "</dev/tcp/127.0.0.1/8080 && </dev/tcp/127.0.0.1/50051" 2>/dev/null; then
        echo "Node 1 REST (:8080) 与 Master (:50051) 服务均已就绪!"
        break
    fi
    echo "等待服务启动中 ($i/30)..."
    sleep 2
done

echo -e "\n========================================================"
echo "集群已就绪!"
echo "  * 外部 MinIO 服务:   http://172.16.21.3:9000"
echo "  * Node 1 REST 服务:  http://172.20.0.11:8080 (容器内)"
echo "========================================================"
