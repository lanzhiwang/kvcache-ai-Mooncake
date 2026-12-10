
```bash
$ transfer_engine_topology_dump -helpfull
usage: transfer_engine_topology_dump [-h] [--device-name DEVICE_NAME] [--backend {auto,te,tent}] [--use-custom-topo] [--custom-topo-json CUSTOM_TOPO_JSON]

Dump device topology for classic Transfer Engine or TENT. By default clears custom topology overrides so the output reflects auto-discovery. Use --use-custom-topo
or --custom-topo-json to load a custom NIC priority matrix instead. TENT backend prints native {nics,mems} JSON with rank0/1/2.

options:
  -h, --help            show this help message and exit
  --device-name DEVICE_NAME
                        Filter topology by IB device name(s), comma-separated. Under TENT this maps to MC_TE_FILTERS. (default: )
  --backend {auto,te,tent}
                        Topology backend: te=classic Transfer Engine, tent=Mooncake TENT, auto=follow MC_USE_TENT/MC_USE_TEV1 (default: auto)
  --use-custom-topo     Keep existing MC_CUSTOM_TOPO_JSON / TENT topology overrides (compare discover vs custom by running with and without this flag) (default:
                        False)
  --custom-topo-json CUSTOM_TOPO_JSON
                        Path to custom topology JSON; sets MC_CUSTOM_TOPO_JSON (also honored by TENT as topology/custom_json_path) (default: None)
$
```















Q: 假设你是一位精通 LLM 以及 vllm 和 Mooncake 的高级开发人员, 我查看 transfer_engine_topology_dump 命令的帮助文档, 有如下选项:
```bash
  -h, --help            show this help message and exit
```
1、请详细说明该选项的含义.
2、请详细说明该选项的使用场景.
3、请使用具体的示例说明该选项的使用方式.
4、请详细说明该选项使用的注意事项.



-------------------------------------------------------------------------------------------


Q: 假设你是一位精通 LLM 以及 vllm 和 Mooncake 的高级开发人员, 我查看 transfer_engine_topology_dump 命令的帮助文档, 有如下选项:
```bash
  --device-name DEVICE_NAME
                        Filter topology by IB device name(s), comma-separated. Under TENT this maps to MC_TE_FILTERS. (default: )
```
1、请详细说明该选项的含义.
2、请详细说明该选项的使用场景.
3、请使用具体的示例说明该选项的使用方式.
4、请详细说明该选项使用的注意事项.

`transfer_engine_topology_dump` 是 Mooncake 提供的本地拓扑探测与转储工具, 用于在启动服务前查看 Transfer Engine(简称 TE)自动发现的 计算/内存节点(如 `cpu:0`、`cuda:0`)与 RDMA 网卡(IB/RoCE HCA)之间的拓扑亲和矩阵.

下面结合 Mooncake Transfer Engine(Classic TE 与下一代引擎 TENT)以及 vLLM 集成的底层机制, 对 `--device-name` 选项进行详细说明:

---

### 1. 该选项的含义

```bash
--device-name DEVICE_NAME
    Filter topology by IB device name(s), comma-separated. Under TENT this maps to MC_TE_FILTERS. (default: )
```

* 核心语义: 这是一个 RDMA 网卡白名单(Allow-list)过滤选项. 它用于限制拓扑探测阶段仅保留指定的 InfiniBand / RoCE 网卡设备(多个设备名称之间用英文逗号分隔).
* 默认行为: 默认值为空字符串(`default: `), 表示不做任何过滤, 工具会扫描并发现当前主机上所有可用的 IB/RDMA 网卡并构建完整拓扑.
* Classic TE 与 TENT 下的底层映射:
  * Classic TE 模式下: 在传统 Transfer Engine 中, 直接将指定的设备名称列表作为过滤白名单传入拓扑发现模块(`Topology::discover`), 仅保留列表中的网卡, 其余网卡将被忽略.
  * TENT(Transfer Engine NEXT)模式下: 文档中提到的 *"Under TENT this maps to MC_TE_FILTERS"*, 是指在新一代架构 TENT 中, 拓扑发现与网卡筛选机制统一受环境变量 `MC_TE_FILTERS` 控制. 当你在 TENT 后端下使用 `--device-name` 运行 `transfer_engine_topology_dump` 时, 工具在内部会将其直接映射并注入到 `MC_TE_FILTERS` 环境变量中, 从而使 TENT 的设备发现与 Rail(轨道)选择仅作用于指定的网卡集合.

---

### 2. 该选项的使用场景

在基于 vLLM + Mooncake 构建 PD 分离(Prefill-Decode Disaggregation)或 KVCache Offload / Store 集群时, 该选项主要用于以下几类典型场景:

