# 08 - 高级示例与实战

> 本章目标：学习 NIXL 在实际生产场景中的高级用法，包括 Prepped Flow、GDS、Etcd 元数据管理和 Remote Storage。

---

## 8.1 expanded_two_peers.py —— 进阶双节点示例

`expanded_two_peers.py` 是 `basic_two_peers.py` 的增强版，展示了更多生产环境所需的特性。

### 8.1.1 新特性概览

| 特性 | basic | expanded |
|------|-------|----------|
| 后端选择 | 默认 UCX | 可通过 `--backend` 指定 |
| 内存注册 | 注册整个 tensor | 同样注册整个 tensor（强调"越少越大越好"） |
| 传输方式 | Combined Flow | Prepped Flow + Combined Flow 混用 |
| 传输次数 | 1 次 READ | 8 次 READ + 2 次 WRITE |
| 索引映射 | 一对一 | 支持索引重排（reverse） |
| 偏移传输 | 无 | 支持子区域传输（tensor 的前半/后半） |
| 数据验证 | 简单全 1 检查 | 更复杂的条件验证 |

### 8.1.2 Prepped Flow 实战

```python
# 1. 准备本地和远程描述符列表（只做一次）
initiator_tensors = [tensor[i, :] for i in range(tensor.shape[0])]  # 16 个 tensor
initiator_descs = agent.get_xfer_descs(initiator_tensors)
local_side = agent.prep_xfer_dlist("", initiator_descs)
remote_side = agent.prep_xfer_dlist("target", target_descs)

# 2. 创建 4 个 READ 句柄，每组 3 个 tensor
for start in range(4):
    idxs = [start, start + 4, start + 8]  # 如 [0,4,8], [1,5,9]...
    notif = f"Read idx {start},{start+4},{start+8}".encode()
    
    # 本地 idxs，远程 idxs[::-1]（反转！）
    handle = agent.make_prepped_xfer(
        "READ",
        local_side, idxs,           # 本地第 0,4,8 块
        remote_side, idxs[::-1],    # 远程第 8,4,0 块（反转映射！）
        notif
    )
    read_handles.append(handle)
```

**关键设计：**
- `prep_xfer_dlist` 只做一次，后续 `make_prepped_xfer` 只是索引组合，非常快
- 远程索引 `[::-1]` 实现了**数据重排**：本地第 0 块读到远程第 8 块的位置
- 同一个 `local_side`/`remote_side` 可以被多个 `make_prepped_xfer` 复用

### 8.1.3 子区域传输（Combined Flow）

```python
# 从 tensor 的 12,13 行写入 target，但只写"前半"或"后半"
r0, r1 = 12, 13
off0 = 0 if random.randint(0, 1) == 0 else tensor_size // 2  # 前半或后半
off1 = 0 if random.randint(0, 1) == 0 else tensor_size // 2
half_len = tensor_size // 2

# 本地描述符：偏移后的子区域
local_w0 = [
    (tensor[r0, :].data_ptr() + off0, half_len, local_dev),
    (tensor[r1, :].data_ptr() + off1, half_len, local_dev),
]

# 远程描述符：同样偏移
remote_w0 = [
    (base_addr + r0 * tensor_size + off0, half_len, remote_dev),
    (base_addr + r1 * tensor_size + off1, half_len, remote_dev),
]

local_w0_d = agent.get_xfer_descs(local_w0, mem_type=local_mem)
remote_w0_d = agent.get_xfer_descs(remote_w0, mem_type=remote_mem)

xfer_w0 = agent.initialize_xfer(
    "WRITE", local_w0_d, remote_w0_d, "target", write_notif0
)
```

**关键设计：**
- 注册时是**整个 tensor**，但传输时可以只传**其中一部分**
- 通过 `data_ptr() + offset` 计算子区域地址
- 描述符的 `len` 是子区域长度，不是整个 tensor 长度
- 只要子区域在已注册的地址范围内，NIXL 就允许传输

### 8.1.4 应用驱动的顺序控制

```python
# 先提交所有 READ
for h in read_handles:
    agent.transfer(h)

# 等待所有 READ 完成
for h in read_handles:
    while agent.check_xfer_state(h) != "DONE":
        pass

# 再提交 WRITE（保证 READ 在 WRITE 之前完成）
for h in write_handles:
    agent.transfer(h)
```

NIXL **不保证**不同传输请求之间的顺序。如果需要顺序，必须由应用通过 `check_xfer_state` 显式同步。

