#!/usr/bin/env bash
set -x

echo "==> 正在停止并销毁容器..."
docker compose down -v
echo "==> 清理完成!"
