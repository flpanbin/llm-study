# 03 - C++ API 详解

> 本章目标：逐行精读 `nixl.h`、`nixl_types.h`、`nixl_descriptors.h`，彻底搞懂每个 API 的语义和用法。

---

## 3.1 nixl_types.h —— 类型与枚举

这个头文件定义了 NIXL 的所有基础类型、枚举和常量。它是理解其他 API 的基石。

### 3.1.1 内存类型枚举

```cpp
enum nixl_mem_t {
    DRAM_SEG,   // CPU 内存
    VRAM_SEG,   // GPU 显存（HBM）
    BLK_SEG,    // 块存储
    OBJ_SEG,    // 对象存储
    FILE_SEG    // 文件（必须放在最后！）
};
```

**为什么 `FILE_SEG` 必须最后？**

查看后端代码你会发现，有些逻辑会遍历 `DRAM_SEG` 到 `FILE_SEG` 之前的所有类型，把 `FILE_SEG` 当作边界条件。这种设计简化了循环逻辑，但增加了类型扩展的约束。

### 3.1.2 传输操作枚举

```cpp
enum nixl_xfer_op_t {
    NIXL_READ,   // 从远程读数据到本地
    NIXL_WRITE   // 把本地数据写到远程
};
```

**注意**：操作是**从 initiator 的角度**定义的。
- `NIXL_READ` = initiator 从 target 读取（target 是被动的）
- `NIXL_WRITE` = initiator 向 target 写入（target 是被动的）

这和传统的 `send/recv` 语义不同！NIXL 使用的是 **one-sided RDMA 语义**（类似 `put/get`），target 不需要参与数据传输过程。

### 3.1.3 状态码枚举

```cpp
enum nixl_status_t {
    NIXL_IN_PROG = 1,           // 传输进行中（这是正数！）
    NIXL_SUCCESS = 0,            // 成功
    NIXL_ERR_NOT_POSTED = -1,    // 请求未提交
    NIXL_ERR_INVALID_PARAM = -2, // 参数错误
    NIXL_ERR_BACKEND = -3,       // 后端错误
    NIXL_ERR_NOT_FOUND = -4,     // 未找到（元数据/Agent）
    NIXL_ERR_MISMATCH = -5,      // 不匹配
    NIXL_ERR_NOT_ALLOWED = -6,   // 不允许的操作
    NIXL_ERR_REPOST_ACTIVE = -7, // 尝试 repost 一个仍在进行的传输
    NIXL_ERR_UNKNOWN = -8,       // 未知错误
    NIXL_ERR_NOT_SUPPORTED = -9, // 不支持
    NIXL_ERR_REMOTE_DISCONNECT = -10, // 远程断开
    NIXL_ERR_CANCELED = -11,     // 已取消
    NIXL_ERR_NO_TELEMETRY = -12  // 无遥测数据
};
```

**重要设计**：`NIXL_IN_PROG = 1` 是正数！这意味着：
```cpp
nixl_status_t status = agent.getXferStatus(handle);
if (status > 0) {
    // 还在传输中
} else if (status == NIXL_SUCCESS) {
    // 完成了
} else {
    // 出错了（负数）
}
```

### 3.1.4 线程同步模式

```cpp
enum class nixl_thread_sync_t {
    NIXL_THREAD_SYNC_NONE,     // 无同步（默认）
    NIXL_THREAD_SYNC_STRICT,   // 严格同步
    NIXL_THREAD_SYNC_RW        // 读写同步
};
```

这个枚举用于 Agent 配置，控制内部线程安全级别。

### 3.1.5 核心类型别名

```cpp
using nixl_backend_t = std::string;           // 后端名称，如 "UCX"
using nixl_blob_t = std::string;              // 二进制数据块（用 string 存储字节数组）
using nixl_mem_list_t = std::vector<nixl_mem_t>;
using nixl_b_params_t = std::unordered_map<std::string, std::string>;  // 后端参数
using nixl_notifs_t = std::unordered_map<std::string, std::vector<nixl_blob_t>>;  // 通知
```

**`nixl_blob_t` 为什么是 `std::string`？**

官方注释解释得很清楚：
> `std::string` supports `\0` natively, so it can be looked as a `void*` of data with specified length.

`std::string` 内部存储了长度信息，可以安全地包含任意二进制数据（包括 `\0`），比 `std::vector<uint8_t>` 更轻量且方便。

### 3.1.6 可选参数结构体

