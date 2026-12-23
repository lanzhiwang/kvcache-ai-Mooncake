#!/usr/bin/env bash
echo "==> 停止并清理所有 Mooncake 容器与网络..."
docker compose down -v
echo "==> 清理完成!"
