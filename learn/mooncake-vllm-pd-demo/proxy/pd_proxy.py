"""
Mooncake PD 分离式推理调度代理 (Disaggregated Proxy)

核心职责与交互机制:

1. 接收客户端的标准 OpenAI 协议请求.

2. Prefill 阶段调度:

   - 将原始 Prompt 发送给 Prefill 实例 (Node 2, :8010).

   - 显式设置 `max_tokens=1` 且非流式, 促使 Prefill 节点专注计算 Prompt Attention,
     将生成的全量 KV Cache 注册并写入 Mooncake 分布式内存池/传输队列.

3. Decode 阶段调度:

   - 将完整请求转发给 Decode 实例 (Node 3, :8020).

   - Decode 节点的 vLLM 引擎通过 MooncakeConnector 自动从 Mooncake 远端拉取
     该请求对应的 KV Cache, 直接跳过本地 Prefill, 进入自回归解码(逐字生成).

4. 统计并输出关键性能指标: 首字时延 (TTFT)、Prefill 耗时、Decode 耗时及总吞吐表现.

"""

import json
import logging
import sys
import time
import uuid
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
import httpx

# ==========================================
# 1. 日志格式化与系统配置
# ==========================================
LOG_FORMAT = "%(asctime)s.%(msecs)03d [%(levelname)s] [%(name)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

logging.basicConfig(
    level=logging.INFO,
    format=LOG_FORMAT,
    datefmt=DATE_FORMAT,
    handlers=[logging.StreamHandler(sys.stdout)],
)

logger = logging.getLogger("PDProxy")

app = FastAPI(
    title="Mooncake PD Disaggregated Proxy",
    description="Prefill/Decode 分离式推理负载调度器",
    version="1.0.0",
)

# 目标上游节点配置
PREFILL_URL = "http://127.0.0.1:8010/v1/chat/completions"
DECODE_URL = "http://127.0.0.1:8020/v1/chat/completions"


# ==========================================
# 2. 健康检查探针
# ==========================================
@app.get("/health")
async def health():
    """Kubernetes/Docker 容器健康检查接口"""
    logger.debug("Received health check probe.")
    return {"status": "ok", "role": "disaggregated_proxy"}


