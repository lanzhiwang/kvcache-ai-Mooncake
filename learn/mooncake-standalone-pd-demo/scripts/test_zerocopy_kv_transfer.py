"""
Mooncake 原生零拷贝二进制 KV Cache 传输验证脚本(MooncakeDistributedStore API 模式)

功能说明:
    模拟真实 vLLM/SGLang 引擎在 PD 分离下的底层零拷贝内存行为:
    1. P-Worker (172.25.0.31) 与 D-Worker (172.25.0.32) 均以纯客户端身份接入集群
       (global_segment_size = 0, 不贡献内存空间, 所有数据存放于 store-node-p 和 store-node-d 提供的缓存池).
    2. [Prefill 阶段 (put_from)]:
       使用 ctypes 分配连续的非托管物理内存块模拟 FP16 KV 张量, 调用 register_buffer() 注册内存地址,
       通过 put_from() 直接将指针指向的二进制内存块零拷贝推送到集群缓存池中.
    3. [Decode 阶段 (get_into)]:
       预分配相同大小的连续接收内存缓冲区并 register_buffer() 注册,
       调用 get_into() 直接将远程缓存池中的分片零拷贝拉取到该物理内存地址中, 并比对 SHA256 一致性.

用法:
    python3 test_zerocopy_kv_transfer.py prefill [可选:自定义Key]
    python3 test_zerocopy_kv_transfer.py decode <KV_KEY> <EXPECTED_SHA256>
"""

import ctypes
import hashlib
import logging
import os
import sys
import time
from mooncake.store import MooncakeDistributedStore

# ==============================================================================
# 1. 全局日志配置(输出毫秒级时间戳、线程/函数、行号及底层内存指针信息)
# ==============================================================================
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s.%(msecs)03d [%(levelname)-7s] [ZeroCopy-PD] [%(funcName)s:%(lineno)d] - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("MooncakeZeroCopyDemo")

# ==============================================================================
# 2. 环境变量读取与传输参数定义
# ==============================================================================
METADATA_URL = os.getenv(
    "MOONCAKE_TE_META_DATA_SERVER", "http://172.25.0.10:8005/metadata"
)
MASTER_ADDR = os.getenv("MOONCAKE_MASTER", "172.25.0.11:50051")
PROTOCOL = os.getenv("MOONCAKE_PROTOCOL", "tcp")
DEVICE_NAME = os.getenv("MOONCAKE_DEVICE", "")

# 模拟 16 MB 二进制 KV Cache 张量块 (相当于例如 32 层 * 512KB/层 的连续大块 KV 数据)
TENSOR_BYTES = int(os.getenv("DEMO_TENSOR_BYTES", str(16 * 1024 * 1024)))
LOCAL_BUFFER_SIZE = int(os.getenv("DEMO_LOCAL_BUFFER_BYTES", str(64 * 1024 * 1024)))


def log_environment_context(role: str, local_host: str):
    """打印当前进程的完整运行上下文与底层 C++ 调试环境变量"""
    logger.debug(f"[{role}] 运行环境上下文:")
    logger.debug(f"  * local_hostname: {local_host}")
    logger.debug(f"  * metadata_server: {METADATA_URL}")
    logger.debug(f"  * master_server_address: {MASTER_ADDR}")
    logger.debug(f"  * protocol / device_name: {PROTOCOL} / {DEVICE_NAME!r}")
    logger.debug(
        f"  * global_segment_size: 0 Bytes (纯客户端模式, 使用远端 Store 节点池)"
    )
    logger.debug(
        f"  * local_buffer_size: {LOCAL_BUFFER_SIZE} Bytes ({LOCAL_BUFFER_SIZE / (1024 * 1024):.1f} MB)"
    )
    logger.debug(
        f"  * target_tensor_size: {TENSOR_BYTES} Bytes ({TENSOR_BYTES / (1024 * 1024):.1f} MB)"
    )
    logger.debug(
        f"  * C++ 调试环境变量: GLOG_v={os.getenv('GLOG_v')}, "
        f"MC_STORE_MEMCPY={os.getenv('MC_STORE_MEMCPY')}, "
        f"MC_METADATA_HTTP_ALLOW_INSECURE={os.getenv('MC_METADATA_HTTP_ALLOW_INSECURE')}"
    )


