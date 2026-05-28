# 02 - 核心概念详解

> 本章目标：彻底理解 NIXL 的五个核心抽象——Agent、Memory、Descriptor、Backend、Metadata。

---

## 2.1 Agent（传输代理）

### 概念

**Agent** 是 NIXL 的核心实体，每个参与数据传输的进程/节点都会创建一个 Agent。你可以把 Agent 理解为"传输管家"：

- 它管理本节点所有已注册的内存/存储
- 它维护与远程节点的连接和元数据缓存
- 它负责选择最佳后端来执行每次传输
- 它提供异步传输接口（post → check → done）

### 源码定义

在 `src/api/cpp/nixl.h` 中：

```cpp
class nixlAgent {
    private:
        const std::unique_ptr<nixlAgentData> data;  // PIMPL 模式，隐藏实现细节
    public:
        nixlAgent(const std::string &name, const nixlAgentConfig &cfg);
        ~nixlAgent();
        
        // 不允许移动（因为内部有复杂状态）
        nixlAgent(nixlAgent&&) noexcept = delete;
        nixlAgent &operator=(nixlAgent&&) noexcept = delete;
        
        // ... 各种方法
};
```

**设计细节：**
- 使用 **PIMPL (Pointer to Implementation)** 模式：公开头文件中只暴露接口，实现细节隐藏在 `nixlAgentData` 中
- **禁止移动构造/赋值**：Agent 内部有复杂的连接状态、内存注册状态，移动会导致状态混乱

### Agent 的生命周期

```
创建 Agent
    │
    ▼
创建 Backend（如 UCX）
    │
    ▼
注册内存（registerMem）
    │
    ▼
获取本地元数据（getLocalMD）
    │
    ▼
[与远程节点交换元数据]
    │
    ▼
加载远程元数据（loadRemoteMD）
    │
    ▼
建立连接（makeConnection）— 可选
    │
    ▼
创建传输请求 → 提交 → 检查状态 → 完成
    │
    ▼
销毁 Agent（自动清理所有资源）
```

### 多 Agent 场景

在分布式推理中，一个 DGX 服务器上通常只有一个 Agent（在 conductor 进程中），但这个 Agent 可以访问多个 GPU。每个 Agent 有一个**全局唯一的名字**（由推理平台分配）。

---

## 2.2 Memory Section（内存段）

### 概念

**Memory Section** 是 NIXL 对内存/存储的统一抽象。无论底层是 CPU 内存、GPU 显存、SSD 还是 S3 对象，对 NIXL 来说都是一段**可描述的区域**。

NIXL 支持的内存类型（`nixl_mem_t` 枚举，定义在 `nixl_types.h`）：

```cpp
enum nixl_mem_t {
    DRAM_SEG,   // CPU 内存（主机内存）
    VRAM_SEG,   // GPU 显存（HBM）
    BLK_SEG,    // 块设备（NVMe SSD 等）
    OBJ_SEG,    // 对象存储（S3、Azure Blob 等）
    FILE_SEG    // 文件（必须是最后一个）
};
```

### 为什么需要统一抽象？

想象没有 NIXL 的情况：
- GPU→GPU 传输：调用 UCX 的 RDMA API
- GPU→SSD 传输：调用 GDS 的 `cuFileRead/Write`
- CPU→S3 传输：调用 AWS S3 SDK
- 每种传输都要写不同的代码，管理不同的连接

有了 NIXL 的 Memory Section：
- 不管是什么类型，都用同样的 **Descriptor List** 描述
- Agent 自动根据内存类型选择后端
- 框架代码只需写一次

### Descriptor List（描述符列表）

描述符列表是 Memory Section 的具体表示。NIXL 有两种描述符列表：

#### ① 注册用描述符（`nixl_reg_dlist_t`）

用于 `registerMem` / `deregisterMem`：

| 字段 | 含义 | DRAM/VRAM | FILE | OBJ |
|------|------|-----------|------|-----|
| `addr` | 起始地址/偏移量 | 虚拟地址 | 文件偏移 | 对象内偏移 |
| `len` | 长度（字节） | 字节数 | 字节数（或 0 表示到 EOF） | 字节数 |
| `devID` | 设备 ID | 0 或 NUMA 节点 | 文件描述符 (fd) | key/bucket ID |
| `str` | 可选字符串 | - | 路径 + 访问模式 | 扩展 key + bucket |

#### ② 传输用描述符（`nixl_xfer_dlist_t`）

用于创建传输请求：

| 字段 | 含义 |
|------|------|
| `addr` | 起始地址/偏移量 |
| `len` | 长度 |
| `devID` | 设备 ID |
| `metadata` | 指向后端元数据的指针（`nixlBackendMD*`） |

**关键区别：** 传输描述符多了 `metadata` 字段，这是后端在 `registerMem` 时生成的内部数据结构指针。Agent 在创建传输请求时会自动填充这个字段。

### 内存注册的作用

```cpp
// 伪代码示意
agent.registerMem(desc_list);  // 对每个 desc，后端会：
// 1. UCX: 调用 ucp_mem_map() 固定内存，生成 rkey
// 2. GDS: 调用 cuFileBufRegister() 注册 GPU buffer
// 3. 返回 nixlBackendMD* 作为"钥匙"
```