1. 多网卡混布节点中的网络平面隔离(过滤不可路由网卡)
   生产环境中的 GPU 服务器通常配备多张网卡(例如 8 张 RoCE/IB 计算网用于节点间高速通信, 另有 1~2 张网卡用于带外管理、分布式存储 Ceph/NFS 挂载或业务控制面流量), 或者存在某些端口未插线/处于 Down 状态的网卡. 如果不加过滤, Transfer Engine 的路径选择或 TENT 的切片喷洒(Slice Spraying)可能会将 KV Cache 流量调度到与对端不可路由的网卡上, 导致握手超时或传输失败. 通过该选项可以预先验证过滤后是否仅剩"计算平面可互通"的网卡.
2. 多 NUMA / 同机多 vLLM 实例的硬件资源隔离与亲和性绑定
   当一台 8 卡服务器同机启动多个 vLLM 实例(例如 GPU `0,1` 运行 Prefill 实例, GPU `2,3` 运行 Decode 实例, 或不同租户各自占用一部分 GPU)时:
   * 为了避免跨 NUMA 或跨 PCIe Root Complex 访问带来的带宽衰减, 甚至某些硬件拓扑下跨 PCIe Bridge 导致 GPUDirect RDMA 失败(例如网卡仅能直接访问同 PIX 域下的 GPU 显存);
   * 往往需要将特定 vLLM 实例严格绑定到同 NUMA/PCIe Switch 下的特定网卡. 使用 `--device-name` 可以确认裁剪后的 NIC 与 `cuda:X` 映射是否准确.
3. 正式部署前预检 `MC_TE_FILTERS` 配置(Dry-run 排障)
   在正式拉起 vLLM(挂载 `MooncakeConnector`)或 `Mooncake Store` 之前, 运维或开发人员需要确认 `MC_TE_FILTERS` 的写法是否正确、过滤后各 GPU/CPU 分配到的首选网卡(Preferred NICs)和备选网卡(Secondary NICs)是否符合预期. 该选项可以快速验证过滤效果, 避免直接拉起大模型加载权重后才发现网卡拓扑异常.
4. 开启高级硬件特性(如 NVIDIA Data Direct)时的同质网卡筛选
   当开启诸如 `MC_RDMA_DATA_DIRECT=1` 等严格要求所有参与网卡均支持特定能力的特性时, 如果机器上混杂了不支持该特性的旧网卡, 可以通过该选项验证将不兼容网卡剔除后的拓扑状态.

---

### 3. 具体使用示例

#### 第一步: 查看机器上当前的 RDMA 设备名
在过滤前, 通常先通过系统命令查看真实的 IB 设备名称:
```bash
ibv_devices
# 假设输出包含: mlx5_0, mlx5_1, mlx5_2, mlx5_3, mlx5_bond_0
```

#### 示例 1: 不带过滤参数, 查看全量自动发现的拓扑
```bash
transfer_engine_topology_dump
```
输出会展示当前所有识别到的 `cpu:X` 与 `cuda:Y` 各自对应的网卡列表(按亲和优先级分组).

#### 示例 2: 通过 `--device-name` 过滤只保留特定计算网卡
假设 `mlx5_0` 和 `mlx5_1` 是同属一个计算平面的双网卡(或绑定在同一个 vLLM 实例对应的 NUMA 域下), 只保留这两张卡:
```bash
transfer_engine_topology_dump --device-name mlx5_0,mlx5_1
```
或者在基于 Bond 模式的网络环境中过滤:
```bash
transfer_engine_topology_dump --device-name mlx5_bond_0,mlx5_bond_1
```

#### 示例 3: 在 TENT 后端下验证(CLI 参数 vs 环境变量映射)
在 TENT 后端中, 下面两条命令的效果是等价的:
```bash
# 方式 A: 通过 CLI 选项直接传入(内部自动映射为 MC_TE_FILTERS)
transfer_engine_topology_dump --backend tent --device-name mlx5_0,mlx5_2

# 方式 B: 显式通过环境变量 MC_TE_FILTERS 传入
MC_USE_TENT=1 MC_TE_FILTERS="mlx5_0,mlx5_2" transfer_engine_topology_dump --backend tent
```

#### 示例 4: 将验证后的结果应用到 vLLM + Mooncake PD 分离部署中
当你通过 `transfer_engine_topology_dump --device-name mlx5_0,mlx5_1` 确认拓扑正常后, 在启动 vLLM 进程时, 将该列表配置到 `MC_TE_FILTERS` 环境变量中即可生效:
```bash
export MC_USE_TENT=1
export MC_TE_FILTERS="mlx5_0,mlx5_1"

# 启动 vLLM (以 Prefill 节点为例)
CUDA_VISIBLE_DEVICES=0,1 vllm serve /path/to/model \
  --tensor-parallel-size 2 \
  --kv-transfer-config '{"kv_connector":"MooncakeConnector","kv_role":"kv_producer",...}'
```

---

### 4. 使用的注意事项