def init_store_client(role: str, local_host: str) -> MooncakeDistributedStore:
    """初始化并建立与 Mooncake Master 和 Metadata Server 的连接"""
    log_environment_context(role, local_host)

    store = MooncakeDistributedStore()
    logger.info(f"[{role}] 正在初始化 MooncakeDistributedStore (调用 store.setup)...")
    t0 = time.perf_counter()

    # setup() 参数顺序对应 C++ 绑定签名:
    # (local_hostname, metadata_server, global_segment_size, local_buffer_size, protocol, device_name, master_server_address)
    ret = store.setup(
        local_host,
        METADATA_URL,
        0,  # 0 = 不向外提供存储空间, 只做数据生产者/消费者
        LOCAL_BUFFER_SIZE,  # 本地传输引擎临时分段缓冲区大小
        PROTOCOL,
        DEVICE_NAME,
        MASTER_ADDR,
    )
    setup_ms = (time.perf_counter() - t0) * 1000.0

    if ret != 0:
        logger.error(
            f"[{role}] store.setup() 初始化失败! 返回错误码: {ret}, 耗时: {setup_ms:.2f} ms"
        )
        raise RuntimeError(f"{role} setup failed with code {ret}")

    logger.info(f"[{role}] store.setup() 初始化成功! 返回码=0, 耗时={setup_ms:.2f} ms")
    return store