**注册是"一次性的高成本操作"**：
- 内存页被固定（pin），防止被 OS 换出
- 后端生成远程访问所需的密钥（如 RDMA 的 rkey）
- 后续传输只需要引用已有的 metadata，无需重复注册

---

## 2.3 Backend（后端）

### 概念

**Backend** 是实际执行数据传输的插件。NIXL 通过插件架构支持多种后端，核心后端包括：

| 后端 | 全称 | 适用场景 | 支持内存类型 |
|------|------|----------|-------------|
| **UCX** | Unified Communication X | 网络传输（IB/RoCE/NVLink/TCP） | DRAM, VRAM |
| **GDS** | GPUDirect Storage | GPU 直接读写存储 | VRAM ↔ FILE/BLK |
| **POSIX** | POSIX I/O | 标准文件 I/O | FILE |
| **S3** | Amazon S3 / Object Store | 云对象存储 | OBJ |
| **Azure Blob** | Microsoft Azure Blob | Azure 云存储 | OBJ |

### Backend 的能力标志

每个后端有四个能力指示器（定义在 SB API 中）：

```cpp
bool supportsLocal();   // 是否支持节点内传输（如 GPU→CPU）
bool supportsRemote();  // 是否支持跨节点传输
bool supportsNotif();   // 是否支持通知机制
nixl_mem_list_t getSupportedMems();  // 支持哪些内存类型
```

**例子对比：**
- **UCX**：`supportsLocal=true, supportsRemote=true, supportsNotif=true`（全能型）
- **GDS**：`supportsLocal=true, supportsRemote=false, supportsNotif=false`（只处理本地存储）
  - GDS 不需要远程连接，因为它通过本地存储客户端（如 NFS/S3 客户端）间接访问远程存储

### 后端选择策略

当用户发起传输请求时，Agent 如何选择后端？

```
1. 查看源/目标内存类型
2. 找出本地支持这些内存类型的后端
3. 检查远程 Agent 的元数据，确认远程也有对应后端
4. 如果有多个候选后端，按优先级/性能选择（当前实现：第一个匹配）
5. 如果没有匹配后端，返回错误
```

---

## 2.4 Metadata（元数据）

### 概念

**Metadata** 是 Agent 之间建立通信所需的全部信息的序列化表示。它包含两部分：

1. **连接信息（Connection Info）**：每个支持远程通信的后端的连接地址/端口等
2. **内存注册信息（Remote Identifiers）**：每个已注册内存段对应的远程访问标识符

### 为什么需要 Metadata？

以 UCX 为例：
- Node A 注册了一块 GPU 内存
- UCX 生成了一个 **rkey**（remote key），远端需要这个 rkey 才能通过 RDMA 直接读写这块内存
- 但这个 rkey 不能凭空传给 Node B，需要通过**带外通道**（out-of-band）交换
- NIXL 的 Metadata 就是封装了这些信息的"包裹"

### Metadata 的两种交换方式

#### 方式一：旁路通道（Side Channel）

```python
# Node A
md = agent.get_local_metadata()  # 获取序列化的元数据
send_via_socket(md, node_b_ip)   # 通过 socket 发给 B

# Node B
md_from_a = recv_via_socket()
agent.load_remote_metadata(md_from_a)  # 解析并缓存
```

#### 方式二：中心化服务（Central Metadata Server）

```python
# Node A
agent.send_local_metadata()  # 自动发到 etcd/Redis

# Node B
agent.fetch_remote_metadata("node_a")  # 从 etcd 拉取
```

### Metadata 的缓存与动态性

NIXL 的 Metadata Handler 会缓存已加载的远程 Agent 元数据：

- **避免重复获取**：一次加载，多次传输复用
- **动态添加**：新节点加入时，只需把它的 metadata 发给现有节点
- **动态移除**：`invalidate_remote_md()` 会断开连接、清理缓存

```
Node C 新加入集群
    │
    ▼
Node C 获取自己的 metadata
    │
    ▼
通过 side channel/etcd 广播给 A 和 B
    │
    ▼
A.load_remote_md(C_md)  →  A 现在可以和 C 通信
B.load_remote_md(C_md)  →  B 现在可以和 C 通信
```

---

## 2.5 Transfer Request（传输请求）

### 概念

**Transfer Request** 是一次数据传输的完整描述。它的生命周期：

```
创建（createXferReq / prepXferDlist + makeXferReq）
    │
    ▼
提交（postXferReq）→ 状态变为 IN_PROG
    │
    ▼
检查状态（getXferStatus）→ IN_PROG / DONE / ERR
    │
    ▼
完成（DONE）后可以重新提交（repost），或释放（releaseXferReq）
```

### 两种创建方式

#### 方式 A：Combined Flow（简单直接）

```cpp
agent.createXferReq(
    NIXL_READ,              // 操作：从远程读
    local_descs,            // 本地描述符列表
    remote_descs,           // 远程描述符列表
    "remote_agent_name",    // 目标 Agent 名称
    req_handle              // 输出：传输请求句柄
);
```

