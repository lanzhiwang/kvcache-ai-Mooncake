
-------------------------------------------------------------------------------------------

```bash
$ mooncake_http_metadata_server -helpfull
usage: mooncake_http_metadata_server [-h] [--port PORT] [--host HOST] [--log-level {DEBUG,INFO,WARNING,ERROR,CRITICAL}]

HTTP Metadata Server for Mooncake

options:
  -h, --help            show this help message and exit
  --port PORT           Port to listen on (default: 8080)
  --host HOST           Host to bind to (default: 0.0.0.0)
  --log-level {DEBUG,INFO,WARNING,ERROR,CRITICAL}
                        Logging level (default: INFO)
$
```

-------------------------------------------------------------------------------------------

Q: 假设你是一位精通 LLM 以及 vllm 和 Mooncake 的高级开发人员, 我查看 mooncake_http_metadata_server 命令的帮助文档, 有如下选项:
```bash
  -h, --help            show this help message and exit
```
1、请详细说明该选项的含义.
2、请详细说明该选项的使用场景.
3、请使用具体的示例说明该选项的使用方式.
4、请详细说明该选项使用的注意事项.

-------------------------------------------------------------------------------------------

Q: 假设你是一位精通 LLM 以及 vllm 和 Mooncake 的高级开发人员, 我查看 mooncake_http_metadata_server 命令的帮助文档, 有如下选项:
```bash
  --port PORT           Port to listen on (default: 8080)
```
1、请详细说明该选项的含义.
2、请详细说明该选项的使用场景.
3、请使用具体的示例说明该选项的使用方式.
4、请详细说明该选项使用的注意事项.

站在 LLM 推理基础设施及 vLLM + Mooncake 架构开发的视角, 下面为你详细拆解 `mooncake_http_metadata_server` 中 `--port` 选项的底层含义、使用场景、实战示例以及生产级注意事项.

---

### 1. 该选项的含义

在 Mooncake 的整体架构中, `底层的数据面传输引擎(Transfer Engine)支持 RDMA(InfiniBand / RoCEv2 / eRDMA 等)和 TCP 高速零拷贝传输`. 为了在各个计算节点(如多个 vLLM Worker、Prefill/Decode 节点、`mooncake_master`)之间建立点对点连接并共享显存/内存区域, 各节点需要一个控制面元数据注册与发现中心.

`mooncake_http_metadata_server`(对应 Python 模块 `mooncake/http_metadata_server.py`)就是 Mooncake 提供的一个轻量级 HTTP 元数据服务器(作为 `etcd` 或 `P2PHANDSHAKE` 的替代后端). 它对外暴露 `/metadata` HTTP 接口(支持 `GET`、`PUT`、`DELETE`), 用于存储和查询各节点 Transfer Engine 的关键元数据, 例如:

* Segment 描述符(包含缓冲区的绝对虚拟地址 `buffers[].addr`、RDMA `rkey`、TCP 数据端口 `tcp_data_port`)

* 握手 RPC 元数据(`rpc_meta`)

`--port PORT`(默认值: `8080`)的含义是: 指定该 HTTP 元数据服务进程在宿主机网络接口上监听的 TCP 端口号. 服务启动后, 默认会在 `0.0.0.0:<PORT>` 上开启 HTTP 监听, 等待客户端(即集成了 Mooncake Transfer Engine 的 vLLM 进程或存储服务)通过 `http://<IP>:<PORT>/metadata` 协议地址进行连接注册与发现.

---

### 2. 该选项的使用场景

在实际的 LLM 集群部署与调试中, 修改 `--port` 主要用于以下场景:

1. 避免默认端口 `8080` 冲突(最常见)

   `8080` 是各类开发服务、Web 代理、监控组件甚至某些推理网关高频使用的端口. 如果在同一台 GPU 服务器或共享测试环境中已经占用了 `8080` 端口, 必须通过 `--port` 更换为其他空闲端口(如 `8005`、`8092`、`28080`).

2. 与 `mooncake_master` 内置元数据服务错开或替代

   `mooncake_master` 可以通过 `--enable_http_metadata_server=1` 在内部集成启动一个 C++ 版 HTTP 元数据服务(其默认端口也是 `8080`). 如果你需要独立部署元数据服务(例如希望重启 `mooncake_master` 时不直接连带关闭元数据进程, 或者需要在同机并行测试), 就需要通过 `--port` 错开端口.

