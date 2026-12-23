"""
Mooncake 独立 Store 节点跨节点 KV Cache 传输验证脚本(REST API 模式)

功能说明:
    模拟真实大模型推理中的 PD 分离(Prefill-Decode Disaggregation)场景:
    1. [阶段 1 - Prefill 写入]:
       构造多层模拟 FP16 KV Cache 张量, 通过 HTTP PUT (/api/put) 写入 Store Node P (8081).
       Store Node P 会将张量数据写入自身贡献的 DRAM 存储段, 并向 mooncake_master 注册 Key 元数据.
    2. [阶段 2 - Decode 拉取]:
       模拟 Decode 节点通过 HTTP GET (/api/exist & /api/get) 向 Store Node D (8082) 请求相同的 Key.
       Store Node D 本地不存在该数据, 因此会向 mooncake_master 查询副本所在节点 (172.25.0.21),
       再向 http-metadata-server 查询传输端点描述, 最后通过底层 TransferEngine (TCP)
       跨容器将数据从 Store Node P 拉取到 Store Node D, 并返回给调用方完成一致性校验.

注意:
    由于 REST /api/put 接口接收 JSON 格式的文本负载, 二进制张量需要经过 Base64 编码.
    若需要无编码损耗的原生二进制零拷贝传输, 请使用 test_zerocopy_kv_transfer.py.
"""

import base64
import hashlib
import json
import logging
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Dict, Tuple

# ==============================================================================
# 1. 全局日志配置(输出毫秒级时间戳、模块、行号与全量调试细节)
# ==============================================================================
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s.%(msecs)03d [%(levelname)-7s] [REST-PD-Demo] [%(funcName)s:%(lineno)d] - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("MooncakeRESTDemo")

# ==============================================================================
# 2. 集群服务地址与模拟模型配置(支持环境变量覆盖)
# ==============================================================================
STORE_P_URL = os.getenv("STORE_P_URL", "http://172.25.0.21:8081")
STORE_D_URL = os.getenv("STORE_D_URL", "http://172.25.0.22:8082")

# 模拟 Transformer 层数与张量形状: [2(K+V), 8(num_kv_heads), 64(block_size), 128(head_dim)]
NUM_LAYERS = int(os.getenv("DEMO_NUM_LAYERS", "8"))
TENSOR_SHAPE = [2, 8, 64, 128]
TENSOR_DTYPE = "float16"
# float16 每个元素占 2 字节 => 2 * 8 * 64 * 128 * 2 = 262,144 Bytes (256 KB)
BYTES_PER_LAYER = 2 * 8 * 64 * 128 * 2


def http_put_json(
    url: str, key: str, value_str: str
) -> Tuple[int, Dict[str, str], str, float]:
    """
    向 Mooncake Store REST 服务发送 PUT /api/put 请求写入对象.

    Args:
        url: 目标 PUT 接口地址, 例如 http://172.25.0.21:8081/api/put
        key: 全局唯一的 KV Block 键名
        value_str: 字符串形式的值(此处为包含张量元数据与 Base64 数据的 JSON 字符串)

    Returns:
        (HTTP 状态码, 响应头字典, 响应体文本, 请求耗时毫秒)
    """
    payload_dict = {"key": key, "value": value_str}
    payload_bytes = json.dumps(payload_dict).encode("utf-8")

    logger.debug(
        f"准备发起 HTTP PUT -> URL={url} | Key={key} | HTTP Payload 总大小="
        f"{len(payload_bytes)} Bytes ({len(payload_bytes) / 1024:.2f} KB)"
    )

    req = urllib.request.Request(
        url,
        data=payload_bytes,
        method="PUT",
        headers={"Content-Type": "application/json"},
    )

    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp_body = resp.read().decode("utf-8")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            headers_dict = dict(resp.headers.items())
            logger.debug(
                f"HTTP PUT 完成 <- Status={resp.status} | 耗时={elapsed_ms:.2f} ms | "
                f"Headers={headers_dict} | Body={resp_body!r}"
            )
            return resp.status, headers_dict, resp_body, elapsed_ms
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        logger.error(f"HTTP PUT 返回错误状态码: {e.code} {e.reason} | Body={err_body}")
        raise
    except urllib.error.URLError as e:
        logger.error(f"HTTP PUT 网络连接失败 ({url}): {e.reason}")
        raise


def http_get_bytes(url: str) -> Tuple[int, Dict[str, str], bytes, float]:
    """
    向 Mooncake Store REST 服务发送 GET 请求(用于 /api/exist 或 /api/get).

    Args:
        url: 目标 GET 接口地址

    Returns:
        (HTTP 状态码, 响应头字典, 原始响应字节流, 请求耗时毫秒)
    """
    logger.debug(f"准备发起 HTTP GET -> URL={url}")
    req = urllib.request.Request(url, method="GET")

    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw_bytes = resp.read()
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            headers_dict = dict(resp.headers.items())
            logger.debug(
                f"HTTP GET 完成 <- Status={resp.status} | 接收字节={len(raw_bytes)} Bytes "
                f"({len(raw_bytes) / 1024:.2f} KB) | 耗时={elapsed_ms:.2f} ms | "
                f"Headers={headers_dict}"
            )
            return resp.status, headers_dict, raw_bytes, elapsed_ms
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        logger.error(f"HTTP GET 返回错误状态码: {e.code} {e.reason} | Body={err_body}")
        raise
    except urllib.error.URLError as e:
        logger.error(f"HTTP GET 网络连接失败 ({url}): {e.reason}")
        raise