1. 必须填写 IB Verbs 设备名, 且逗号分隔不能有空格
   * 传入的必须是 RDMA 驱动层暴露的设备名(即 `ibv_devices` 或 `/sys/class/infiniband/` 下的目录名, 如 `mlx5_0`、`mlx5_bond_0`、`erdma_0`). 不能填写 Linux 内核网卡名(如 `eth0`、`ib0`、`ens3f0`)或 PCIe BDF 地址.
   * 多个设备之间使用英文逗号 `,` 连接, 不要夹杂空格(例如应写 `mlx5_0,mlx5_1`, 而不是 `mlx5_0, mlx5_1`).
2. 注意白名单的"强约束"及空列表风险
   * `--device-name` / `MC_TE_FILTERS` 是严格的白名单机制. 如果设备名拼写错误, 或目标设备当前不可用/未正确映射到容器中, 过滤后的可用网卡列表将为空, 进而导致引擎初始化失败或无法建立 RDMA 链路.
   * 如果你的需求是"排除一两张管理/故障网卡", 新版本 Mooncake(尤其是 TENT)还提供了黑名单环境变量 `MC_TE_FILTERS_EXCLUDE`. 但要注意: 如果同时设置了 `MC_TE_FILTERS`(或传入了 `--device-name`), 白名单优先级更高, `MC_TE_FILTERS_EXCLUDE` 会被忽略.
3. 环境变量残留与正式运行时的配置传递
   * 在排查问题时, 如果你当前的 Shell 已经 `export MC_TE_FILTERS=...`, 同时又执行 `transfer_engine_topology_dump`, 请留意是否因环境变量残留导致混淆; 测试前建议用 `env | grep MC_` 确认当前环境变量.
   * `transfer_engine_topology_dump` 仅是静态探测/诊断工具, 运行它不会修改系统或持久化配置. 验证无误后, 必须将对应的网卡列表以 `MC_TE_FILTERS` 环境变量(或引擎初始化的 `device_name` 参数)正式注入到 vLLM / Mooncake Store 的运行环境中.
4. 容器环境(Docker / K8s)的挂载依赖
   * 拓扑发现需要读取宿主机的 `/sys/class/infiniband/` 和 PCIe / NUMA 拓扑信息(如 `numa_node`). 在容器中运行 `transfer_engine_topology_dump` 或 vLLM 时, 如果未正确挂载 `/sys`(如 `-v /sys:/sys`)以及 `/dev/infiniband`, 或缺少 `IPC_LOCK` / 足够的 `memlock` 权限, 即便指定了正确的 `--device-name`, 探测出的 GPU-NIC 亲和矩阵也可能失真甚至无法识别设备.
5. 与自定义拓扑文件(`MC_CUSTOM_TOPO_JSON`)的交互约束
   * 如果环境中同时设置了 `MC_CUSTOM_TOPO_JSON`(用于强制指定拓扑矩阵的 JSON 文件), 在 Classic TE 中, 非空的 `device_name` 过滤会进一步从该 JSON 中只保留列出的设备; 如果指定的设备都不在该 JSON 中, 引擎初始化会直接失败. 在 TENT 下使用 `MC_CUSTOM_TOPO_JSON` 或 `MC_TENT_CONF` 内联拓扑时, 也务必确保两者设备名存在有效交集.
6. 过滤网卡时须保证与 `CUDA_VISIBLE_DEVICES` 的 NUMA/PCIe 亲和性匹配
   * 切勿在未查看全量拓扑的情况下盲目过滤网卡. 如果当前 vLLM 进程使用的是 GPU `0,1`(位于 NUMA 0), 你却通过过滤只保留了位于 NUMA 1 上的 `mlx5_4,mlx5_5`, 不仅会导致跨 NUMA 通信性能骤降, 在部分禁用跨 PCIe Root P2P 或开启 `MC_RDMA_DATA_DIRECT_PAIRING=1` 的平台上还会直接报错退出. 最佳实践是: 先不带 `--device-name` dump 一次确认每张 GPU 最亲和的网卡, 再根据亲和结果精准过滤.




-------------------------------------------------------------------------------------------




Q: 假设你是一位精通 LLM 以及 vllm 和 Mooncake 的高级开发人员, 我查看 transfer_engine_topology_dump 命令的帮助文档, 有如下选项:
```bash
  --backend {auto,te,tent}
                        Topology backend: te=classic Transfer Engine, tent=Mooncake TENT, auto=follow MC_USE_TENT/MC_USE_TEV1 (default: auto)
```
1、请详细说明该选项的含义.
2、请详细说明该选项的使用场景.
3、请使用具体的示例说明该选项的使用方式.
4、请详细说明该选项使用的注意事项.

在 Mooncake 与 vLLM(如基于 `MooncakeConnector` 的 PD 分离或 Mooncake Store 集成)的部署与性能调优中, `transfer_engine_topology_dump` 是一个非常核心的本地拓扑探测与诊断工具.