3. 单机 / 同集群多套隔离实验环境共存

   当同一台多卡机器(如 8 卡机器拆成两组 4 卡实验)上同时运行两套独立的 vLLM + Mooncake 集群时, 为每套环境分配不同的 `--port`(如一套用 `8091`, 一套用 `8092`), 可以实现控制面元数据的完全隔离, 防止两个集群的 KV Cache Segment 描述符发生相互覆盖或串扰.

4. 适配容器网络、K8s Service 或防火墙端口规划

   在生产或测试集群中, 运维防火墙通常只放行特定端口段(如 `28000-29000`), 或在 Docker/Kubernetes 中需要遵循固定的端口编排规范, 此时需显式指定 `--port` 以匹配网络策略.

---

### 3. 具体使用方式示例

#### 示例 1: 独立启动并验证端口监听

在控制节点(假设内网 IP 为 `192.168.10.100`)启动服务, 将端口改为 `8092`(推荐同时显式配合 `--host`):

```bash
# 仅监听在指定端口 8092(默认绑定 0.0.0.0)
mooncake_http_metadata_server --port 8092

# 如果仅限本机单机调试, 建议显式绑定 127.0.0.1 提高安全性
mooncake_http_metadata_server --host 127.0.0.1 --port 8092
```

验证端口是否正常监听与响应:

```bash
# 查看端口监听状态
ss -tlnp | grep 8092

# 测试 HTTP /metadata 接口连通性(写入并读取一条测试 key)
curl -X PUT http://127.0.0.1:8092/metadata?key=test_key -d '{"test": "ok"}'
curl "http://127.0.0.1:8092/metadata?key=test_key"
```

---

#### 示例 2: 在 vLLM 原生 `MooncakeStoreConnector` 中配合使用

当使用 vLLM 原生的 `MooncakeStoreConnector` 实现 KV Cache Offloading 或跨实例前缀共享时, 需要通过 `MOONCAKE_CONFIG_PATH` 指定的 JSON 文件对接该端口:

步骤 1: 启动基础设施服务

```bash
# 终端 1: 启动 HTTP 元数据服务, 监听 8092 端口
mooncake_http_metadata_server --port 8092

# 终端 2: 启动 Mooncake Master 服务, 监听 50063 端口
mooncake_master --port 50063
```

步骤 2: 编写 `mooncake_config.json`

注意 `metadata_server` 中的端口必须与 `--port 8092` 一致:

```json
{
    "metadata_server": "http://192.168.10.100:8092/metadata",
    "master_server_address": "192.168.10.100:50063",
    "global_segment_size": "21474836480",
    "local_buffer_size": "2147483648",
    "protocol": "rdma",
    "device_name": ""
}
```

步骤 3: 启动 vLLM 服务

```bash
export MOONCAKE_CONFIG_PATH=/path/to/mooncake_config.json

vllm serve meta-llama/Llama-3.1-8B-Instruct \
  --port 8000 \
  --kv-transfer-config '{"kv_connector":"MooncakeStoreConnector","kv_role":"kv_both"}'
```

---

#### 示例 3: 在 vLLM + LMCache 架构中配合使用

如果你是通过 LMCache 的 `LMCacheConnectorV1` 来对接 Mooncake Store(例如多机 KV 池化), 端口配置位于 `mooncake-config.yaml` 中:

步骤 1: 启动服务(指定端口为 `8005`)

```bash
mooncake_http_metadata_server --port 8005 &
mooncake_master -v=1 &
```

步骤 2: 编写 `mooncake-config.yaml`

```yaml
chunk_size: 256
local_cpu: False
remote_url: "mooncakestore://192.168.10.100:50051/"
remote_serde: "naive"
extra_config:
  local_hostname: "192.168.10.101"  # 当前 vLLM 所在节点的 IP
  metadata_server: "http://192.168.10.100:8005/metadata"  # 对应 --port 8005
  master_server_address: "192.168.10.100:50051"
  protocol: "rdma"
  global_segment_size: 3355443200
  local_buffer_size: 1073741824
```

步骤 3: 启动 vLLM

```bash
PYTHONHASHSEED=0 \
LMCACHE_CONFIG_FILE="mooncake-config.yaml" \
vllm serve Qwen/Qwen2.5-7B-Instruct \
  --port 8000 \
  --kv-transfer-config '{"kv_connector":"LMCacheConnectorV1","kv_role":"kv_both"}'
```