def run_prefill_worker(kv_key: str):
    """模拟 Prefill 节点生成二进制 KV Cache 并零拷贝推送到 Mooncake 缓存池"""
    logger.info("=" * 80)
    logger.info(f"[P-Worker 启动] 目标 Key={kv_key}")
    logger.info("=" * 80)

    local_host = os.getenv("P_WORKER_IP", "172.25.0.31")
    store = init_store_client("P-Worker", local_host)

    try:
        # 1. 检查集群中是否已经存在相同 Key(Mooncake 采用 Write-Once 不可变对象语义)
        t_exist = time.perf_counter()
        exist_flag = store.is_exist(kv_key)
        exist_ms = (time.perf_counter() - t_exist) * 1000.0
        logger.debug(
            f"[P-Worker] store.is_exist('{kv_key}') = {exist_flag} (耗时 {exist_ms:.2f} ms)"
        )

        if exist_flag == 1:
            logger.warning(
                f"⚠️ [P-Worker] Key '{kv_key}' 已存在于缓存池中! 为避免 Write-Once 触发 "
                "OBJECT_ALREADY_EXISTS 跳过写入, 正在执行 store.remove() 清理旧对象..."
            )
            t_rm = time.perf_counter()
            rm_ret = store.remove(kv_key)
            rm_ms = (time.perf_counter() - t_rm) * 1000.0
            logger.info(
                f"[P-Worker] store.remove('{kv_key}') 完成, 返回码={rm_ret}, 耗时={rm_ms:.2f} ms"
            )

        # 2. 分配连续非托管内存, 填充随机二进制模拟 FP16 KV Cache
        logger.debug(
            f"[P-Worker] 正在生成 {TENSOR_BYTES / (1024 * 1024):.1f} MB 随机二进制 KV 数据..."
        )
        t_gen = time.perf_counter()
        raw_data = os.urandom(TENSOR_BYTES)
        expected_hash = hashlib.sha256(raw_data).hexdigest()
        c_buf = (ctypes.c_char * TENSOR_BYTES).from_buffer_copy(raw_data)
        buf_ptr = ctypes.addressof(c_buf)
        gen_ms = (time.perf_counter() - t_gen) * 1000.0

        logger.info(
            f"[P-Worker] 连续张量内存准备就绪 | 内存指针地址=0x{buf_ptr:016x} | "
            f"大小={TENSOR_BYTES} Bytes | 预览前16字节={raw_data[:16].hex()} | "
            f"准备耗时={gen_ms:.2f} ms | SHA256={expected_hash}"
        )

        # 3. 向 TransferEngine 注册本地内存缓冲区(生产 RDMA 下相当于执行 ibv_reg_mr 锁页注册)
        logger.debug(
            f"[P-Worker] 调用 store.register_buffer(ptr=0x{buf_ptr:016x}, size={TENSOR_BYTES})..."
        )
        t_reg = time.perf_counter()
        reg_ret = store.register_buffer(buf_ptr, TENSOR_BYTES)
        reg_ms = (time.perf_counter() - t_reg) * 1000.0
        assert reg_ret == 0, f"register_buffer failed with code {reg_ret}"
        logger.info(f"[P-Worker] register_buffer() 成功! 耗时={reg_ms:.2f} ms")

        try:
            # 4. 触发零拷贝写入: Master 分配 Slice 存放位置, TransferEngine 直接将 buf_ptr 内存发往远端 Store 节点
            logger.info(
                f"[P-Worker] 开始调用 store.put_from(key='{kv_key}', ptr=0x{buf_ptr:016x}, size={TENSOR_BYTES})..."
            )
            t_put = time.perf_counter()
            put_ret = store.put_from(kv_key, buf_ptr, TENSOR_BYTES)
            put_ms = (time.perf_counter() - t_put) * 1000.0
            assert put_ret == 0, f"put_from failed with code {put_ret}"

            bw_mb_s = (TENSOR_BYTES / (1024 * 1024)) / max(put_ms / 1000.0, 1e-6)
            logger.info(
                f"[P-Worker] put_from() 零拷贝传输完成! 返回码={put_ret} | 耗时={put_ms:.2f} ms | 有效带宽={bw_mb_s:.2f} MB/s"
            )

            # 5. 二次确认元数据在 Master 中已提交生效
            exist_after = store.is_exist(kv_key)
            logger.debug(
                f"[P-Worker] 写入后校验 store.is_exist('{kv_key}') = {exist_after}"
            )
            assert (
                exist_after == 1
            ), f"Object {kv_key} not visible in Master after put_from!"

        finally:
            # 6. 注销内存缓冲区(释放锁页及 MR 映射)
            t_unreg = time.perf_counter()
            unreg_ret = store.unregister_buffer(buf_ptr)
            unreg_ms = (time.perf_counter() - t_unreg) * 1000.0
            logger.debug(
                f"[P-Worker] unregister_buffer(ptr=0x{buf_ptr:016x}) = {unreg_ret} (耗时 {unreg_ms:.2f} ms)"
            )

        # 打印总结与后续 D-Worker 启动指令
        print("\n" + "=" * 80)
        print(
            f"✅ [P-Worker] 零拷贝写入 {TENSOR_BYTES / (1024 * 1024):.0f} MB 二进制 KV 张量至缓存池成功!"
        )
        print(f"   Key: {kv_key}")
        print(f"   写入耗时: {put_ms:.2f} ms (带宽: {bw_mb_s:.2f} MB/s)")
        print(f"   SHA256: {expected_hash}")
        print("-" * 80)
        print("请复制下方命令启动 D-Worker 进行零拷贝拉取与一致性校验:")
        print(
            "docker run --rm --network mooncake-standalone-pd-demo_mooncake-net --ip 172.25.0.32 \\\n"
            "  -e GLOG_v=3 -e GLOG_logtostderr=1 -e MC_METADATA_HTTP_ALLOW_INSECURE=1 -e MC_STORE_MEMCPY=0 \\\n"
            "  -v $(pwd)/scripts:/workspace/scripts:ro kvcacheai/mooncake:0.3.14-cuda13 \\\n"
            f"  python3 /workspace/scripts/test_zerocopy_kv_transfer.py decode {kv_key} {expected_hash}"
        )
        print("=" * 80 + "\n")

    finally:
        t_close = time.perf_counter()
        store.close()
        logger.debug(
            f"[P-Worker] store.close() 连接关闭清理完成 (耗时 {(time.perf_counter() - t_close) * 1000:.2f} ms)"
        )


