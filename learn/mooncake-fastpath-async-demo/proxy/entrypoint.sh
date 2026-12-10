#!/usr/bin/env bash
set -e

# 允许在内网/单机免 Token 运行 HTTP Metadata Server
export MC_METADATA_HTTP_ALLOW_INSECURE=1

echo "[Control-Plane] Starting mooncake_http_metadata_server on 127.0.0.1:8005..."
mooncake_http_metadata_server --host 127.0.0.1 --port 8005 --log-level DEBUG &
METADATA_PID=$!

echo "[Control-Plane] Starting mooncake_master on :50051 with VLOG(3)..."
mooncake_master \
    --rpc_address 127.0.0.1 \
    --rpc_port 50051 \
    --rpc_thread_num 8 \
    -v=3 \
    --logtostderr=1 &
MASTER_PID=$!

# 等待核心服务就绪
sleep 2

echo "[Control-Plane] Starting Smart Dual-Track Proxy on :8000..."
python3 /workspace/proxy/smart_proxy.py &
PROXY_PID=$!

trap "kill $METADATA_PID $MASTER_PID $PROXY_PID; exit 0" SIGINT SIGTERM

wait
