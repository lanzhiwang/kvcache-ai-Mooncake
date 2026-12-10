import json
import time
import requests

URL = "http://127.0.0.1:8000/v1/chat/completions"

# 构造长文本合同/规范前缀 (约 3000 Tokens)
COMMON_LONG_DOCUMENT = (
    "[企业内部分布式AI基础设施研发与安全合规指引规范 (2026版)]\n"
    + (
        "第1条: 传输引擎必须实施端到端内存隔离, 避免非对齐段访问引发的总线错误. "
        " 第2条: 分层缓存卸载策略中, CPU DRAM 与 NVMe 本地盘应保持哈希租约单调一致. "
        " 第3条: 所有用于自回归推理的 KV Block 块在生命周期结束时需被显式回收. \n"
    )
    * 50
)

QUERY_1 = f"{COMMON_LONG_DOCUMENT}\n问题 1: 请简要总结第 1 条的内容是什么? "
QUERY_2 = f"{COMMON_LONG_DOCUMENT}\n问题 2: 请简要总结第 2 条关于卸载策略的规定? "


def execute_request(req_id: str, prompt: str):
    print(f"\n{'='*25} 发起请求 [{req_id}] {'='*25}")
    payload = {
        "model": "qwen",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 48,
        "temperature": 0.0,
        "stream": True,
        "user": req_id,
    }

    t_start = time.perf_counter()
    ttft = None
    answer_chunks = []

    with requests.post(URL, json=payload, stream=True) as resp:
        for line in resp.iter_lines():
            if line:
                decoded = line.decode("utf-8")
                if ttft is None and decoded.startswith("data:"):
                    ttft = (time.perf_counter() - t_start) * 1000.0
                if decoded.startswith("data:") and "[DONE]" not in decoded:
                    try:
                        chunk_data = json.loads(decoded[5:])
                        token = chunk_data["choices"][0]["delta"].get("content", "")
                        answer_chunks.append(token)
                    except Exception:
                        pass

    total_cost = (time.perf_counter() - t_start) * 1000.0
    print(f"[{req_id}] 首字延迟 (TTFT)  : {ttft:.2f} ms")
    print(f"[{req_id}] 端到端总时延     : {total_cost:.2f} ms")
    print(f"[{req_id}] 答复摘要         : {''.join(answer_chunks).strip()[:60]}...")
    return ttft


if __name__ == "__main__":
    # 第一次请求: 触发 冷执行 (Prefill on GPU 0 -> P2P to GPU 1 -> 异步入库)
    ttft_cold = execute_request("REQ-COLD-RUN", QUERY_1)

    print("\n等待 2 秒以便观测后台存储沉淀与异步日志完成...")
    time.sleep(2)

    # 第二次请求: 触发 热执行 (命中缓存 -> 跳过 GPU 0 -> 直接 GPU 1 解码)
    ttft_hot = execute_request("REQ-HOT-CACHE-HIT", QUERY_2)

    print(f"\n{'='*20} 性能对比报告 {'='*20}")
    print(f"冷执行 TTFT (含Prefill与P2P)  : {ttft_cold:.2f} ms")
    print(f"热执行 TTFT (跳过Prefill直出) : {ttft_hot:.2f} ms")
    print(
        f"延迟降低幅度                  : {(ttft_cold - ttft_hot) / ttft_cold * 100:.2f}%"
    )