```cpp
struct nixlAgentOptionalArgs {
    std::vector<nixlBackendH*> backends;   // 指定后端列表（限制候选后端）
    std::optional<nixl_blob_t> notif;      // 通知消息（新 API）
    nixl_blob_t notifMsg;                   // 通知消息（旧 API，已废弃）
    bool hasNotif = false;                  // 是否有通知（旧 API，已废弃）
    bool skipDescMerge = false;             // 是否跳过描述符合并（已废弃）
    bool includeConnInfo = false;           // 部分元数据是否包含连接信息（已废弃）
    std::string ipAddr;                     // 对等节点 IP
    int port = default_comm_port;           // 端口（默认 8888）
    std::string metadataLabel;              // ETCD 元数据标签
    nixl_blob_t customParam;                // 后端自定义参数
};
using nixl_opt_args_t = nixlAgentOptionalArgs;
```

这个结构体用于几乎所有 Agent API 的可选参数。注意新旧 API 的兼容设计：`notif` 是新的推荐方式，`notifMsg`/`hasNotif` 保留但不推荐。

### 3.1.7 遥测数据结构

```cpp
struct nixlXferTelemetry {
    chrono_point_t startTime;       // 传输提交时间
    chrono_period_us_t postDuration; // post 操作耗时
    chrono_period_us_t xferDuration; // 实际传输耗时
    size_t totalBytes;               // 传输总字节数
    size_t descCount;                // 描述符数量（合并后的）
};
```

### 3.1.8 关键常量

```cpp
constexpr int default_comm_port = 8888;     // 默认通信端口
extern const std::string default_metadata_label;          // "default"
extern const std::string default_partial_metadata_label;  // "default_partial"
#define NIXL_INIT_AGENT ""              // prepXferDlist 中表示"本地Agent"
extern const std::string nixl_null_agent;  // 无效 Agent 名
```

---

## 3.2 nixl_descriptors.h —— 描述符系统

描述符是 NIXL 最核心的数据结构之一。它用统一的方式描述不同内存/存储类型上的数据区域。

### 3.2.1 基础描述符结构

虽然头文件中的实现较复杂（使用了模板和继承），但概念上很简单：

```cpp
// 注册描述符（概念示意）
struct nixlRegDesc {
    void* addr;           // 地址/偏移
    size_t len;           // 长度
    int devId;            // 设备 ID
    std::string extra;    // 额外信息（路径、key 等）
};

// 传输描述符（概念示意）
struct nixlXferDesc {
    void* addr;
    size_t len;
    int devId;
    nixlBackendMD* metadata;  // 后端元数据指针
};
```

### 3.2.2 描述符列表类

```cpp
// 注册描述符列表
class nixl_reg_dlist_t;

// 传输描述符列表  
class nixl_xfer_dlist_t;

// 远程描述符列表（用于 prepMemView）
class nixl_remote_dlist_t;

// 本地描述符列表（用于 prepMemView）
class nixl_local_dlist_t;
```

描述符列表支持的操作（概念）：
- 构造：从单个描述符或多个描述符构建
- 追加：`push_back()`
- 序列化/反序列化：用于网络传输描述符
- 索引访问：`operator[]`

### 3.2.3 描述符合并优化

NIXL 内部会自动**合并相邻的描述符**：

```
原始描述符：[addr=0x1000, len=4096], [addr=0x2000, len=4096]
合并后：    [addr=0x1000, len=8192]  （如果连续且同设备）
```

这减少了后端需要处理的描述符数量，提升性能。可以通过 `skipDescMerge` 关闭（但已废弃，现在默认启用）。

---

## 3.3 nixl.h —— Agent 主 API

这是 NIXL 最重要的头文件，定义了 `nixlAgent` 类的全部公共接口。我们按功能分组讲解。

### 3.3.1 构造与析构

```cpp
nixlAgent(const std::string &name, const nixlAgentConfig &cfg);
~nixlAgent();
```

- `name`：**全局唯一**的 Agent 名称，用于标识本节点
- `cfg`：Agent 配置（是否启用 ETCD、是否启用 progress thread 等）

**移动删除的原因：**
```cpp
nixlAgent(nixlAgent&&) noexcept = delete;
nixlAgent &operator=(nixlAgent&&) noexcept = delete;
```

Agent 内部持有：
- 已注册内存的 metadata（指针集合）
- 后端引擎实例
- 远程 Agent 的连接和缓存