def main():
    logger.info("=" * 80)
    logger.info("启动 Mooncake 独立 Store 节点跨容器 KV Cache 传输验证 (REST 模式)")
    logger.info("=" * 80)
    logger.info(f"配置参数: STORE_P_URL={STORE_P_URL} | STORE_D_URL={STORE_D_URL}")
    logger.info(
        f"张量规格: NUM_LAYERS={NUM_LAYERS} | SHAPE={TENSOR_SHAPE} | "
        f"DTYPE={TENSOR_DTYPE} | 单层原始大小={BYTES_PER_LAYER / 1024:.2f} KB"
    )

    # 使用时间戳构造本次模拟推理的唯一 Request ID, 防止触发 Mooncake Write-Once Key 冲突
    req_id = f"req_{int(time.time() * 1000)}"
    sent_hashes: Dict[str, str] = {}
    total_wire_put_bytes = 0
    total_wire_get_bytes = 0
    put_latencies = []
    get_latencies = []

    # --------------------------------------------------------------------------
    # 阶段 1: Prefill 侧向 Store Node P (8081) 写入多层级 KV Cache
    # --------------------------------------------------------------------------
    logger.info("-" * 80)
    logger.info(
        f"[阶段 1] 模拟 Prefill 节点写入多层级 KV Cache -> {STORE_P_URL} (ReqID={req_id})"
    )
    logger.info("-" * 80)

    t_put_phase_start = time.perf_counter()

    for layer_idx in range(NUM_LAYERS):
        kv_key = f"{req_id}_layer_{layer_idx}_kv_block"

        # 1.1 生成随机二进制字节, 模拟算子产出的 FP16 KV Cache 显存数据
        t_gen_start = time.perf_counter()
        raw_tensor_bytes = os.urandom(BYTES_PER_LAYER)
        tensor_sha256 = hashlib.sha256(raw_tensor_bytes).hexdigest()
        sent_hashes[kv_key] = tensor_sha256

        # 1.2 将张量元信息与 Base64 编码体打包为信封 JSON
        b64_str = base64.b64encode(raw_tensor_bytes).decode("ascii")
        tensor_envelope = json.dumps(
            {
                "req_id": req_id,
                "layer": layer_idx,
                "shape": TENSOR_SHAPE,
                "dtype": TENSOR_DTYPE,
                "raw_bytes": BYTES_PER_LAYER,
                "sha256": tensor_sha256,
                "data_b64": b64_str,
            }
        )
        gen_cost_ms = (time.perf_counter() - t_gen_start) * 1000.0
        envelope_size = len(tensor_envelope.encode("utf-8"))
        total_wire_put_bytes += envelope_size

        logger.debug(
            f"[Layer {layer_idx}] 构造张量完成: Key={kv_key} | 原始大小={BYTES_PER_LAYER} B | "
            f"信封编码后={envelope_size} B (膨胀率 {envelope_size / BYTES_PER_LAYER:.2f}x) | "
            f"生成耗时={gen_cost_ms:.2f} ms | SHA256={tensor_sha256}"
        )

        # 1.3 调用 Store Node P 的 /api/put 接口写入全局缓存池
        status, _, resp_body, http_ms = http_put_json(
            f"{STORE_P_URL}/api/put", kv_key, tensor_envelope
        )
        put_latencies.append(http_ms)
        throughput_mb_s = (envelope_size / (1024 * 1024)) / max(http_ms / 1000.0, 1e-6)

        logger.info(
            f"[P -> Store Node P:8081] Layer {layer_idx}/{NUM_LAYERS - 1} 写入成功 | "
            f"Key={kv_key} | HTTP={status} | Resp={resp_body.strip()} | "
            f"耗时={http_ms:.2f} ms | 吞吐={throughput_mb_s:.2f} MB/s | SHA256={tensor_sha256[:16]}..."
        )

    put_phase_ms = (time.perf_counter() - t_put_phase_start) * 1000.0
    logger.info(
        f"--> [阶段 1 完成] 全部 {NUM_LAYERS} 层 KV 写入完成 | "
        f"总原始体积={NUM_LAYERS * BYTES_PER_LAYER / (1024 * 1024):.2f} MB | "
        f"总网络传输={total_wire_put_bytes / (1024 * 1024):.2f} MB | "
        f"端到端总耗时={put_phase_ms:.2f} ms"
    )

    # --------------------------------------------------------------------------
    # 阶段 2: Decode 侧向 Store Node D (8082) 跨节点拉取并校验 KV Cache
    # --------------------------------------------------------------------------
    logger.info("-" * 80)
    logger.info(f"[阶段 2] 模拟 Decode 节点跨节点拉取 KV Cache <- {STORE_D_URL}")
    logger.info(
        "说明: Store Node D 本地无此数据, 将通过 Master + Metadata Server 从 Store Node P 拉取"
    )
    logger.info("-" * 80)

    t_get_phase_start = time.perf_counter()

    for layer_idx in range(NUM_LAYERS):
        kv_key = f"{req_id}_layer_{layer_idx}_kv_block"

        # 2.1 先通过 /api/exist/{key} 探测集群 Master 是否已记录该副本
        exist_status, _, exist_raw, exist_ms = http_get_bytes(
            f"{STORE_D_URL}/api/exist/{kv_key}"
        )
        exist_str = exist_raw.decode("utf-8").strip()
        logger.debug(
            f"[Layer {layer_idx}] /api/exist 探测结果: HTTP={exist_status} | "
            f"Body={exist_str} | 耗时={exist_ms:.2f} ms"
        )

        # 2.2 通过 /api/get/{key} 触发跨节点数据拉取
        #     (底层: Store D 向 Master GetReplicaList -> 向 Metadata Server 查建链参数 -> TransferEngine TCP Pull)
        get_status, _, raw_resp_bytes, get_ms = http_get_bytes(
            f"{STORE_D_URL}/api/get/{kv_key}"
        )
        get_latencies.append(get_ms)
        total_wire_get_bytes += len(raw_resp_bytes)

        # 2.3 解析信封并还原二进制 KV 张量, 执行 SHA256 逐字节一致性校验
        t_decode_start = time.perf_counter()
        envelope = json.loads(raw_resp_bytes.decode("utf-8"))
        recovered_bytes = base64.b64decode(envelope["data_b64"])
        recovered_sha256 = hashlib.sha256(recovered_bytes).hexdigest()
        decode_ms = (time.perf_counter() - t_decode_start) * 1000.0

        expected_sha256 = sent_hashes[kv_key]
        if recovered_sha256 != expected_sha256:
            logger.critical(
                f"❌ 数据一致性校验失败! Key={kv_key} | "
                f"Expected={expected_sha256} != Actual={recovered_sha256}"
            )
            raise AssertionError(f"Checksum mismatch for {kv_key}")

        throughput_mb_s = (len(raw_resp_bytes) / (1024 * 1024)) / max(
            get_ms / 1000.0, 1e-6
        )
        logger.info(
            f"[D <- Store Node D:8082] Layer {layer_idx}/{NUM_LAYERS - 1} 拉取并校验成功 ✅ | "
            f"Key={kv_key} | Exist={exist_str} | 还原大小={len(recovered_bytes) / 1024:.0f} KB | "
            f"Shape={envelope['shape']} | 网络耗时={get_ms:.2f} ms (解码校验={decode_ms:.2f} ms) | "
            f"吞吐={throughput_mb_s:.2f} MB/s | SHA256={recovered_sha256[:16]}..."
        )

    get_phase_ms = (time.perf_counter() - t_get_phase_start) * 1000.0

    # --------------------------------------------------------------------------
    # 阶段 3: 输出完整性能汇总报告
    # --------------------------------------------------------------------------
    avg_put = sum(put_latencies) / len(put_latencies)
    avg_get = sum(get_latencies) / len(get_latencies)
    overall_put_bw = (total_wire_put_bytes / (1024 * 1024)) / max(
        sum(put_latencies) / 1000.0, 1e-6
    )
    overall_get_bw = (total_wire_get_bytes / (1024 * 1024)) / max(
        sum(get_latencies) / 1000.0, 1e-6
    )

    logger.info("=" * 80)
    logger.info("[验证汇总报告]全链路校验 100% 通过 ✅")
    logger.info(f"  * Request ID: {req_id}")
    logger.info(
        f"  * 处理层数 / 总大小: {NUM_LAYERS} 层 / 原始 {NUM_LAYERS * BYTES_PER_LAYER / (1024 * 1024):.2f} MB"
    )
    logger.info(
        f"  * 阶段 1 (P 写入): 总耗时={put_phase_ms:.2f} ms | "
        f"单层均值={avg_put:.2f} ms (Min={min(put_latencies):.2f}, Max={max(put_latencies):.2f}) | "
        f"纯传输平均带宽={overall_put_bw:.2f} MB/s"
    )
    logger.info(
        f"  * 阶段 2 (D 跨节点拉取): 总耗时={get_phase_ms:.2f} ms | "
        f"单层均值={avg_get:.2f} ms (Min={min(get_latencies):.2f}, Max={max(get_latencies):.2f}) | "
        f"纯传输平均带宽={overall_get_bw:.2f} MB/s"
    )
    logger.info("=" * 80)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logger.exception(f"执行过程中发生未捕获异常: {exc}")
        sys.exit(1)
