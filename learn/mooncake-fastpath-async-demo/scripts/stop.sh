#!/usr/bin/env bash
echo "==> 正在下线所有 Mooncake 和 vLLM 调试容器..."
docker compose down -v
echo "==> 清理完成!"