这些状态不能安全地移动。如果你需要"转移"Agent 所有权，应该用 `std::unique_ptr<nixlAgent>` 包装。

### 3.3.2 插件与后端管理

```cpp
// 发现可用插件
nixl_status_t getAvailPlugins(std::vector<nixl_backend_t> &plugins);

// 获取插件参数信息（创建前）
nixl_status_t getPluginParams(const nixl_backend_t &type,
                               nixl_mem_list_t &mems,
                               nixl_b_params_t &params) const;

// 获取已创建后端的参数
nixl_status_t getBackendParams(const nixlBackendH* backend,
                                nixl_mem_list_t &mems,
                                nixl_b_params_t &params) const;

// 创建后端实例
nixl_status_t createBackend(const nixl_backend_t &type,
                             const nixl_b_params_t &params,
                             nixlBackendH* &backend);
```

**典型使用流程：**

```cpp
nixlAgent agent("node-0", config);

// 1. 看看有哪些插件可用
std::vector<nixl_backend_t> plugins;
agent.getAvailPlugins(plugins);  // 返回 ["UCX", "GDS", "POSIX", ...]

// 2. 查询 UCX 插件支持什么内存类型、需要什么参数
nixl_mem_list_t mems;
nixl_b_params_t params;
agent.getPluginParams("UCX", mems, params);
// mems = [DRAM_SEG, VRAM_SEG]
// params = {"device": "mlx5_0", ...}  (参数名和默认值)

// 3. 创建 UCX 后端（可以修改 params 再传入）
nixlBackendH* ucx_backend;
agent.createBackend("UCX", params, ucx_backend);
```

### 3.3.3 内存注册与注销

```cpp
nixl_status_t registerMem(const nixl_reg_dlist_t &descs,
                           const nixl_opt_args_t* extra_params = nullptr);

nixl_status_t deregisterMem(const nixl_reg_dlist_t &descs,
                             const nixl_opt_args_t* extra_params = nullptr);
```

**`extra_params` 的作用：**
- `extra_params->backends`：只向指定的后端注册（不指定则向所有支持该内存类型的后端注册）

**示例：**

```cpp
// 注册一块 CPU 内存到所有支持 DRAM 的后端
nixl_reg_dlist_t descs(DRAM_SEG);
descs.addDesc(0x7f0000000000, 1024*1024, 0);  // addr, len, devId
agent.registerMem(descs);

// 只注册到 UCX 后端
nixl_opt_args_t opt;
opt.backends.push_back(ucx_backend);
agent.registerMem(descs, &opt);

// 注销
agent.deregisterMem(descs);
```

### 3.3.4 内存查询

```cpp
nixl_status_t queryMem(const nixl_reg_dlist_t &descs,
                        std::vector<nixl_query_resp_t> &resp,
                        const nixl_opt_args_t *extra_params) const;
```

`queryMem` 用于查询内存/存储的信息，比如：
- 这块内存是否已经被注册？
- 注册到了哪些后端？
- 后端的具体参数是什么？

返回的 `nixl_query_resp_t` 是 `std::optional<nixl_b_params_t>`，如果没有注册则为 `std::nullopt`。

### 3.3.5 连接管理

```cpp
nixl_status_t makeConnection(const std::string &remote_agent,
                              const nixl_opt_args_t* extra_params = nullptr);
```

**注意**：这不是必须的！
- 如果调用时远程 metadata 已加载，会主动建立所有共同后端的连接
- 如果不调用，连接会在**第一次传输时**惰性建立
- 预连接的好处是避免第一次传输的延迟惩罚

### 3.3.6 传输请求准备（Combined Flow）

```cpp
nixl_status_t createXferReq(const nixl_xfer_op_t &operation,
                             const nixl_xfer_dlist_t &local_descs,
                             const nixl_xfer_dlist_t &remote_descs,
                             const std::string &remote_agent,
                             nixlXferReqH* &req_hndl,
                             const nixl_opt_args_t* extra_params = nullptr) const;
```

这是最直接的传输请求创建方式。参数含义：

| 参数 | 含义 |
|------|------|
| `operation` | `NIXL_READ` 或 `NIXL_WRITE` |
| `local_descs` | 本地内存描述符列表 |
| `remote_descs` | 远程内存描述符列表 |
| `remote_agent` | 目标 Agent 名称 |
| `req_hndl` | 输出：传输请求句柄 |
| `extra_params->notif` | 可选：传输完成后发送的通知消息 |
| `extra_params->backends` | 可选：限制候选后端 |