---

## 8.2 GDS 后端示例

`examples/python/nixl_gds_example.py` 展示了 GPUDirect Storage 的用法。

### GDS 的核心价值

传统 GPU 读文件路径：
```
SSD → CPU 内存 (DMA) → CPU 拷贝到 GPU 内存
         ↑ 两次拷贝！
```

GDS 路径：
```
SSD → GPU 内存 (GPUDirect DMA)
         ↑ 零拷贝！
```

### GDS 示例要点

```python
# 1. 创建 GDS 后端（注意：不是 UCX！）
config = nixl_agent_config(backends=["GDS"])
agent = nixl_agent("gds_test", config)

# 2. 注册 GPU 内存
gpu_buf = torch.empty((1024, 1024), device="cuda:0")
reg_descs = agent.register_memory(gpu_buf)

# 3. 注册文件（FILE_SEG）
# 文件描述符作为 devId，路径作为 extra 字符串
file_descs = agent.get_reg_descs(
    [(0, 4096, fd, "/path/to/file")],  # offset, len, fd, path
    mem_type="FILE"
)
agent.register_memory(file_descs)

# 4. 创建传输：GPU ← 文件（READ）
xfer = agent.initialize_xfer(
    "READ",
    agent.get_xfer_descs(gpu_buf),      # 本地：GPU
    agent.get_xfer_descs(file_descs),    # 远程：文件（loopback）
    "gds_test"  # loopback：自己传给自己
)

agent.transfer(xfer)
```

**关键区别：**
- GDS 不支持远程传输，所以 `remote_agent` 是自己
- 文件描述符需要预先 `open()`
- 传输操作虽然是 `READ`，但数据来源是文件，目标是 GPU

---

## 8.3 Etcd 元数据管理

`examples/cpp/nixl_etcd_example.cpp` 展示了使用 ETCD 作为中心元数据服务器。

### 为什么需要 ETCD？

在大型集群中（数百个节点），P2P 元数据交换不现实：
- 每个新节点需要和所有已有节点交换元数据 → O(N²) 复杂度
- 节点故障时需要通知所有相关节点 → 复杂的心跳管理

ETCD 提供：
- 中心化键值存储
- 自动的 TTL 和过期机制
- Watch 机制（节点可以订阅变化）

### Etcd 工作流程

```python
# 1. 启动 ETCD 服务（或在配置中指定已有 ETCD 集群）
# export NIXL_ETCD_ENDPOINTS=http://etcd-server:2379

# 2. 创建 Agent（ETCD 支持在编译时开启）
config = nixl_agent_config()
agent = nixl_agent("node-42", config)

# 3. 注册内存...
agent.register_memory(tensor)

# 4. 发送元数据到 ETCD（而不是 P2P）
agent.send_local_metadata()  # 自动发到 ETCD

# 5. 从 ETCD 拉取其他节点元数据
agent.fetch_remote_metadata("node-0")
agent.fetch_remote_metadata("node-1")
# ...

# 6. 失效自己的元数据（优雅退出）
agent.invalidate_local_metadata()
```

### 部分元数据 + Etcd

```python
# 只发送部分内存的元数据（减少 Etcd 存储和传输开销）
partial_descs = agent.get_reg_descs([tensor[0:4]])  # 只发前 4 块
agent.send_partial_agent_metadata(
    partial_descs,
    inc_conn_info=True,
    label="kv_cache_layer_0"  # ETCD 中的 key 标签
)

# 拉取特定标签的部分元数据
agent.fetch_remote_metadata("node-0", label="kv_cache_layer_0")
```

---

## 8.4 Remote Storage 示例

`examples/python/remote_storage_example/` 展示了 NIXL 在对象存储场景下的用法。

### 场景：推理中的 KV Cache 换入换出

大模型推理时，GPU 显存可能放不下所有请求的 KV Cache。此时需要：
1. 把不活跃的请求的 KV Cache **卸载**到远程存储
2. 当请求再次活跃时，从远程存储**加载**回 GPU

### 架构

```
┌─────────────┐         ┌─────────────┐         ┌─────────────┐
│   GPU VRAM  │ ◄─────► │  NIXL Agent │ ◄─────► │  S3 / Azure │
│  (KV Cache) │   GDS   │  (OBJ backend)│  HTTP   │  Blob Store │
└─────────────┘         └─────────────┘         └─────────────┘
```

### 关键代码模式