---

### 4. 使用的注意事项

在实际工程落地中, 使用 `--port` 选项有以下几点极易踩坑且必须关注的问题:

1. 客户端配置必须包含完整的 `/metadata` 路径与精确端口

   * 在 `mooncake_config.json` 或 `mooncake-config.yaml` 中配置 `metadata_server` 时, 不能只写 `http://<IP>:8092`, 必须完整写出 `http://<IP>:8092/metadata`.

   * 同一集群下的所有 vLLM 实例(如 P/D 分离中的 Prefiller 与 Decoder、以及多机多卡的各个 Worker)必须指向同一个 `IP:PORT`, 否则节点间无法发现彼此的 Segment 描述符, 导致 KV 传输卡死或报错.

2. 警惕与相关组件默认端口的冲突

   部署一套完整的 vLLM + Mooncake 栈会涉及多个网络端口, 规划 `--port` 时要避开以下默认端口:

   * `8080`: `mooncake_http_metadata_server` 默认端口, 也是 `mooncake_master --enable_http_metadata_server=1` 的默认端口(两者切勿同时占用 `8080`).

   * `8000`: vLLM OpenAI API Server 默认端口.

   * `50051`: `mooncake_master` RPC 服务默认端口.

   * `9003`: `mooncake_master` HTTP Metrics 监控默认端口.

   * `8998`: vLLM `MooncakeConnector` 默认 Bootstrap 端口(`VLLM_MOONCAKE_BOOTSTRAP_PORT`).

3. 高度重视安全风险: 无鉴权漏洞与公网暴露风险(CVE-2026-103765)

   * `mooncake_http_metadata_server` 默认绑定在 `0.0.0.0` 上, 且其 `/metadata` 接口的 `GET`/`PUT`/`DELETE` 操作没有任何身份认证和权限校验(已知高危漏洞 CVE-2026-103765).

   * 任何能通过网络访问到该 `--port` 的客户端, 都可以读取集群内各节点的内存地址与 RDMA `rkey`, 甚至通过 `PUT` 篡改 `tcp_data_port` 劫持正在传输的 KV Cache(其中包含用户输入的 Prompt 与上下文敏感信息), 或通过 `DELETE` 破坏集群拓扑、打满内存.

   * 安全防护建议:

     * 单机开发测试时, 务必加上 `--host 127.0.0.1`.

     * 跨机集群使用时, 绝对不要将此 `--port` 暴露在公网或不可信租户网络中, 务必通过 VPC 安全组、`iptables` 或内部网络隔离, 仅允许信任的推理计算节点 IP 访问该端口.

4. 跨机部署时切勿在配置中写 `127.0.0.1` 或 `localhost`

   当 `mooncake_http_metadata_server --port 8092` 运行在节点 A 上时, 节点 B 上的 vLLM 配置文件必须填写节点 A 的可路由内网 IP(`http://<节点A_IP>:8092/metadata`). 若沿用单机示例中的 `localhost:8092`, 节点 B 会尝试连接本机而报错.

5. 明确其"纯内存无持久化"定位(开发测试 vs 生产环境)

   * `mooncake_http_metadata_server` 是基于 Python(`aiohttp`)实现的纯内存键值存储服务. 一旦该进程重启或崩溃, 所有已注册的 Segment 和 RPC 元数据都会丢失, 导致新加入节点或重连操作失败.

   * 因此, 它主要适用于开发测试、基准压测(Benchmark)或小规模实验集群. 在要求高可用的大型生产环境中, 建议采用多节点 `etcd` 集群作为 `metadata_server` 后端, 或在点对点直连场景下使用 `P2PHANDSHAKE` 模式.

6. 端口号范围与系统权限限制

   * `--port` 合法范围为 `1` ~ `65535`. 尽量选择 `1024` 以上的非特权端口(例如 `8005`、`8092`、`18080`、`28080`), 避免因非 root 用户启动绑定 `< 1024` 端口而触发 `Permission denied`.

   * 若在容器(Docker/K8s)中以非 `hostNetwork` 模式运行, 请确保容器暴露端口与 Service/宿主机映射端口和配置中的 URL 端口保持一致.

-------------------------------------------------------------------------------------------