**内部流程：**
1. 验证 local_descs 中的地址是否已注册
2. 验证 remote_descs 对应的远程 metadata 是否已加载
3. 根据内存类型选择最优后端
4. 将 metadata 指针填入每个描述符
5. 创建 `nixlXferReqH` 句柄

### 3.3.7 传输请求准备（Prepped Flow）

```cpp
// 准备本地描述符列表
nixl_status_t prepXferDlist(const nixl_xfer_dlist_t &descs,
                             nixlDlistH* &dlist_hndl,
                             const nixl_opt_args_t *extra_params = nullptr) const;

// 准备远程/本地描述符列表（带 agent 名）
nixl_status_t prepXferDlist(const std::string &agent_name,
                             const nixl_xfer_dlist_t &descs,
                             nixlDlistH* &dlist_hndl,
                             const nixl_opt_args_t* extra_params = nullptr) const;

// 用索引创建传输请求
nixl_status_t makeXferReq(const nixl_xfer_op_t &operation,
                           const nixlDlistH* local_side,
                           const std::vector<int> &local_indices,
                           const nixlDlistH* remote_side,
                           const std::vector<int> &remote_indices,
                           nixlXferReqH* &req_hndl,
                           const nixl_opt_args_t* extra_params = nullptr) const;
```

**agent_name 的三种取值：**

| 值 | 含义 |
|----|------|
| `NIXL_INIT_AGENT` ("") | 这是本地描述符，作为 initiator 使用 |
| `"remote_name"` | 这是远程描述符，对应名为 remote_name 的 Agent |
| `本 Agent 自己的名字` | loopback 传输（自己传给自己） |

**Prepped Flow 的优势：**
- `prepXferDlist` 只做一次验证和预处理
- `makeXferReq` 只是索引查找和句柄组装，非常快
- 适合固定内存池、运行时选择不同块的场景

### 3.3.8 传输操作

```cpp
// 提交传输（非阻塞）
nixl_status_t postXferReq(nixlXferReqH* req_hndl,
                           const nixl_opt_args_t* extra_params = nullptr) const;

// 检查状态
nixl_status_t getXferStatus(nixlXferReqH* req_hndl) const;

// 预估传输耗时
nixl_status_t estimateXferCost(const nixlXferReqH* req_hndl,
                                std::chrono::microseconds &duration,
                                std::chrono::microseconds &err_margin,
                                nixl_cost_t &method,
                                const nixl_opt_args_t* extra_params = nullptr) const;

// 查询传输使用的后端
nixl_status_t queryXferBackend(const nixlXferReqH* req_hndl,
                                nixlBackendH* &backend) const;

// 释放传输请求
nixl_status_t releaseXferReq(nixlXferReqH* req_hndl) const;
```

**`postXferReq` 的返回值：**
- `NIXL_SUCCESS`：传输已完成（通常是极小的同步传输）
- `NIXL_IN_PROG`：传输已提交，正在进行中
- 负数：错误

**`getXferStatus` 的返回值：**
- `NIXL_IN_PROG`：还在传输
- `NIXL_SUCCESS`：已完成
- 负数：出错

**重复提交（repost）：**
```cpp
agent.postXferReq(handle);           // 第一次提交
while (agent.getXferStatus(handle) != NIXL_SUCCESS) {}
                                       // 等待完成
agent.postXferReq(handle);           // 第二次提交（同一 handle 复用）
```

### 3.3.9 内存视图 API（MemView）

```cpp
nixl_status_t prepMemView(const nixl_remote_dlist_t &dlist,
                           nixlMemViewH &mvh,
                           const nixl_opt_args_t *extra_params = nullptr) const;

nixl_status_t prepMemView(const nixl_local_dlist_t &dlist,
                           nixlMemViewH &mvh,
                           const nixl_opt_args_t *extra_params = nullptr) const;

void releaseMemView(nixlMemViewH mvh) const;
```

MemView 是用于 **RMA（Remote Memory Access）** 的高级抽象。它允许你预先准备一个远程内存的"视图"，然后通过 `nixlPut` / `nixlAtomicAdd` 等操作直接访问（这些操作在 C++ API 的后续版本中添加）。

### 3.3.10 通知 API