下面结合 Mooncake 底层机制与 vLLM 集成实战, 为你详细解析 `--backend {auto,te,tent}` 选项.

---

### 1. 该选项的含义

`transfer_engine_topology_dump` 的核心作用是初始化 Mooncake 传输引擎并打印当前节点探测到的硬件/网络拓扑结构(包括 CPU NUMA 节点、GPU/NPU/XPU 设备、RDMA 网卡 HCA 及其亲和性/优先级关系).

`--backend {auto,te,tent}` 用于指定执行拓扑发现与解析时所采用的传输引擎后端:

* `te`(Classic Transfer Engine, 经典传输引擎 / TE v1):
  Mooncake 早期的主流传输引擎实现. 它通过静态拓扑发现生成经典的 NIC 优先级矩阵(Priority Matrix)(例如按 PCIe/NUMA 距离将同一设备关联的网卡分为首选 `rank 0` 和备选/回退 `rank 1` 两级列表).
* `tent`(Mooncake TENT, Transfer Engine NEXT):
  Mooncake 面向异构集群的下一代点对点数据传输运行时. TENT 采用声明式架构, 支持动态传输选择、基于遥测的多路切片喷洒(Slice Spraying)、运行时故障转移(Failover), 以及更广泛的异构硬件(如 NVIDIA CUDA、AMD ROCm、Huawei Ascend、Cambricon MLU、Intel XPU、Google TPU 等). `tent` 拥有独立的拓扑探测模块, 除了兼容经典优先级矩阵外, 还支持原生的 `{"nics": [...], "mems": [...]}` 拓扑描述格式.
* `auto`(默认值):
  自动探测模式, 其行为完全跟随环境变量 `MC_USE_TENT` 和 `MC_USE_TEV1`(`MC_USE_TEV1` 是早期的兼容别名).
  * 当环境中设置了 `MC_USE_TENT` 或 `MC_USE_TEV1` 时, `auto` 自动选择 `tent`.
  * 当两者均未设置(unset)时, `auto` 默认选择 `te`.

---

### 2. 该选项的使用场景

1. 生产环境排障: 还原 vLLM / Store 进程真实生效的拓扑(推荐 `auto`)
   在部署 vLLM `MooncakeConnector` 进行 Prefill-Decode 分离, 或挂载 Mooncake Store 时, 如果出现 RDMA 建链失败、传输带宽远低于预期(跨 NUMA/跨 QPI/UPI 绕行), 或出现某些硬件上"NIC 只能访问同一 PIX PCIe 域内 GPU 显存"引发的错误, 需要在完全一致的运行环境变量下使用默认 `auto` 模式, 验证推理 Worker 实际使用的是 `te` 还是 `tent`, 以及对应的设备-网卡映射是否正确.
2. 引擎迁移与基线对比(对比 `te` 与 `tent`)
   在考虑从经典 TE 迁移至 TENT(例如为了利用 TENT 的多轨 Slice Spraying 打破经典 TE 单路径单 worker 线程的带宽瓶颈)时, 无需反复修改当前 Shell 的环境变量, 直接用 `--backend te` 和 `--backend tent` 分别导出并对比同一台物理机的探测差异(如发现的网卡数量、设备命名/前缀、NUMA 归属是否一致).
3. 编写或校验自定义拓扑 JSON(`MC_CUSTOM_TOPO_JSON` / `MC_TENT_CONF`)
   在云主机/虚拟机环境下(常见扁平化的虚拟 PCIe 树, 导致自动拓扑发现把所有 HCA 并列绑定给同一张 GPU), 或者需要强制指定每张 GPU 独占特定 HCA 时, 通常需要先 dump 一份基础 JSON 作为模板, 修改后再通过 `MC_CUSTOM_TOPO_JSON` 或 `MC_TENT_CONF` 注入. 使用 `--backend` 可以精准校验配置在目标后端下是否被正确加载与解析.
4. 特定异构加速卡的 Bring-up 与调试(必须用 `tent`)
   对于 Intel XPU(`USE_XPU=ON`)以及仅在 TENT 中实现的传输后端(如部分基于 TENT 的 MemFabric / PJRT 等后端), 经典 TE 完全不支持. 此时必须显式指定 `--backend tent`(或在设置 `MC_USE_TENT=1` 后走 `auto`)来验证设备与拓扑识别是否正常.

---

### 3. 具体使用示例