Q: 假设你是一位精通 LLM 以及 vllm 和 Mooncake 的高级开发人员, 我查看 mooncake_http_metadata_server 命令的帮助文档, 有如下选项:
```bash
  --host HOST           Host to bind to (default: 0.0.0.0)
```
1、请详细说明该选项的含义.
2、请详细说明该选项的使用场景.
3、请使用具体的示例说明该选项的使用方式.
4、请详细说明该选项使用的注意事项.

在 Mooncake(常与 vLLM、LMCache 或 SGLang 配合用于 KV Cache 分布式存储与跨节点 RDMA/TCP 传输)的架构中, `mooncake_http_metadata_server` 是一个基于 Python(底层通常基于 `aiohttp` 实现)的轻量级 HTTP 元数据服务, 用于作为 `etcd` 或 `Redis` 的替代方案. 它主要负责在底层 Transfer Engine 建连时, 协调并交换各计算/存储节点的连接元数据(如 RPC 握手端点 `rpc_meta`、内存段描述符 `segment descriptor`、内存缓冲区地址、TCP 数据端口以及 RDMA `rkey` 等).

下面围绕 `--host HOST` 选项从四个方面为你做详细解析:

---

### 1. 该选项的含义

```bash
--host HOST           Host to bind to (default: 0.0.0.0)
```

* 核心作用: 指定 `mooncake_http_metadata_server` 进程在启动后, 向操作系统内核申请绑定(Bind)并监听(Listen)的网络接口 IP 地址或主机名.

* 默认值 `0.0.0.0` 的含义: 在 TCP/IP 网络编程中, `0.0.0.0` 代表 `INADDR_ANY`(通配地址). 使用默认值意味着该 HTTP 元数据服务会监听当前宿主机(或当前网络命名空间/容器)上所有可用的 IPv4 网络接口(包括本地回环 `127.0.0.1`、内网业务网卡 IP、管理网卡 IP、容器网桥 IP 等)发往目标端口(默认通常为 `8080`, 可通过 `--port` 修改)的 HTTP 请求.

* 指定具体 IP 的含义: 如果显式传入了某个特定的 IP(如 `127.0.0.1` 或 `192.168.10.50`), 内核网络栈就只会接收目标地址精确匹配该 IP 的网络数据包, 来自该机器其他网卡或 IP 的连接请求将被操作系统直接拒绝(`Connection refused`).

---

### 2. 该选项的使用场景

结合 vLLM + Mooncake 的实际工程落地, 常见使用场景如下:

1. 单机本地开发、调试与压测(推荐 `--host 127.0.0.1`)

   当 `mooncake_master`、存储节点以及所有 `vLLM` 推理实例都运行在同一台物理机或同一个容器内部时, 将 `--host` 绑定为 `127.0.0.1`. 这样可以确保元数据接口仅对本机回环网络可见, 完全隔绝外部网络的访问与探测.

2. 多机分布式推理 / PD 分离集群(使用 `--host 0.0.0.0` 或绑定内网控制面 IP)

   在多机使用 vLLM + LMCache + Mooncake Store 共享全局 KV Cache, 或跨节点 Transfer Engine 建连时, 不同服务器上的 Prefill/Decode 节点和 Store 节点需要通过网络访问同一个集中式的 Metadata Server. 此时必须绑定到其他节点网络可达的 IP(或使用 `0.0.0.0`).

3. 多网卡生产服务器的网络平面隔离(绑定特定内网网卡 IP)

   生产环境中的 GPU 服务器通常有多张网卡(例如: 暴露外网/办公网的 `eth0`、集群内网控制面 `eth1`、专用于 RoCE/IB 存储网络的 `ib0` IPoIB). 如果保持默认的 `0.0.0.0`, 会把脆弱的控制面接口暴露在非可信网段上. 此时应通过 `--host` 显式绑定到受信任的私有控制面网卡 IP, 实现业务流量与内部控制面流量的网络隔离.

4. Docker / Kubernetes 容器化部署(通常使用 `--host 0.0.0.0`)

   在 K8s Pod 中, 容器的 IP 是调度时动态分配的, 且流量需要经过 Pod 虚拟网卡、K8s Service 转发或 kubelet 探针检测. 容器内启动命令一般保留 `--host 0.0.0.0`, 以便在不知道具体动态 IP 的情况下正常接收来自集群内部的请求.

---

### 3. 具体示例说明使用方式