```python
# 1. 创建对象存储后端
config = nixl_agent_config(backends=["OBJ"])
agent = nixl_agent("storage_node", config)

# 2. 注册 GPU 内存
kv_cache = torch.empty((layers, num_heads, seq_len, head_dim), device="cuda")
gpu_descs = agent.register_memory(kv_cache)

# 3. 注册对象存储区域
# OBJ 类型的描述符：offset, len, key, bucket
obj_descs = agent.get_reg_descs(
    [(0, total_bytes, "request_12345_kv", "my-bucket")],
    mem_type="OBJ"
)
agent.register_memory(obj_descs)

# 4. 卸载：GPU → S3
offload_handle = agent.initialize_xfer(
    "WRITE",      # 把本地 GPU 数据写到远程对象
    agent.get_xfer_descs(kv_cache),
    agent.get_xfer_descs(obj_descs),
    "storage_node"  # loopback
)
agent.transfer(offload_handle)

# 5. 加载：S3 → GPU
load_handle = agent.initialize_xfer(
    "READ",       # 从远程对象读到本地 GPU
    agent.get_xfer_descs(kv_cache),
    agent.get_xfer_descs(obj_descs),
    "storage_node"
)
agent.transfer(load_handle)
```

---

## 8.5 性能最佳实践

从 expanded_two_peers.py 的注释和 NIXL 文档中，总结以下最佳实践：

### 内存注册

```python
# ❌ 不好：注册很多小块
for i in range(1000):
    agent.register_memory(small_buffer[i])

# ✅ 好：注册少量大块，传输时指定子区域
agent.register_memory(one_big_buffer)
# 传输时用 data_ptr() + offset 指定子区域
```

**原因：**
- 每次 `registerMem` 都有系统调用开销（`ucp_mem_map`、`cuFileBufRegister`）
- 后端的内部查找表也会变大

### Prepped vs Combined Flow

```python
# 场景 A：固定内存池，运行时选择不同块 → Prepped Flow
local_side = agent.prep_xfer_dlist("", blocks)
remote_side = agent.prep_xfer_dlist("remote", remote_blocks)
for batch in batches:
    handle = agent.make_prepped_xfer("READ", local_side, batch.local_idx,
                                      remote_side, batch.remote_idx)
    agent.transfer(handle)

# 场景 B：每次传输区域都不同 → Combined Flow
for task in tasks:
    handle = agent.initialize_xfer("READ", task.local, task.remote, "remote")
    agent.transfer(handle)
```

### 批量提交与同步

```python
# 批量提交多个独立传输（它们可以并行执行）
handles = []
for i in range(4):
    h = agent.initialize_xfer("READ", local[i], remote[i], "remote")
    agent.transfer(h)
    handles.append(h)

# 等待全部完成（可以用更高效的方式，如等最后一个）
for h in handles:
    while agent.check_xfer_state(h) != "DONE":
        pass
```

### 通知 vs 轮询

```python
# 低频率检查：用通知
agent.transfer(handle, notif_msg=b"Done")
while not agent.check_remote_xfer_done("remote", b"Done"):
    do_other_work()

# 高频率检查：直接轮询状态（通知也有开销）
while agent.check_xfer_state(handle) != "DONE":
    pass
```

---

## 8.6 课后练习

1. **代码题**：在 `expanded_two_peers.py` 中，`make_prepped_xfer` 的远程索引用了 `[::-1]` 反转。如果把反转去掉，数据会如何分布？画个示意图。
2. **思考题**：GDS 示例中为什么 `remote_agent` 是自己？如果试图用 GDS 做真正的跨节点传输会发生什么？
3. **实践题**：阅读 `examples/python/nixl_gds_example.py`，理解它是如何结合 `torch` 和文件描述符做 GPU 直接存储访问的。
4. **设计题**：假设你要设计一个 100 节点的 LLM 推理集群，使用 NIXL 做 KV Cache 的 PD 分离。你会选择 P2P 元数据交换还是 ETCD？为什么？
5. **性能题**：解释为什么" fewer, larger registrations reduce kernel calls and internal lookups"。查看 UCX 文档，`ucp_mem_map` 的内部实现和页表有什么关系？

---

## 8.7 下节预告

下一章 **[09-核心源码走读](09-核心源码走读/)**，我们将深入 NIXL 的核心实现，理解 Agent 内部的状态机、Plugin Manager 的加载机制、以及传输请求从创建到完成的完整数据流。
