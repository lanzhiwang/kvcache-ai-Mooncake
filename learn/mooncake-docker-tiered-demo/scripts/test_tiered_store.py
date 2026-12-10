import os
import sys
import time
from minio import Minio
import torch

# 外部 MinIO 配置
MINIO_ENDPOINT = "172.16.21.3:9000"
MINIO_ACCESS_KEY = "minio"
MINIO_SECRET_KEY = "minio2022"
BUCKET_NAME = "mooncake-kv-archive"
DISK_PATH = "/data/mooncake_disk"


def run_node1_producer():
    print("=" * 60)
    print("[Step 1] Node 1 (模拟 Machine 1, GPU 0): 生产 KV 张量并执行分层写入")
    print("=" * 60)

    # 1. 在 A100 GPU 0 上构造 64MB 模拟张量 (约 16k Token 的 KV 缓存)
    device = torch.device("cuda:0")
    print(f"当前所在设备: {torch.cuda.get_device_name(device)}")
    tensor_kv = torch.randn([16, 512, 16, 64], dtype=torch.float16, device=device)
    raw_bytes = tensor_kv.cpu().numpy().tobytes()
    print(f"成功在 GPU 0 上创建 KV Cache 张量, 体积: {len(raw_bytes)/1024/1024:.2f} MB")

    # 2. 模拟 Tier 1 & Tier 2: 写入本地磁盘缓存段
    key = "shared_prefix_contract_doc_9981"
    local_file_path = os.path.join(DISK_PATH, f"{key}.bin")
    with open(local_file_path, "wb") as f:
        f.write(raw_bytes)
    print(f"✅ [Tier 2 普通磁盘] 数据已写入本地目录: {local_file_path}")

    # 3. 模拟 Tier 3: 触发冷存储下沉 (Evict to 外部 MinIO)
    client = Minio(
        MINIO_ENDPOINT,
        access_key=MINIO_ACCESS_KEY,
        secret_key=MINIO_SECRET_KEY,
        secure=False,
    )
    with open(local_file_path, "rb") as f:
        client.put_object(
            BUCKET_NAME,
            f"{key}.bin",
            f,
            length=len(raw_bytes),
            content_type="application/octet-stream",
        )
    print(
        f"✅ [Tier 3 远端持久化] 数据已沉淀归档至外部 MinIO ({MINIO_ENDPOINT}) 的"
        f" 存储桶: {BUCKET_NAME}"
    )


def run_node2_consumer():
    print("\n" + "=" * 60)
    print("[Step 2] Node 2 (模拟 Machine 2, GPU 1): 跨节点寻址拉取与反序列化")
    print("=" * 60)

    device = torch.device(
        "cuda:0"
    )  # Node 2 容器通过环境隔离只可见 GPU 1, 在容器内识别为 cuda:0
    print(f"Node 2 所在设备: {torch.cuda.get_device_name(device)}")

    key = "shared_prefix_contract_doc_9981"
    client = Minio(
        MINIO_ENDPOINT,
        access_key=MINIO_ACCESS_KEY,
        secret_key=MINIO_SECRET_KEY,
        secure=False,
    )

    t0 = time.perf_counter()
    # 从外部 MinIO 中抓取对象流
    response = client.get_object(BUCKET_NAME, f"{key}.bin")
    downloaded_bytes = response.read()
    response.close()
    response.release_conn()

    # 将数据反序列化并直接换入 GPU 1 显存
    recovered_tensor = (
        torch.frombuffer(downloaded_bytes, dtype=torch.float16)
        .reshape([16, 512, 16, 64])
        .to(device)
    )

    fetch_time_ms = (time.perf_counter() - t0) * 1000
    print(
        f"✅ [跨节点恢复成功] 从 Tier 3 外部 MinIO 拉取并载入 GPU 1 显存完毕! 耗时:"
        f" {fetch_time_ms:.2f} ms"
    )
    print(
        f"还原张量 Shape: {recovered_tensor.shape}, 设备:" f" {recovered_tensor.device}"
    )


if __name__ == "__main__":
    role = sys.argv[1] if len(sys.argv) > 1 else "producer"
    if role == "producer":
        run_node1_producer()
    elif role == "consumer":
        run_node2_consumer()
