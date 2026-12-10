#!/usr/bin/env bash
set -e
set -x

echo "[Mooncake Store] Starting mooncake_http_metadata_server on :8005..."
mooncake_http_metadata_server --port 8005 --log-level DEBUG &
META_PID=$!

echo "[Mooncake Store] Starting mooncake_master on :50051..."
mooncake_master --rpc_address 127.0.0.1 --rpc_port 50051 --rpc_thread_num 16 &
MASTER_PID=$!

trap "kill $META_PID $MASTER_PID; exit 0" SIGINT SIGTERM

wait