> 注: 安装 `mooncake-transfer-engine` 后, 既可以直接执行命令行入口 `mooncake_http_metadata_server`, 也可以通过 `python -m mooncake.http_metadata_server` 启动, 参数一致.
>

#### 示例一: 单机安全部署(绑定 `127.0.0.1`, 配合 vLLM + LMCache)

1. 启动独立的 HTTP Metadata Server(仅本机可连):

```bash
mooncake_http_metadata_server --host 127.0.0.1 --port 8080
```

2. 启动 Mooncake Master:

```bash
mooncake_master -v=1
```

3. 配置 LMCache (`mooncake-config.yaml`) 并启动 vLLM:

```yaml
# mooncake-config.yaml
chunk_size: 256
local_cpu: False
remote_url: "mooncakestore://127.0.0.1:50051/"
extra_config:
  local_hostname: "127.0.0.1"
  metadata_server: "http://127.0.0.1:8080/metadata"
  protocol: "tcp"
  master_server_address: "127.0.0.1:50051"
  global_segment_size: 4294967296
  local_buffer_size: 1073741824
```

```bash
LMCACHE_CONFIG_FILE="mooncake-config.yaml" \
vllm serve Qwen/Qwen2.5-7B-Instruct \
  --port 8000 \
  --kv-transfer-config '{"kv_connector":"LMCacheConnectorV1","kv_role":"kv_both"}'
```

#### 示例二: 多节点集群隔离部署(绑定特定内网控制面 IP + Token 鉴权)

假设 Metadata Server 部署在管理节点的私有网卡 `192.168.65.81` 上, 计算节点(vLLM Worker)在 `192.168.65.82` 上:

1. 在管理节点 (`192.168.65.81`) 启动服务:

```bash
# 跨节点部署强烈建议配置 Bearer Token 认证
export MC_METADATA_HTTP_TOKEN="prod-mooncake-secret-token-2026"
mooncake_http_metadata_server --host 192.168.65.81 --port 8080
```

   (此时即使该机器还有其他公网网卡 IP, 外部也无法通过公网网卡访问 8080 端口.)

2. 在 vLLM 计算节点 (`192.168.65.82`) 连接该 Metadata Server:

```bash
# 必须在所有客户端/Worker 节点配置相同的 Token
export MC_METADATA_HTTP_TOKEN="prod-mooncake-secret-token-2026"
# 若通过环境变量配置 Transfer Engine, 则指向管理节点内网 IP:
export MOONCAKE_TE_META_DATA_SERVER="http://192.168.65.81:8080/metadata"
```

   并在 vLLM / LMCache 配置中将 `metadata_server` 指向 `"http://192.168.65.81:8080/metadata"`.

#### 示例三: Kubernetes / Docker 容器内全接口监听

在 Dockerfile 或 K8s Deployment `args` 中使用默认通配地址, 便于 K8s Service 将流量路由到动态分配的 Pod IP:

```bash
mooncake_http_metadata_server --host 0.0.0.0 --port 8080
```

集群内其他 vLLM Pod 通过 K8s 内部 Service 域名访问: `"http://mooncake-metadata-svc.llm-serving.svc.cluster.local:8080/metadata"`

---

### 4. 使用的注意事项

作为生产级部署的高级开发/运维人员, 使用 `--host` 时需特别注意以下 6 个核心问题:

#### 1) 极高危的安全隐患与认证配置(非常重要!)

* `mooncake_http_metadata_server` 默认监听 `0.0.0.0`, 且其 `/metadata` 端点支持直接的 `GET` / `PUT` / `DELETE` 操作. 在历史版本(如 `<= 0.3.13.post1`)中该接口完全没有身份认证(对应高危漏洞 CVE-2026-103765). 任何能连通该端口的攻击者都可以读取所有节点的内存绝对地址与 RDMA `rkey`, 甚至篡改 `segment descriptor` 或 `tcp_data_port`, 将真实的 KV Cache 数据(包含用户 Prompt 上下文)劫持重定向到攻击者服务器, 或不断写入键耗尽内存引发 DoS.

* 安全规范:

  * 单机测试务必显式使用 `--host 127.0.0.1`.

  * 严禁在公网或不可信局域网中使用 `--host 0.0.0.0` 且不加防护.

  * 在新版 Mooncake 中, 跨节点部署请务必在服务端和所有引擎/vLLM 节点配置统一的环境变量 `MC_METADATA_HTTP_TOKEN` 开启 Bearer Token 鉴权(仅在绝对隔离的可信内网才考虑显式开启兼容选项 `MC_METADATA_HTTP_ALLOW_INSECURE=1`), 并配合防火墙/安全组做 IP 白名单限制.