# ==========================================
# 3. 核心路由: Chat Completions
# ==========================================
@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    # 生成唯一请求追踪 ID, 便于高并发下关联多阶段日志
    req_id = request.headers.get("x-request-id", f"req-{uuid.uuid4().hex[:8]}")
    req_start_time = time.time()

    try:
        body = await request.json()
    except Exception as e:
        logger.error(f"[{req_id}] 无法解析客户端请求 JSON: {e}")
        return JSONResponse(status_code=400, content={"error": "Invalid JSON body"})

    model = body.get("model", "unknown")
    messages = body.get("messages", [])
    is_stream = body.get("stream", False)
    max_tokens = body.get("max_tokens", "default")

    logger.info(
        f"[{req_id}] 收到推理请求 | Model: {model} | Messages Count:"
        f" {len(messages)} | Stream: {is_stream} | Max Tokens: {max_tokens}"
    )

    # ----------------------------------------------------
    # 第一阶段: Prefill (预填充计算与 KV Cache 注入 Mooncake)
    # ----------------------------------------------------
    # 原理: 向 Prefill 节点发送 Prompt, 强制限定 max_tokens=1 和 stream=False.
    # Prefill 节点的 vLLM 仅运行一次前向计算(生成首个 Token 并构建整段 Prompt 的 KV Cache),
    # 随后底层的 MooncakeConnector 触发将 KV Cache 块传输/注册到 Mooncake 存储池.
    prefill_start_time = time.time()
    prefill_payload = {**body, "max_tokens": 1, "stream": False}

    logger.info(
        f"[{req_id}] >>> [Step 1/2] 正在向 Prefill 节点分发任务 ->" f" {PREFILL_URL}"
    )

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            prefill_resp = await client.post(PREFILL_URL, json=prefill_payload)

        prefill_duration_ms = (time.time() - prefill_start_time) * 1000.0

        if prefill_resp.status_code != 200:
            logger.error(
                f"[{req_id}] Prefill 节点执行异常! HTTP {prefill_resp.status_code} |"
                f" 响应: {prefill_resp.text}"
            )
            return JSONResponse(
                status_code=prefill_resp.status_code, content=prefill_resp.json()
            )

        logger.info(
            f"[{req_id}] <<< [Step 1/2] Prefill 阶段完成! 耗时:"
            f" {prefill_duration_ms:.2f}ms | KV Cache 已由 Node2 写入 Mooncake"
        )

    except httpx.RequestError as exc:
        logger.error(
            f"[{req_id}] 连接 Prefill 节点通信失败: {exc} (请检查 Node2 :8010"
            " 是否存活)"
        )
        return JSONResponse(
            status_code=502,
            content={"error": f"Prefill node unavailable: {str(exc)}"},
        )

    # ----------------------------------------------------
    # 第二阶段: Decode (自回归逐字生成)
    # ----------------------------------------------------
    # 原理: 将原始请求发送给 Decode 节点. Decode 节点的 vLLM 在调度该任务时,
    # 会通过 MooncakeConnector 查询并利用 RDMA/TCP 零拷贝拉取 Node2 刚刚准备好的 KV Cache,
    # 从而直接跳过 Prefill, 立刻开始生成后续 Token.
    decode_start_time = time.time()
    logger.info(
        f"[{req_id}] >>> [Step 2/2] 正在向 Decode 节点分发任务 ->" f" {DECODE_URL}"
    )

    # ====== 场景 A: 客户端需要流式响应 (stream=True) ======
    if is_stream:

        async def stream_generator():
            first_token_received = False
            chunk_count = 0
            total_bytes = 0

            try:
                async with httpx.AsyncClient(timeout=300.0) as client:
                    async with client.stream("POST", DECODE_URL, json=body) as response:
                        if response.status_code != 200:
                            error_body = await response.aread()
                            logger.error(
                                f"[{req_id}] Decode 节点返回错误: HTTP {response.status_code}"
                                f" | {error_body.decode()}"
                            )
                            yield (
                                b"data: "
                                + json.dumps(
                                    {
                                        "error": (
                                            f"Decode error HTTP {response.status_code}:"
                                            f" {error_body.decode()}"
                                        )
                                    }
                                ).encode()
                                + b"\n\n"
                            )
                            return

                        async for chunk in response.aiter_bytes():
                            # 记录首字生成时延 (TTFT: Time To First Token)
                            if not first_token_received and chunk.strip():
                                ttft_ms = (time.time() - req_start_time) * 1000.0
                                decode_delay_ms = (
                                    time.time() - decode_start_time
                                ) * 1000.0
                                logger.info(
                                    f"[{req_id}] ★ 首字到达 (TTFT): {ttft_ms:.2f}ms (其中"
                                    f" Prefill: {prefill_duration_ms:.2f}ms, Decode 准备与首字:"
                                    f" {decode_delay_ms:.2f}ms)"
                                )
                                first_token_received = True

                            chunk_count += 1
                            total_bytes += len(chunk)
                            yield chunk

                total_req_time_ms = (time.time() - req_start_time) * 1000.0
                logger.info(
                    f"[{req_id}] <<< [Step 2/2] 流式请求传输完毕 | 总耗时:"
                    f" {total_req_time_ms:.2f}ms | 接收 Chunks: {chunk_count} | 传输数据量:"
                    f" {total_bytes} bytes"
                )

            except httpx.RequestError as exc:
                logger.error(f"[{req_id}] Decode 流式传输中断异常: {exc}")
                yield (
                    b"data: "
                    + json.dumps(
                        {"error": f"Decode stream interrupted: {str(exc)}"}
                    ).encode()
                    + b"\n\n"
                )

        return StreamingResponse(
            stream_generator(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},  # 禁用 Nginx 等前置代理的缓存
        )

    # ====== 场景 B: 客户端非流式请求 (stream=False) ======
    else:
        try:
            async with httpx.AsyncClient(timeout=300.0) as client:
                decode_resp = await client.post(DECODE_URL, json=body)

            decode_duration_ms = (time.time() - decode_start_time) * 1000.0
            total_req_time_ms = (time.time() - req_start_time) * 1000.0

            if decode_resp.status_code != 200:
                logger.error(
                    f"[{req_id}] Decode 节点执行异常! HTTP {decode_resp.status_code} |"
                    f" 响应: {decode_resp.text}"
                )
                return JSONResponse(
                    status_code=decode_resp.status_code, content=decode_resp.json()
                )

            resp_json = decode_resp.json()
            usage = resp_json.get("usage", {})
            completion_tokens = usage.get("completion_tokens", "N/A")

            logger.info(
                f"[{req_id}] <<< [Step 2/2] 非流式请求完成 | Decode 耗时:"
                f" {decode_duration_ms:.2f}ms | 总响应耗时: {total_req_time_ms:.2f}ms"
                f" | 生成 Tokens: {completion_tokens}"
            )

            return JSONResponse(status_code=200, content=resp_json)

        except httpx.RequestError as exc:
            logger.error(f"[{req_id}] 连接 Decode 节点通信失败: {exc}")
            return JSONResponse(
                status_code=502,
                content={"error": f"Decode node unavailable: {str(exc)}"},
            )


# ==========================================
# 4. 服务入口
# ==========================================
if __name__ == "__main__":
    import uvicorn

    logger.info(
        "Starting Mooncake PD Proxy Server on 0.0.0.0:8000 "
        f"(Prefill Node: {PREFILL_URL}, Decode Node: {DECODE_URL})"
    )
    uvicorn.run(app, host="0.0.0.0", port=8000, access_log=False)