def run_decode_worker(kv_key: str, expected_hash: str):
    """模拟 Decode 节点从 Mooncake 缓存池零拷贝拉取 KV Cache 到本地接收缓冲区"""
    logger.info("=" * 80)
    logger.info(f"[D-Worker 启动] 目标 Key={kv_key} | 期望 SHA256={expected_hash}")
    logger.info("=" * 80)

    local_host = os.getenv("D_WORKER_IP", "172.25.0.32")
    store = init_store_client("D-Worker", local_host)

    try:
        # 1. 拉取前探测对象是否在 Master 中就绪
        t_exist = time.perf_counter()
        exist_flag = store.is_exist(kv_key)
        exist_ms = (time.perf_counter() - t_exist) * 1000.0
        logger.debug(
            f"[D-Worker] store.is_exist('{kv_key}') = {exist_flag} (耗时 {exist_ms:.2f} ms)"
        )
        if exist_flag != 1:
            logger.error(
                f"❌ [D-Worker] 缓存池中找不到 Key '{kv_key}'(可能尚未写入或已超过 TTL 租约被驱逐)!"
            )
            sys.exit(1)

        # 2. 预分配精确大小的清零连续缓冲区, 模拟 Decode 端预分配好的 PagedAttention 接收块
        t_alloc = time.perf_counter()
        recv_buf = (ctypes.c_char * TENSOR_BYTES)()
        recv_ptr = ctypes.addressof(recv_buf)
        alloc_ms = (time.perf_counter() - t_alloc) * 1000.0
        logger.info(
            f"[D-Worker] 预分配接收缓冲区完成 | 内存指针地址=0x{recv_ptr:016x} | "
            f"大小={TENSOR_BYTES} Bytes | 分配耗时={alloc_ms:.2f} ms"
        )

        # 3. 注册接收内存缓冲区, 允许 TransferEngine 直接单边写入或拉取填充到该指针
        logger.debug(
            f"[D-Worker] 调用 store.register_buffer(ptr=0x{recv_ptr:016x}, size={TENSOR_BYTES})..."
        )
        t_reg = time.perf_counter()
        reg_ret = store.register_buffer(recv_ptr, TENSOR_BYTES)
        reg_ms = (time.perf_counter() - t_reg) * 1000.0
        assert reg_ret == 0, f"register_buffer failed with code {reg_ret}"
        logger.info(f"[D-Worker] register_buffer() 成功! 耗时={reg_ms:.2f} ms")

        try:
            # 4. 零拷贝拉取:
            #    (Master GetReplicaList 查询远端存储节点 -> Metadata Server 握手 -> TransferEngine 直接写满 recv_ptr)
            logger.info(
                f"[D-Worker] 开始调用 store.get_into(key='{kv_key}', ptr=0x{recv_ptr:016x}, size={TENSOR_BYTES})..."
            )
            t_get = time.perf_counter()
            bytes_read = store.get_into(kv_key, recv_ptr, TENSOR_BYTES)
            get_ms = (time.perf_counter() - t_get) * 1000.0

            assert (
                bytes_read == TENSOR_BYTES
            ), f"get_into 读取字节数不匹配: 实际 {bytes_read} != 期望 {TENSOR_BYTES}"
            bw_mb_s = (bytes_read / (1024 * 1024)) / max(get_ms / 1000.0, 1e-6)
            logger.info(
                f"[D-Worker] get_into() 零拷贝拉取完成! 实际接收={bytes_read} Bytes | "
                f"耗时={get_ms:.2f} ms | 有效带宽={bw_mb_s:.2f} MB/s"
            )

            # 5. 计算接收到内存数据的 SHA256, 验证全链路零比特损坏
            t_hash = time.perf_counter()
            received_bytes = bytes(recv_buf)
            actual_hash = hashlib.sha256(received_bytes).hexdigest()
            hash_ms = (time.perf_counter() - t_hash) * 1000.0

            logger.debug(
                f"[D-Worker] 数据校验统计: 预览前16字节={received_bytes[:16].hex()} | "
                f"SHA256计算耗时={hash_ms:.2f} ms | Actual={actual_hash}"
            )

            if actual_hash != expected_hash:
                logger.critical(
                    f"❌ [D-Worker] SHA256 哈希校验失败! Key={kv_key} | "
                    f"Actual={actual_hash} != Expected={expected_hash}"
                )
                raise AssertionError(f"Hash mismatch! {actual_hash} != {expected_hash}")

        finally:
            t_unreg = time.perf_counter()
            unreg_ret = store.unregister_buffer(recv_ptr)
            unreg_ms = (time.perf_counter() - t_unreg) * 1000.0
            logger.debug(
                f"[D-Worker] unregister_buffer(ptr=0x{recv_ptr:016x}) = {unreg_ret} (耗时 {unreg_ms:.2f} ms)"
            )

        print("\n" + "=" * 80)
        print(
            f"✅ [D-Worker] 零拷贝从缓存池拉取 {bytes_read / (1024 * 1024):.0f} MB 二进制 KV 张量成功!"
        )
        print(f"   Key: {kv_key}")
        print(f"   拉取耗时: {get_ms:.2f} ms (带宽: {bw_mb_s:.2f} MB/s)")
        print(f"   SHA256 一致性校验通过: {actual_hash}")
        print("=" * 80 + "\n")

    finally:
        t_close = time.perf_counter()
        store.close()
        logger.debug(
            f"[D-Worker] store.close() 连接关闭清理完成 (耗时 {(time.perf_counter() - t_close) * 1000:.2f} ms)"
        )