#### 2) 区分"服务端绑定地址"与"客户端连接地址"

* `--host 0.0.0.0` 仅用于服务端告诉内核"监听所有网卡", 绝对不能直接把 `http://0.0.0.0:8080/metadata` 填到远端 vLLM 节点的客户端配置里; 远端节点必须填写服务端实际可达的物理 IP 或域名(如 `http://192.168.65.81:8080/metadata`).

* 反之, 如果服务端指定了 `--host 127.0.0.1`, 哪怕你在本机客户端配置里填写了本机的局域网 IP(例如 `192.168.65.81`), 连接也会被拒绝, 客户端此时也必须使用 `127.0.0.1`.

#### 3) 绑定的 IP 必须是当前网络命名空间真实拥有的本地 IP

* 如果传入非 `0.0.0.0` 的具体 IP, 该 IP 必须已经配置在当前宿主机的某张活动网卡上(可以通过 `ip addr` 查看). 如果传入了不存在的 IP、宿主机 NAT 映射前的公网 EIP, 或者跨容器的负载均衡 VIP, 服务端启动时会直接抛出 `OSError: [Errno 99] Cannot assign requested address` 并退出. 在 NAT 或 SLB 后的容器内, 服务端仍应绑定 `0.0.0.0` 或容器内网 IP.

#### 4) IPv4 / IPv6 与 `localhost` 解析陷阱

* `--host 0.0.0.0` 仅绑定 IPv4 地址族. 在某些开启了 IPv6 优先的 Linux 发行版中, 若客户端配置写成 `http://localhost:8080/metadata`, 系统可能会将 `localhost` 解析为 IPv6 的 `::1`, 从而导致连接失败或出现明显超时回退.

* 建议: 服务端与客户端统一使用明确的 IPv4 字面量(如 `127.0.0.1`), 或在需要 IPv6 时明确配置 IPv6 地址(如 `::1` 或 `::`).

#### 5) 防止与内置 HTTP Metadata Server 产生端口/地址冲突

* `mooncake_master` 本身也支持通过 `--enable_http_metadata_server=true`(及 `--http_metadata_server_host=0.0.0.0 --http_metadata_server_port=8080`)启动内置 HTTP Metadata Server.

* 如果你同时启动了开启内置服务的 `mooncake_master` 和独立的 `mooncake_http_metadata_server`, 且两者都绑定 `0.0.0.0:8080`, 后者会因端口冲突(`Address already in use`)而启动失败. 生产环境中建议二选一; 其中独立运行 `mooncake_http_metadata_server` 的好处是与 `mooncake_master` 生命周期解耦, 重启 Master 时不会连带清空 Transfer Engine 的元数据.

#### 6) 生产高可用定位与选型建议

* `mooncake_http_metadata_server` 本质上是一个纯内存(in-memory)单点进程, 一旦进程崩溃或重启, 内存中注册的所有元数据会全部丢失, 可能导致新加入的 vLLM Worker 无法与旧节点建立连接.

* 因此, 该组件主要用于开发测试或中小规模集群. 在大型高可用生产集群中, 建议将 `metadata_server` 替换为 etcd 或 Redis 集群; 如果网络拓扑允许节点间直接进行 RPC 握手, 也可以直接使用去中心化的 `P2PHANDSHAKE` 模式来省去集中式元数据服务的单点风险(注: vLLM 原生 `MooncakeConnector` 在做 PD 分离时也支持通过内置 Bootstrap 服务来协调建连).

-------------------------------------------------------------------------------------------

Q: 假设你是一位精通 LLM 以及 vllm 和 Mooncake 的高级开发人员, 我查看 mooncake_http_metadata_server 命令的帮助文档, 有如下选项:
```bash
  --log-level {DEBUG,INFO,WARNING,ERROR,CRITICAL}
                        Logging level (default: INFO)
```
1、请详细说明该选项的含义.
2、请详细说明该选项的使用场景.
3、请使用具体的示例说明该选项的使用方式.
4、请详细说明该选项使用的注意事项.

-------------------------------------------------------------------------------------------