```cpp
// 获取收到的通知
nixl_status_t getNotifs(nixl_notifs_t &notif_map,
                         const nixl_opt_args_t* extra_params = nullptr);

// 发送独立通知（不绑定到传输）
nixl_status_t genNotif(const std::string &remote_agent,
                        const nixl_blob_t &msg,
                        const nixl_opt_args_t* extra_params = nullptr) const;
```

**通知的工作方式：**
- 可以在 `createXferReq`/`makeXferReq`/`postXferReq` 时通过 `extra_params->notif` 附加通知
- 传输完成后，目标 Agent 会收到通知
- `getNotifs` 是轮询式的，返回自上次调用以来收到的所有通知
- 通知内容是 `std::vector<nixl_blob_t>`，每个 blob 是一个字节串

**典型使用模式：**
```cpp
// 发送端：传输时附带通知
opt.notif = "Done_transfer_42";
agent.postXferReq(handle, &opt);

// 接收端：轮询通知
nixl_notifs_t notifs;
agent.getNotifs(notifs);
for (auto& [agent_name, msgs] : notifs) {
    for (auto& msg : msgs) {
        std::cout << "收到来自 " << agent_name << " 的通知: " << msg << "\n";
    }
}
```

### 3.3.11 元数据管理（Side Channel）

```cpp
// 获取本地元数据（序列化字节流）
nixl_status_t getLocalMD(nixl_blob_t &str) const;

// 获取部分元数据（只包含特定描述符的信息）
nixl_status_t getLocalPartialMD(const nixl_reg_dlist_t &descs,
                                 nixl_blob_t &str,
                                 const nixl_opt_args_t* extra_params = nullptr) const;

// 加载远程元数据
nixl_status_t loadRemoteMD(const nixl_blob_t &remote_metadata,
                            std::string &agent_name);

// 使远程元数据失效（断开连接）
nixl_status_t invalidateRemoteMD(const std::string &remote_agent);
```

**部分元数据的用途：**
- 在大规模集群中，完整元数据可能很大
- 如果只需要传输特定几块内存，可以只交换这部分的元数据
- `extra_params->includeConnInfo` 控制是否包含连接信息

### 3.3.12 元数据管理（Direct Channel / P2P / ETCD）

```cpp
// 发送本地元数据到远程节点或 ETCD
nixl_status_t sendLocalMD(const nixl_opt_args_t* extra_params = nullptr) const;
nixl_status_t sendLocalPartialMD(const nixl_reg_dlist_t &descs,
                                  const nixl_opt_args_t* extra_params = nullptr) const;

// 从远程节点或 ETCD 拉取元数据
nixl_status_t fetchRemoteMD(const std::string remote_name,
                             const nixl_opt_args_t* extra_params = nullptr);

// 使本地元数据在所有远程节点失效
nixl_status_t invalidateLocalMD(const nixl_opt_args_t* extra_params = nullptr) const;

// 检查远程元数据是否已加载
nixl_status_t checkRemoteMD(const std::string remote_name,
                             const nixl_xfer_dlist_t &descs) const;
```

**参数规则：**

| `ipAddr` | 行为 |
|----------|------|
| 未设置 | 发送到/从 ETCD 或中心元数据服务器操作 |
| 已设置 | 直接与指定 IP:port 的节点 P2P 交换 |

---

## 3.4 课后练习

1. **代码题**：写出一段 C++ 伪代码，展示完整的 Agent 生命周期：创建 → 发现插件 → 创建 UCX 后端 → 注册内存 → 获取元数据 → 加载远程元数据 → 创建传输请求 → post → check → release → 销毁。
2. **思考题**：`nixl_status_t` 中 `NIXL_IN_PROG = 1` 是正数，而错误码都是负数。这种设计相比"0 表示进行中，正数表示成功"有什么好处？
3. **思考题**：`createXferReq` 和 `prepXferDlist + makeXferReq` 在功能上是等价的，但 `makeXferReq` 多了 `local_indices` 和 `remote_indices` 参数。这个设计解决了什么实际问题？
4. **探索题**：查看 `src/api/cpp/nixl_params.h`，找到 `nixlAgentConfig` 的定义，列出所有可配置项并解释其作用。
5. **思考题**：为什么 `genNotif` 和传输通知是分离的？什么场景下需要发送独立通知？

---

## 3.5 下节预告

下一章 **[04-Python API 详解](04-Python-API详解/)**，我们将学习 NIXL 的 Python 接口，它比 C++ 更简洁、更适合快速实验。我们会看到 Python API 是如何在 C++ 之上做了一层更友好的封装的。