#### 示例 1: 默认 `auto` 模式, 跟随当前环境配置
```bash
# 情况 A: 未设置 MC_USE_TENT / MC_USE_TEV1, auto 实际调用经典 te 后端
unset MC_USE_TENT MC_USE_TEV1
transfer_engine_topology_dump

# 情况 B: 已启用 TENT 环境变量, auto 自动切换为 tent 后端
export MC_USE_TENT=1
transfer_engine_topology_dump
```
经典 `te` 输出通常为设备到 NIC 优先级二维数组的 JSON 映射, 例如:
```json
Local topology: {
  "cpu:0": [ [ "mlx5_bond_0", "mlx5_bond_1" ], [ "mlx5_bond_2", "mlx5_bond_3" ] ],
  "cuda:0": [ [ "mlx5_bond_0" ], [] ],
  "cuda:1": [ [ "mlx5_bond_1" ], [] ]
}
```

#### 示例 2: 不修改当前环境变量, 显式对比 `te` 与 `tent` 的探测差异
在已经配置了生产环境变量的容器内, 直接通过 `--backend` 强制切换后端, 快速比对两者的识别结果:
```bash
# 强制以经典 TE 模式导出
transfer_engine_topology_dump --backend te > topo_te.json

# 强制以 TENT 模式导出
transfer_engine_topology_dump --backend tent > topo_tent.json

# 对比两者输出差异
diff -u topo_te.json topo_tent.json
```

#### 示例 3: 验证自定义拓扑配置(`MC_CUSTOM_TOPO_JSON` / `MC_TENT_CONF`)是否生效
```bash
# 1. 验证经典 TE 下的自定义拓扑文件
MC_CUSTOM_TOPO_JSON=/etc/mooncake/custom_topo.json \
  transfer_engine_topology_dump --backend te

# 2. 验证 TENT 下通过 MC_TENT_CONF 内联矩阵或指定自定义路径的效果
MC_TENT_CONF='{"topology":{"priority_matrix":{"cuda:0":[["mlx5_0"],["mlx5_1"]]}}}' \
  transfer_engine_topology_dump --backend tent
```

#### 示例 4: 配合 `MC_TE_FILTERS` 排查经典 TE 下的网卡过滤规则
在经典 TE 中如果存在管理网口或未接入 RDMA 交换机的无效 HCA, 常通过 `MC_TE_FILTERS` 指定白名单来验证过滤后的拓扑:
```bash
MC_TE_FILTERS="mlx5_0,mlx5_2" transfer_engine_topology_dump --backend te
```

---

### 4. 使用的注意事项

1. 警惕 `MC_USE_TENT=0` 的"存在即生效"陷阱(极易踩坑)
   Mooncake C++ 源码(`getenv("MC_USE_TENT") || getenv("MC_USE_TEV1")`)以及 vLLM 的 `MooncakeConnector`(`v in os.environ`)判断的是环境变量是否存在, 而不是校验其值是否为 `"1"` 或 `"true"`.
   * 错误做法: `export MC_USE_TENT=0`  --  此时在 `--backend auto` 下 依然会启用 TENT!
   * 正确做法: 如果要停用 TENT 并让 `auto` 回退到 `te`, 必须使用 `unset MC_USE_TENT MC_USE_TEV1`, 或者直接使用 `--backend te` 显式覆盖.

2. 确保编译期已启用 TENT(`-DUSE_TENT=ON`)
   如果安装的 `mooncake-transfer-engine` 源码编译时未开启 `-DUSE_TENT=ON`(或使用了未包含 TENT / 特定硬件驱动支持的裁剪版本), 执行 `--backend tent` 或设置 `MC_USE_TENT` 后走 `auto` 时会报错或无法初始化 TENT 运行时.

3. 环境变量覆盖对 Dump 结果的影响与优先级
   * 如果当前 Shell 中已经设置了 `MC_CUSTOM_TOPO_JSON`、`MC_TENT_CONF` 或 `MC_TE_FILTERS`, `transfer_engine_topology_dump` 输出的是经过覆盖/过滤后最终生效的拓扑, 而不是原始硬件自动发现结果. 排查裸机硬件连接时, 建议先清理相关环境变量.
   * 在 TENT 模式下, 如果同时设置了 `MC_TENT_CONF` 和 `MC_CUSTOM_TOPO_JSON`, `MC_CUSTOM_TOPO_JSON` 会生效并覆盖 `MC_TENT_CONF` 中的对应配置; 同时注意, 如果 `MC_TENT_CONF` 指向的文件不存在或 JSON 语法错误, TENT 会直接构造失败, 不会自动回退到默认发现.

4. 跨后端的格式与设备位置前缀(Location Prefix)差异
   * 虽然 TENT 兼容经典 TE 的优先级矩阵 JSON, 但 TENT 原生的 `{"nics": [...], "mems": [...]}` 格式文件不能直接喂给 `--backend te`.
   * 在部分异构平台上, 两个后端探测出的设备位置名称(Key)可能存在历史差异. 例如在 AMD ROCm 环境中, 经典 TE 使用 `rocm:N` 前缀, 而 TENT 在部分版本中使用 `hip:N`(较新版本 TENT 解析矩阵时会将 `rocm:N` 规范化为 `hip:N`, 但不可对同一设备同时混写 `rocm:N` 和 `hip:N`, 否则会冲突报错). 因此 `MC_CUSTOM_TOPO_JSON` 文件中的 Key 必须与对应后端 dump 出来的命名完全匹配.

