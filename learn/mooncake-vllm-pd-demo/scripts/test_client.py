import json
import time
import requests

URL = "http://127.0.0.1:8000/v1/chat/completions"

# 构造一个 500+ 字的长系统提示词模拟长文本场景
LONG_PROMPT = "请详细分析经典分布式一致性协议 Paxos 与 Raft 的核心差异." * 15

payload = {
    "model": "qwen",
    "messages": [
        {"role": "system", "content": "你是一位分布式系统架构专家."},
        {"role": "user", "content": f"{LONG_PROMPT}\n请用简明的语言进行总结."},
    ],
    "max_tokens": 128,
    "temperature": 0.0,
    "stream": True,
}


def send_request(req_id: int):
    print(f"\n================ 发起请求 {req_id} ================")
    start_time = time.time()
    ttft = None
    response_text = ""

    with requests.post(URL, json=payload, stream=True) as r:
        for line in r.iter_lines():
            if line:
                line_str = line.decode("utf-8")
                if ttft is None and line_str.startswith("data:"):
                    ttft = (time.time() - start_time) * 1000.0
                if line_str.startswith("data:") and "[DONE]" not in line_str:
                    try:
                        data = json.loads(line_str[5:])
                        delta = data["choices"][0]["delta"].get("content", "")
                        response_text += delta
                    except Exception:
                        pass

    total_cost = (time.time() - start_time) * 1000.0
    print(f"首字延迟 (TTFT)  : {ttft:.2f} ms")
    print(f"总耗时 (Latency): {total_cost:.2f} ms")
    print(f"生成文本截取    : {response_text[:80]}...")


if __name__ == "__main__":
    # 第 1 次调用(冷启动: Prefill 计算 + Mooncake 传输)
    send_request(1)

    # 等待 1 秒
    time.sleep(1)

    # 第 2 次调用(相同 Prompt: 命中 KV Cache 缓存, 跳过全量计算)
    send_request(2)
