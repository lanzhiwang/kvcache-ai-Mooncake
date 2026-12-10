#!/usr/bin/env bash
set -e
set -x

echo "[Control Plane] Starting mooncake_http_metadata_server on :8005..."
mooncake_http_metadata_server --port 8005 --log-level DEBUG &
METADATA_PID=$!

echo "[Control Plane] Starting mooncake_master on :50051..."
mooncake_master --rpc_address 127.0.0.1 --rpc_port 50051 --rpc_thread_num 8 &
MASTER_PID=$!

# 等待元数据服务就绪
sleep 2

echo "[Control Plane] Starting PD Proxy on :8000..."
python3 /workspace/proxy/pd_proxy.py &
PROXY_PID=$!

trap "kill $METADATA_PID $MASTER_PID $PROXY_PID; exit 0" SIGINT SIGTERM

wait
