#!/usr/bin/env bash
echo "==> 停止并清理容器..."
docker compose down -v
echo "==> 清理完成!"