def print_usage():
    print(
        "用法错误! 示例: \n"
        "1. 写入模式 (Prefill): python3 test_zerocopy_kv_transfer.py prefill [可选Key]\n"
        "2. 拉取模式 (Decode): python3 test_zerocopy_kv_transfer.py decode <Key> <Expected_SHA256>"
    )


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print_usage()
        sys.exit(1)

    mode = sys.argv[1].lower()
    try:
        if mode == "prefill":
            """
            docker run --rm \
              --network mooncake-standalone-pd-demo_mooncake-net \
              --ip 172.25.0.31 \
              -e GLOG_v=3 \
              -e GLOG_logtostderr=1 \
              -e MC_METADATA_HTTP_ALLOW_INSECURE=1 \
              -e MC_STORE_MEMCPY=0 \
              -v $(pwd)/scripts:/workspace/scripts:ro \
              kvcacheai/mooncake:0.3.14-cuda13 \
              python3 /workspace/scripts/test_zerocopy_kv_transfer.py prefill
            """
            key = (
                sys.argv[2]
                if len(sys.argv) > 2
                else f"zerocopy_pd_kv_{int(time.time() * 1000)}"
            )
            run_prefill_worker(key)
        elif mode == "decode":
            """
            docker run --rm \
              --network mooncake-standalone-pd-demo_mooncake-net \
              --ip 172.25.0.32 \
              -e GLOG_v=3 \
              -e GLOG_logtostderr=1 \
              -e MC_METADATA_HTTP_ALLOW_INSECURE=1 \
              -e MC_STORE_MEMCPY=0 \
              -v $(pwd)/scripts:/workspace/scripts:ro \
              kvcacheai/mooncake:0.3.14-cuda13 \
              python3 /workspace/scripts/test_zerocopy_kv_transfer.py decode zerocopy_pd_kv_1798017743989 5243f3b608b3eb3b900c767e07ca90696f382aeb80f5252b4dcbfabb477e332f
            """
            if len(sys.argv) < 4:
                logger.error(
                    "decode 模式缺少参数: 需要传入 <kv_key> 和 <expected_hash>"
                )
                print_usage()
                sys.exit(1)
            run_decode_worker(sys.argv[2], sys.argv[3])
        else:
            logger.error(f"不支持的模式: {mode}")
            print_usage()
            sys.exit(1)
    except Exception as exc:
        logger.exception(f"Worker 执行发生异常: {exc}")
        sys.exit(1)