5. 静态拓扑 Dump 与 TENT 动态运行时的边界
   对于 `--backend te`, dump 出的优先级矩阵几乎直接决定了其通信路径选择; 但对于 `--backend tent`, dump 仅反映静态发现的设备节点与基础亲和关系 -- TENT 在真实推理传输时还会结合 `MC_TENT_CONF` 中的 `policy` 策略、链路实时带宽/延迟遥测(EWMA)以及跨内存域分段中转(Staged Transfer, 如经由 Host DRAM 中转)做动态调度.

6. 与 vLLM 容器及运行环境保持一致
   在容器或 Kubernetes Pod 中排查 vLLM 问题时, 务必在与 vLLM Worker 相同的环境变量和挂载上下文中运行该命令(例如保持 `CUDA_VISIBLE_DEVICES`、`HIP_VISIBLE_DEVICES`、`ZE_AFFINITY_MASK`、`ASCEND_RT_VISIBLE_DEVICES` 一致, 昇腾 NPU 环境还需确保已 `source` CANN 的 `set_env.sh` 且挂载了 `/etc/hccn.conf`). 另外顺带一提, 在 vLLM 中一旦设置了 `MC_USE_TENT` 或 `MC_USE_TEV1`, `MooncakeConnector` 会主动禁用 Sleep Mode(`supports_sleep_mode` 返回 `False`), 部署时需一并考量.



-------------------------------------------------------------------------------------------




Q: 假设你是一位精通 LLM 以及 vllm 和 Mooncake 的高级开发人员, 我查看 transfer_engine_topology_dump 命令的帮助文档, 有如下选项:
```bash
  --use-custom-topo     Keep existing MC_CUSTOM_TOPO_JSON / TENT topology overrides (compare discover vs custom by running with and without this flag) (default:
                        False)
```
1、请详细说明该选项的含义.
2、请详细说明该选项的使用场景.
3、请使用具体的示例说明该选项的使用方式.
4、请详细说明该选项使用的注意事项.


在 Mooncake(以及基于 Mooncake 作为 KV Cache 传输层 / KV Store 的 vLLM PD 分离架构)中, `transfer_engine_topology_dump` 是用于排查和导出本地 Transfer Engine 所感知到的硬件与网络拓扑(CPU NUMA、GPU/NPU 显存域与 RDMA/RoCE 网卡 HCA 之间的亲和性及优先级关系)的诊断工具.

下面从资深 LLM 推理与 Mooncake 开发/运维的视角, 对 `--use-custom-topo` 选项进行详细拆解:

---

### 1. 该选项的含义

从帮助文档可以看出:
```bash
--use-custom-topo  Keep existing MC_CUSTOM_TOPO_JSON / TENT topology overrides
                   (compare discover vs custom by running with and without this flag) (default: False)
```

* 核心作用: 控制在初始化 `TransferEngine` 并导出拓扑之前, 是否保留环境中已设置的自定义拓扑覆盖配置(包括经典引擎使用的 `MC_CUSTOM_TOPO_JSON`, 以及新一代运行时 TENT 的拓扑覆盖配置如 `MC_TENT_CONF`).
* 默认行为(`False`, 不加该参数):
  为了确保运维人员能够随时看到机器"最真实的物理/系统拓扑", `transfer_engine_topology_dump` 在默认情况下会主动清空/屏蔽当前环境中的 `MC_CUSTOM_TOPO_JSON` 及相关 TENT 拓扑覆盖变量, 强制引擎执行自动拓扑发现(Auto-Discovery). 因此, 即使你在 Shell 里已经 `export MC_CUSTOM_TOPO_JSON=...`, 直接运行该命令输出的依然是硬件自动探测的原始结果.
* 启用该选项(`True`, 加上 `--use-custom-topo`):
  工具会原封不动地保留环境变量中的 `MC_CUSTOM_TOPO_JSON` 或 TENT 拓扑覆盖配置. 此时引擎初始化会加载你的自定义拓扑覆盖规则, 工具最终打印出来的是叠加自定义配置后、生产进程实际运行时真正生效的拓扑.

---

### 2. 使用场景

在 vLLM + Mooncake 生产部署(尤其是 PD 分离、大规模 RoCE/IB 集群、云上虚拟化环境、多卡多网卡环境)中, 主要应用于以下四个场景:

1. A/B 对比"自动发现拓扑"与"自定义拓扑"的差异
   这是帮助文档直接提示的用法: 不加该参数跑一次看硬件原始拓扑(`discover`), 加上该参数再跑一次看覆盖后的拓扑(`custom`), 确认自定义规则是否准确修改了目标 GPU/CPU 绑定的网卡优先级.