**适用场景**：每次传输的内存区域都不同，无需复用。

#### 方式 B：Prepped Flow（高性能复用）

```cpp
// Step 1: 预先准备描述符列表（只需做一次）
agent.prepXferDlist(NIXL_INIT_AGENT, local_descs, local_handle);      // 本地侧
agent.prepXferDlist("remote", remote_descs, remote_handle);            // 远程侧

// Step 2: 用索引创建传输请求（可以反复做，换不同的索引组合）
agent.makeXferReq(
    NIXL_READ,
    local_handle,  {0, 2, 4},   // 本地用第 0, 2, 4 个描述符
    remote_handle, {1, 3, 5},   // 远程用第 1, 3, 5 个描述符
    req_handle
);

// Step 3: 传输完成后，可以用同样的 handle 换索引重新创建请求
// 或直接用同一个 req_handle repost
```

**适用场景**：传输的"内存块池"是固定的，运行时只是选择不同的块组合。避免重复的验证和预处理。

### 异步模型

```cpp
// 提交传输（非阻塞）
nixl_status_t status = agent.postXferReq(req_handle);
// 返回：NIXL_IN_PROG（传输已开始）或 NIXL_SUCCESS（已完成，小数据传输）

// 轮询检查状态
while (true) {
    status = agent.getXferStatus(req_handle);
    if (status == NIXL_SUCCESS) break;   // 完成
    if (status < 0) { /* 错误处理 */ }   // 出错
    // 做其他工作（非阻塞的关键！）
}
```

**重要约束**：同一个 `req_handle` 同时只能有一个活跃传输。必须等前一次 `DONE` 后才能再次 `post`。

---

## 2.6 概念关系总图

```
┌─────────────────────────────────────────────────────────────┐
│                        nixlAgent                            │
│  (name="node-0", 管理本节点所有传输)                          │
│                                                             │
│  ┌─────────────────────────────────────────────────────┐   │
│  │              Memory Sections                        │   │
│  │  ┌─────────┐ ┌─────────┐ ┌─────────┐               │   │
│  │  │DRAM_seg0│ │VRAM_seg0│ │FILE_seg0│ ...           │   │
│  │  │(cpu_buf)│ │(gpu_buf)│ │(ssd_file)│               │   │
│  │  └────┬────┘ └────┬────┘ └────┬────┘               │   │
│  │       │           │           │                     │   │
│  │       └───────────┴───────────┘                     │   │
│  │                   │                                 │   │
│  │              registerMem()                          │   │
│  │                   │                                 │   │
│  │                   ▼                                 │   │
│  │  ┌─────────────────────────────────────────────┐   │   │
│  │  │         Backend Metadata (nixlBackendMD*)    │   │   │
│  │  │  UCX: rkey + memh                            │   │   │
│  │  │  GDS: cuFileHandle                           │   │   │
│  │  └─────────────────────────────────────────────┘   │   │
│  └─────────────────────────────────────────────────────┘   │
│                                                             │
│  ┌─────────────────────────────────────────────────────┐   │
│  │              Backends (插件列表)                      │   │
│  │  ┌─────────┐ ┌─────────┐ ┌─────────┐               │   │
│  │  │  UCX    │ │   GDS   │ │  POSIX  │ ...           │   │
│  │  │(网络)    │ │(存储)    │ │(文件)    │               │   │
│  │  └─────────┘ └─────────┘ └─────────┘               │   │
│  └─────────────────────────────────────────────────────┘   │
│                                                             │
│  ┌─────────────────────────────────────────────────────┐   │
│  │         Remote Metadata Cache                       │   │
│  │  ┌─────────────┐ ┌─────────────┐                   │   │
│  │  │ "node-1"    │ │ "node-2"    │ ...               │   │
│  │  │ conn_info   │ │ conn_info   │                   │   │
│  │  │ remote_md   │ │ remote_md   │                   │   │
│  │  └─────────────┘ └─────────────┘                   │   │
│  └─────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

---

## 2.7 课后练习

1. **代码题**：查看 `src/api/cpp/nixl_types.h`，写出 `nixl_mem_t` 所有枚举值对应的字符串（使用 `nixlEnumStrings::memTypeStr`）。
2. **思考题**：为什么 `nixl_xfer_dlist_t` 和 `nixl_reg_dlist_t` 要设计成不同的结构？如果把它们合并有什么问题？
3. **思考题**：GDS backend 为什么 `supportsRemote=false`？从架构设计的角度解释为什么这是合理的。
4. **探索题**：查看 `src/api/cpp/nixl_descriptors.h`，找到 `nixl_reg_dlist_t` 和 `nixl_xfer_dlist_t` 的类定义，对比它们的差异。
5. **思考题**：Prepped Flow 相比 Combined Flow 的优势是什么？在什么场景下 Prepped Flow 没有意义？

---

## 2.8 下节预告

下一章 **[03-C++ API 详解](03-C++-API详解/)**，我们将逐行精读 `nixl.h`、`nixl_types.h`、`nixl_descriptors.h` 三个核心头文件，把每个 API 的语义、参数、返回值都讲清楚。
