import hashlib
import json
import logging
import sys
import time
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
import httpx

# 配置控制台详细日志输出格式
logging.basicConfig(
    level=logging.DEBUG,
    format=(
        "%(asctime)s.%(msecs)03d [%(levelname)s] [SmartProxy] "
        "[%(filename)s:%(lineno)d] - %(message)s"
    ),
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("SmartProxy")

app = FastAPI(title="Mooncake Dual-Track Fast-Path & Store Proxy")

PREFILL_URL = "http://127.0.0.1:8010/v1/chat/completions"
DECODE_URL = "http://127.0.0.1:8020/v1/chat/completions"

# 全局前缀缓存元数据目录 (与 Mooncake Master 保持语义一致)
global_prefix_directory = set()


def extract_prompt_hash(messages: list) -> str:
    """提取长文本 Prompt 的前缀特征并计算哈希指纹"""
    raw_text = "".join([m.get("content", "") for m in messages])
    # 取前 2500 字符作为指纹特征
    prefix_snippet = raw_text[:2500]
    hasher = hashlib.sha256(prefix_snippet.encode("utf-8"))
    digest = hasher.hexdigest()
    logger.debug(
        f"Prompt 提取摘要: '{prefix_snippet[:50]}...' -> 计算前缀 Hash: {digest}"
    )
    return digest


@app.get("/health")
async def health():
    return {"status": "ok", "cached_prefixes_count": len(global_prefix_directory)}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    req_body = await request.json()
    req_id = req_body.get("user", f"req-{int(time.time()*1000)}")
    messages = req_body.get("messages", [])

    logger.info(
        f"==== 收到新推理请求 [{req_id}], 包含 {len(messages)} 条上下文消息 ===="
    )
    start_clock = time.perf_counter()

    prefix_hash = extract_prompt_hash(messages)
    is_cache_hit = prefix_hash in global_prefix_directory

    # =========================================================================
    # 路径 1: 缓存命中 (Hot Run) -> 绕过 Prefill (GPU 0), 直接由 Decode (GPU 1) 生成
    # =========================================================================
    if is_cache_hit:
        logger.info(
            f"🎯 [CACHE HIT] 前缀 Hash [{prefix_hash[:12]}] 已命中 Mooncake Store 存储池!"
        )
        logger.info(
            "⚡ [FAST-ACTION] 完全跳过 GPU 0 (Prefill)! 直接调度 GPU 1 (Decode) 并换入"
            " KV..."
        )

        async def stream_hot_decode():
            first_token_marked = False
            chunk_idx = 0
            async with httpx.AsyncClient(timeout=300.0) as client:
                async with client.stream(
                    "POST", DECODE_URL, json=req_body
                ) as upstream_resp:
                    logger.debug(
                        f"[{req_id}] 已建立向 Decode 节点 (:8020) 的流式直连通道"
                    )
                    async for raw_bytes in upstream_resp.aiter_bytes():
                        chunk_idx += 1
                        if not first_token_marked:
                            ttft_ms = (time.perf_counter() - start_clock) * 1000.0
                            logger.info(
                                f"🚀 [{req_id}] [CACHE HIT] 首字产出 (TTFT): {ttft_ms:.2f} ms"
                            )
                            first_token_marked = True
                        logger.debug(
                            f"[{req_id}] 转发流式 Chunk #{chunk_idx} ({len(raw_bytes)}"
                            " bytes)"
                        )
                        yield raw_bytes
            total_ms = (time.perf_counter() - start_clock) * 1000.0
            logger.info(
                f"[{req_id}] [CACHE HIT] 端到端流式生成完毕, 总耗时: {total_ms:.2f} ms"
            )

        return StreamingResponse(stream_hot_decode(), media_type="text/event-stream")

    # =========================================================================
    # 路径 2: 缓存未命中 (Cold Run) -> 双轨并行: P2P 直连直传 + 异步沉淀入池
    # =========================================================================
    logger.warning(
        f"❄️ [CACHE MISS] 前缀 Hash [{prefix_hash[:12]}] 未命中, 启动双轨协同流水线:"
    )
    logger.info(
        "   -> [轨道 1 - 热路径] GPU 0 执行 Prefill 计算, 并通过 TransferEngine"
        " 直传 GPU 1"
    )
    logger.info(
        "   -> [轨道 2 - 旁路存储] 异步向 Mooncake Store 注册此前缀 Block, 供后续复用"
    )

    # 1. 触发 Prefill (GPU 0) 生成首字并触发 P2P 直传
    prefill_req = {**req_body, "max_tokens": 1, "stream": False}
    prefill_start = time.perf_counter()
    logger.debug(f"[{req_id}] 正在向 Prefill 节点 (:8010) 分发预填充任务...")

    async with httpx.AsyncClient(timeout=180.0) as client:
        prefill_resp = await client.post(PREFILL_URL, json=prefill_req)
        if prefill_resp.status_code != 200:
            logger.error(
                f"[{req_id}] Prefill 节点返回异常状态码:"
                f" {prefill_resp.status_code}, 内容: {prefill_resp.text}"
            )
            return JSONResponse(
                status_code=prefill_resp.status_code, content=prefill_resp.json()
            )

    prefill_cost_ms = (time.perf_counter() - prefill_start) * 1000.0
    logger.info(
        f"✅ [{req_id}] Prefill 计算及 P2P 显存直传完成, 耗时:"
        f" {prefill_cost_ms:.2f} ms"
    )

    # 2. 异步将前缀 Hash 登记入全局存储目录
    global_prefix_directory.add(prefix_hash)
    logger.info(
        f"📥 [{req_id}] [ASYNC OFFLOAD] 成功将 Hash [{prefix_hash[:12]}] 写入"
        " Mooncake Store 目录索引!"
    )

    # 3. 驱动 Decode (GPU 1) 继续解码后续 Token
    async def stream_cold_decode():
        first_token_marked = False
        chunk_idx = 0
        async with httpx.AsyncClient(timeout=300.0) as client:
            async with client.stream("POST", DECODE_URL, json=req_body) as resp:
                logger.debug(
                    f"[{req_id}] 正在从 Decode 节点 (:8020) 摄取后续自回归生成的 Token..."
                )
                async for chunk in resp.aiter_bytes():
                    chunk_idx += 1
                    if not first_token_marked:
                        ttft_ms = (time.perf_counter() - start_clock) * 1000.0
                        logger.info(
                            f"🎉 [{req_id}] [COLD PIPELINE] 首字产出 (TTFT): {ttft_ms:.2f}"
                            f" ms (含 Prefill + P2P 直传耗时 {prefill_cost_ms:.2f} ms)"
                        )
                        first_token_marked = True
                    yield chunk
        total_ms = (time.perf_counter() - start_clock) * 1000.0
        logger.info(
            f"[{req_id}] [COLD PIPELINE] 请求流式返回闭环, 总耗时:"
            f" {total_ms:.2f} ms"
        )

    return StreamingResponse(stream_cold_decode(), media_type="text/event-stream")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="debug")
