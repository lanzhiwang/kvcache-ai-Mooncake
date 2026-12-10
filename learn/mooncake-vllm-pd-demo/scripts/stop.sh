#!/usr/bin/env bash
set -x

echo "==> 正在停止并清理 Mooncake + vLLM 容器..."
docker compose down -v
echo "==> 清理完成!"