2. 排查 GPUDirect RDMA 跨域/PCIe 拓扑识别错误导致的传输失败或降速
   * 多卡跨 PIX 域报错: 在某些服务器上, 物理网卡只能正常访问同一 PCIe Bridge(同 PIX 域)下的 GPU 显存, 跨 Bridge 访问会触发 RDMA 建链或内存访问报错. 如果自动发现把远端网卡也列为了备选(fallback)或同级, 就需要通过 `MC_CUSTOM_TOPO_JSON` 强行限定每张卡只能使用同域的 HCA.
   * 云虚拟机扁平 PCIe 树(Flat PCI Tree): 在虚拟化环境中, PCIe 拓扑往往被虚拟化拉平, 导致自动发现认为所有网卡到所有 GPU 的距离完全相等(打平), 造成流量乱序或带宽打不满. 此时需要显式指定"一卡一网卡"的对应关系, 并用 `--use-custom-topo` 验证绑定是否成功.
3. 验证自定义配置是否真正生效(防静默回退)
   在实际排障中经常遇到"明明配了 `MC_CUSTOM_TOPO_JSON`, 但业务还是跑歪了"(例如 JSON 格式笔误、路径写错、设备 Key 如 `cuda:0` / `cpu:0` / `hip:0` / `npu:0` 命名不匹配, 导致 TENT 静默回退到自动发现). 通过加上 `--use-custom-topo` 可以直接观测加载后的结果, 避免"以为生效了但其实回退了"的误判.
4. 制作自定义拓扑文件的标准闭环(导出 -> 修改 -> 验证)
   当接手一台新集群机器时, 先不带 `--use-custom-topo` 跑一遍拿到标准的 JSON 模板; 在此基础上裁剪/调整优先级矩阵后保存为配置文件; 最后带上 `--use-custom-topo` 校验输出结果无误, 再将配置写入 vLLM 的启动脚本中.

---

### 3. 具体使用示例

假设我们有一台 2 卡 2 网卡的机器, 需要将 `cuda:0` 严格绑定到 `mlx5_0`, 将 `cuda:1` 严格绑定到 `mlx5_1`.

#### 步骤 1: 查看自动发现(Discover)的原始拓扑
不加 `--use-custom-topo`, 即使环境中已经存在配置也会被忽略:
```bash
transfer_engine_topology_dump
```
假设输出如下(自动发现把另一张网卡也列入了优先级矩阵的第二梯队 `rank 1`):
```json
{
  "cpu:0": [["mlx5_0", "mlx5_1"]],
  "cuda:0": [["mlx5_0"], ["mlx5_1"]],
  "cuda:1": [["mlx5_1"], ["mlx5_0"]]
}
```

#### 步骤 2: 编写自定义拓扑配置文件
为了禁止跨 PCIe 域回退(避免跨卡 RDMA 错误), 创建 `/etc/mooncake/custom_topo.json`, 删掉备选网卡:
```json
{
  "cpu:0": [["mlx5_0", "mlx5_1"]],
  "cuda:0": [["mlx5_0"]],
  "cuda:1": [["mlx5_1"]]
}
```

#### 步骤 3: 对比验证(加与不加 `--use-custom-topo`)
设置环境变量后分别执行:

```bash
export MC_CUSTOM_TOPO_JSON=/etc/mooncake/custom_topo.json

# 1. 不带 --use-custom-topo(工具会临时屏蔽 MC_CUSTOM_TOPO_JSON, 输出仍然是自动发现结果)
transfer_engine_topology_dump > /tmp/topo_discover.json

# 2. 带上 --use-custom-topo(保留 MC_CUSTOM_TOPO_JSON, 输出生效后的自定义拓扑)
transfer_engine_topology_dump --use-custom-topo > /tmp/topo_custom.json

# 3. 使用 diff 直观对比差异
diff -u /tmp/topo_discover.json /tmp/topo_custom.json
```
在 `/tmp/topo_custom.json` 中, 你应该能确认 `cuda:0` 下不再包含 `["mlx5_1"]`, 说明自定义覆盖已正确解析并生效.

#### 步骤 4: TENT 运行时(`MC_USE_TENT=1`)下的验证示例
如果你在环境中开启了 TENT 运行时, 并采用 `MC_TENT_CONF` 内联配置了拓扑优先级矩阵, 同样可以通过 `--use-custom-topo` 来验证 TENT 实际解析出的拓扑:
```bash
export MC_USE_TENT=1
export MC_TENT_CONF='{
  "topology": {
    "priority_matrix": {
      "cpu:0": [["mlx5_0"], ["mlx5_1"]],
      "cuda:0": [["mlx5_0"]],
      "cuda:1": [["mlx5_1"]]
    }
  }
}'

# 验证 TENT 内联覆盖后的拓扑
transfer_engine_topology_dump --use-custom-topo
```

