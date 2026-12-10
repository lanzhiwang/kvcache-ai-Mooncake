import json
import time
import requests

URL_A = "http://127.0.0.1:8010/v1/chat/completions"
URL_B = "http://127.0.0.1:8020/v1/chat/completions"

# 构造约 3000~4000 Token 的长文本白皮书上下文
DOCUMENT_PREFIX = (
    "[2026年度企业安全合规白皮书与保密指南]\n"
    + (
        "条款1.0: 所有涉及多模态模型与分布式KV缓存的数据流动必须经过严格的TLS与RDMA传输鉴权. "
        " 条款2.0: 对于驻留于共享内存段中的张量块, 必须实行基于Token哈希的严格租户隔离. "
        " 条款3.0: 生产系统严禁将明文敏感信息存储于非易失性介质中, 内存卸载操作必须在租约超时后执行原子清空. \n"
    )
    * 50
)

# 用户 1 的提问
PROMPT_USER1 = f"{DOCUMENT_PREFIX}\n用户1提问: 请根据上述条款1.0, 说明RDMA传输的要求? "

# 用户 2 的提问(使用完全一样的前缀, 但问题不同)
PROMPT_USER2 = f"{DOCUMENT_PREFIX}\n用户2提问: 请根据上述条款3.0, 说明内存卸载的要求? "


def call_instance(name: str, url: str, prompt: str):
    print(f"\n================ 发起请求至 [{name}] ================")
    payload = {
        "model": "qwen",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 64,
        "temperature": 0.0,
        "stream": True,
    }

    start_time = time.time()
    ttft = None
    generated_text = ""

    with requests.post(url, json=payload, stream=True) as r:
        for line in r.iter_lines():
            if line:
                line_str = line.decode("utf-8")
                if ttft is None and line_str.startswith("data:"):
                    ttft = (time.time() - start_time) * 1000.0
                if line_str.startswith("data:") and "[DONE]" not in line_str:
                    try:
                        data = json.loads(line_str[5:])
                        content = data["choices"][0]["delta"].get("content", "")
                        generated_text += content
                    except Exception:
                        pass

    total_latency = (time.time() - start_time) * 1000.0
    print(f"[{name}] 首字延迟 (TTFT)  : {ttft:.2f} ms")
    print(f"[{name}] 端到端总延迟     : {total_latency:.2f} ms")
    print(f"[{name}] 答复截取         : {generated_text.strip()[:60]}...")
    return ttft


if __name__ == "__main__":
    print(">>> 场景验证: 跨实例长上下文 KV Cache 共享复用")

    # 1. 实例 A 处理用户 1(冷启动: 执行全量长文本 Prefill, 并把 KV 存入 Mooncake)
    ttft_a = call_instance("实例 A (GPU 0)", URL_A, PROMPT_USER1)

    print("\n>>> 等待 2 秒让异步 KV 元数据注册同步至 Mooncake Store...")
    time.sleep(2)

    # 2. 实例 B 处理用户 2(跨实例热命中: 从 Mooncake Store 换入已有 KV, 直接跳过长文本 Prefill)
    ttft_b = call_instance("实例 B (GPU 1)", URL_B, PROMPT_USER2)

    print("\n================== 结果分析 ==================")
    print(f"实例 A (未命中缓存, 从头 Prefill) TTFT: {ttft_a:.2f} ms")
    print(f"实例 B (跨实例命中 Mooncake 缓存) TTFT: {ttft_b:.2f} ms")
    speedup = (ttft_a - ttft_b) / ttft_a * 100
    print(f"TTFT 降低幅度: {speedup:.1f}%")