#### 步骤 5: 应用到 vLLM PD 分离部署
验证无误后, 在启动 vLLM 实例(Prefill / Decode 节点)的环境变量中保留相同配置即可:
```bash
export MC_CUSTOM_TOPO_JSON=/etc/mooncake/custom_topo.json
vllm serve /path/to/model \
  --kv-transfer-config '{"kv_connector":"MooncakeConnector","kv_role":"kv_both"}'
```

---

### 4. 使用注意事项

1. 环境变量必须已导出(`export`)或行内传入
   `transfer_engine_topology_dump` 是一个独立的 CLI 进程. 如果你只在当前 Shell 定义了局部变量而没有 `export MC_CUSTOM_TOPO_JSON=...`, 即便加上 `--use-custom-topo`, 子进程也读不到该变量, 输出依然会是自动发现的结果.
2. 注意设备的 Location 键名(Key)必须与运行时严格匹配
   自定义矩阵中的 Key 必须与底层引擎发现的设备名称完全一致:
   * NVIDIA GPU: `cuda:0`, `cuda:1`, ...
   * CPU NUMA 节点: `cpu:0`, `cpu:1`, ...
   * 昇腾 Ascend NPU: `npu:0`, `npu:1`, ...(具体对应 `<user_device_id>`)
   * AMD GPU(ROCm): 经典 TE 与 TENT 存在前缀差异(如 `rocm:N` 与 `hip:N`; TENT 规范化为 `hip:N`, 且若在同一矩阵中同时指定同一设备的 `rocm:N` 和 `hip:N` 会引发冲突).
   如果 Key 写错, 自定义规则将无法绑定到对应硬件.
3. Classic TE 与 TENT 在配置文件格式与优先级上的差异
   * 格式差异: Classic TE 仅支持经典的 NIC 优先级矩阵 JSON; 而 TENT 既兼容经典优先级矩阵, 也支持 TENT 原生格式 `{"nics": [...], "mems": [...]}`. 不要把 TENT 原生格式拿去给 Classic TE 用.
   * 优先级与静默回退: 在 TENT 中, 如果 `MC_CUSTOM_TOPO_JSON` 与 `MC_TENT_CONF` 同时存在, 需要特别留意覆盖逻辑(`MC_CUSTOM_TOPO_JSON` 会映射/覆盖路径类配置 `topology/custom_json_path`, 而内联的 `topology/priority_matrix` 优先级通常高于外部文件 `custom_json_path`); 此外, 一旦文件路径不存在或解析失败, TENT 会回退到自动发现. 因此强烈建议在修改任意配置后都跑一遍 `--use-custom-topo` 核对最终输出.
4. 注意与设备过滤参数(如 `MC_TE_FILTERS` / `device_name`)的交集问题
   在 Classic Transfer Engine 中, 如果通过 `MC_TE_FILTERS` 或初始化参数指定了非空的设备过滤列表(如只允许 `mlx5_0`), 引擎会仅保留过滤列表与自定义拓扑 JSON 的交集; 如果二者没有交集(例如自定义 JSON 里只写了 `mlx5_1`), 引擎初始化会直接报错失败.
5. 该工具仅反映本地引擎视角的静态拓扑, 不代表全部运行时路由行为
   * `transfer_engine_topology_dump --use-custom-topo` 只负责验证本节点本地的设备-网卡映射表, 不会检测跨节点网络连通性(如交换机 PFC/RoCE 配置、子网互通或防火墙问题)以及对端节点的配置是否正确.
   * 在实际的 vLLM + Mooncake 运行时中, 如果启用了接收端亲和(如 `MC_ENABLE_DEST_DEVICE_AFFINITY`)、对端亲和(`MC_ENABLE_HCA_PEER_AFFINITY`)、API 层传入了显式的 NIC/Transport Hint, 或者触发了 Host 内存中转(Staged Transfer)及失败重试, 实际的数据流路由可能会在本地拓扑优先级之外受到额外调度策略的影响.
   * 在 PD 分离集群中, 务必确保 Prefill 节点和 Decode 节点各自都在本机使用 `--use-custom-topo` 核验过自身的拓扑配置(尤其当两类节点硬件机型或网卡槽位不同时).


-------------------------------------------------------------------------------------------




Q: 假设你是一位精通 LLM 以及 vllm 和 Mooncake 的高级开发人员, 我查看 transfer_engine_topology_dump 命令的帮助文档, 有如下选项:
```bash
  --custom-topo-json CUSTOM_TOPO_JSON
                        Path to custom topology JSON; sets MC_CUSTOM_TOPO_JSON (also honored by TENT as topology/custom_json_path) (default: None)
```
1、请详细说明该选项的含义.
2、请详细说明该选项的使用场景.
3、请使用具体的示例说明该选项的使用方式.
4、请详细说明该选项使用的注意事项.



-------------------------------------------------------------------------------------------





