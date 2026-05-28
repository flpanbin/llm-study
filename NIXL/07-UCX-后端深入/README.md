# 07 - UCX 后端深入

> 本章目标：理解 NIXL 最核心、最复杂的后端——UCX，掌握它如何把 NIXL 的抽象映射到 UCX 的底层 API。

---

## 7.1 UCX 是什么？

**UCX (Unified Communication X)** 是一个开源的高性能通信框架，由 Mellanox（现 NVIDIA）主导开发。它抽象了各种网络硬件（InfiniBand、RoCE、NVLink、TCP 等），提供统一的 API。

### UCX 的分层架构

```
┌─────────────────────────────────────────┐
│            UCP (Unified CP)             │  ← NIXL 主要使用这一层
│   高级 API：tag matching, RMA, AM       │
├─────────────────────────────────────────┤
│            UCT (Unified CT)             │
│   传输层：ib/rc, cuda_copy, tcp, self   │
├─────────────────────────────────────────┤
│            UCS (Unified CS)             │
│   基础组件：内存、线程、队列、配置       │
└─────────────────────────────────────────┘
```

**NIXL 使用 UCP 层**，因为它提供了：
- **RMA (Remote Memory Access)**：`put`/`get` 操作，对应 NIXL 的 READ/WRITE
- **Active Message (AM)**：用于通知机制
- **Endpoint (EP)**：连接抽象，封装了不同传输的底层细节
- **Memory Registration**：`ucp_mem_map`，生成 rkey

---

## 7.2 NIXL UCX 后端的核心类

UCX 后端由多个类协作完成：

```
nixlUcxEngine          ← 主引擎，继承 nixlBackendEngine
    │
    ├── nixlUcxContext     ← UCP context（全局配置、内存池）
    │
    ├── nixlUcxWorker[]    ← UCP worker（通信的调度单元）
    │   │
    │   └── nixlUcxEp[]    ← UCP endpoint（到远程 worker 的连接）
    │
    ├── nixlUcxPrivateMetadata  ← 本地内存注册信息
    │   ├── nixlUcxMem          ← ucp_mem_h（UCX 内存句柄）
    │   └── rkeyStr             ← 序列化的 rkey
    │
    ├── nixlUcxPublicMetadata   ← 远程内存访问信息
    │   ├── rkeys_[]            ← 解析后的 ucp_rkey
    │   └── conn                ← 到远程 Agent 的连接
    │
    ├── nixlUcxConnection       ← 连接信息
    │   └── eps[]               ← 到远程的 endpoint 列表
    │
    └── nixlUcxBackendH         ← 传输请求句柄
        ├── requests_[]         ← ucp_request* 列表
        ├── connections_        ← 涉及的连接集合
        └── notif               ← 完成后要发送的通知
```

### 三种引擎变体

```cpp
class nixlUcxEngine         ← 基础引擎（无 progress thread）
class nixlUcxThreadEngine   ← 单 progress thread
class nixlUcxThreadPoolEngine ← 线程池（多 worker + 多 thread）
```

---

## 7.3 内存注册：registerMem

```cpp
nixl_status_t nixlUcxEngine::registerMem(
    const nixlBlobDesc &mem,
    const nixl_mem_t &nixl_mem,
    nixlBackendMD *&out)
{
    // 1. 创建 UCX 内存注册参数
    ucp_mem_map_params_t params;
    // ... 设置 address, length, memory_type (HOST/CUDA) ...
    
    // 2. 调用 UCX 注册内存
    ucp_mem_h ucp_mem;
    ucs_status_t status = ucp_mem_map(ucp_context, &params, &ucp_mem);
    
    // 3. 获取序列化的 rkey（用于远程访问）
    void* rkey_buffer;
    size_t rkey_size;
    ucp_rkey_pack(ucp_context, ucp_mem, &rkey_buffer, &rkey_size);
    
    // 4. 创建 nixlUcxPrivateMetadata
    auto* md = new nixlUcxPrivateMetadata();
    md->mem = nixlUcxMem(ucp_mem, mem.len, mem.addr);
    md->rkeyStr = std::string((char*)rkey_buffer, rkey_size);
    ucp_rkey_buffer_release(rkey_buffer);
    
    out = md;
    return NIXL_SUCCESS;
}
```

**关键点：**
- `ucp_mem_map()` 把内存页固定（pin），防止被换出
- `ucp_rkey_pack()` 生成远程访问密钥，这个密钥需要发给远程节点
- `nixlUcxPrivateMetadata` 同时保存了本地 `ucp_mem_h` 和序列化的 rkey

### rkey 的流转

```
Node A (Target)                          Node B (Initiator)
    │                                         │
    ▼                                         │
registerMem(gpu_buf)                         │
    │                                         │
    ▼                                         │
ucp_rkey_pack → rkey_bytes                   │
    │                                         │
    ▼                                         │
getPublicData(rkey_bytes) ────────────────▶  │
    │  (通过 metadata 交换)                    │
    │                                         ▼
    │                              loadRemoteMD(rkey_bytes)
    │                                         │
    │                                         ▼
    │                              ucp_ep_rkey_unpack(ep, rkey_bytes)
    │                                         │
    │                                         ▼
    │                              生成 ucp_rkey（存到 nixlUcxPublicMetadata）
    │                                         │
    │ ◀──────────────── postXfer(READ) ───────│
    │                                         │
    ▼                                         │
ucp_put_nbi(ep, local_addr, remote_addr, rkey)  ← 使用 rkey 访问远程内存
```

---

## 7.4 连接管理

### 7.4.1 Worker 地址

每个 UCX worker 有一个唯一的地址（`worker_address`），远程需要这个地址才能创建 endpoint。

```cpp
nixl_status_t nixlUcxEngine::getConnInfo(nixl_blob_t &str) const {
    // 序列化 worker 地址 + 其他连接信息
    str = workerAddr;  // 在构造时已获取 ucp_worker_get_address
    return NIXL_SUCCESS;
}
```

### 7.4.2 建立连接

```cpp
nixl_status_t nixlUcxEngine::connect(const std::string &remote_agent) {
    // 1. 获取之前 loadRemoteConnInfo 保存的远程 worker 地址
    auto conn = getConnection(remote_agent);
    
    // 2. 为每个本地 worker 创建一个到远程 worker 的 endpoint
    for (auto& local_worker : uws) {
        ucp_ep_params_t ep_params;
        ep_params.field_mask = UCP_EP_PARAM_FIELD_REMOTE_ADDRESS;
        ep_params.address = remote_worker_addr;
        
        ucp_ep_h ep;
        ucs_status_t status = ucp_ep_create(local_worker->get(), &ep_params, &ep);
        
        // 3. 保存 endpoint 到 connection
        conn->eps.push_back(std::make_unique<nixlUcxEp>(ep));
    }
    
    return NIXL_SUCCESS;
}
```

**注意：** UCX 的 "连接" 和传统 TCP 连接不同。UCX 的 endpoint 是轻量级的，底层可能使用 DCI（Dynamic Connected InfiniBand）或 RoCE 的 RC QP。

### 7.4.3 多 Worker 设计

```cpp
std::vector<std::unique_ptr<nixlUcxWorker>> uws;
```

NIXL UCX 后端可以配置多个 worker：
- **单 worker**：所有传输走一个 UCX worker，简单但可能成为瓶颈
- **多 worker**：传输可以分散到多个 worker，提升并行度
- **线程绑定**：每个 worker 可以绑定到特定线程/CPU

Worker 的选择策略（`getWorkerId`）：
```cpp
size_t getWorkerId(const nixl_opt_b_args_t *opt_args) const {
    // 默认：轮询选择
    return sharedWorkerIndex_.fetch_add(1) % uws.size();
}
```

---

## 7.5 传输流程

### 7.5.1 prepXfer

```cpp
nixl_status_t nixlUcxEngine::prepXfer(
    const nixl_xfer_op_t &operation,
    const nixl_meta_dlist_t &local,
    const nixl_meta_dlist_t &remote,
    const std::string &remote_agent,
    nixlBackendReqH *&handle,
    const nixl_opt_b_args_t *opt_args = nullptr) const
{
    // 1. 选择 worker
    size_t worker_id = getWorkerId(opt_args);
    nixlUcxWorker* worker = uws[worker_id].get();
    
    // 2. 创建请求句柄
    auto* req_handle = new nixlUcxBackendH(worker, worker_id);
    req_handle->reserve(local.descCount());
    
    // 3. 获取远程连接
    auto conn = getConnection(remote_agent);
    
    // 4. 对每个描述符，验证 metadata 有效性
    for (int i = 0; i < local.descCount(); i++) {
        auto* local_md = static_cast<nixlUcxPrivateMetadata*>(local.getMD(i));
        auto* remote_md = static_cast<nixlUcxPublicMetadata*>(remote.getMD(i));
        // 验证地址范围在注册区域内...
    }
    
    handle = req_handle;
    return NIXL_SUCCESS;
}
```

`prepXfer` 主要做验证和句柄组装，不涉及实际网络操作。

### 7.5.2 postXfer

```cpp
nixl_status_t nixlUcxEngine::postXfer(...) {
    // 1. 发送数据传输
    for (int i = 0; i < local.descCount(); i++) {
        void* local_addr = local.getAddr(i);
        void* remote_addr = remote.getAddr(i);
        size_t len = local.getLen(i);
        
        nixlUcxReq req;
        if (operation == NIXL_WRITE) {
            // 本地 put 到远程（对应 UCX put）
            req = ep->put(local_addr, len, remote_addr, remote_rkey);
        } else { // NIXL_READ
            // 从远程 get 到本地（对应 UCX get）
            req = ep->get(remote_addr, len, local_addr, remote_rkey);
        }
        
        // 2. 跟踪请求状态
        nixl_status_t ret = ucx_status_to_nixl(ucp_request_check_status(req));
        req_handle->append(ret, req, conn);
    }
    
    // 3. 如果有通知，暂存到 handle 中（在 checkXfer 返回 DONE 后发送）
    if (opt_args && opt_args->notif.has_value()) {
        req_handle->notification() = Notif(remote_agent, opt_args->notif.value());
    }
    
    return NIXL_IN_PROG;
}
```

**关键点：**
- UCX 的 `put`/`get` 是 **non-blocking** 的，返回 `ucp_request*`
- 请求可能立即完成（返回 `NULL` request）或异步完成
- 所有请求被收集到 `nixlUcxBackendH::requests_` 中

### 7.5.3 checkXfer

```cpp
nixl_status_t nixlUcxBackendH::status() {
    if (requests_.empty()) {
        return NIXL_SUCCESS;  // 没有待处理请求
    }
    
    // 1. 推进 UCX 状态机（处理网络事件）
    while (worker->progress())
        ;  // 循环直到没有新事件
    
    // 2. 检查最后一个请求（优化：如果最后一个没完成，前面的肯定也没完成）
    nixlUcxReq last_req = requests_.back();
    nixl_status_t ret = ucx_status_to_nixl(ucp_request_check_status(last_req));
    if (ret == NIXL_IN_PROG) {
        return NIXL_IN_PROG;
    }
    
    // 3. 检查所有请求，释放已完成的
    size_t incomplete = 0;
    for (auto req : requests_) {
        ret = ucx_status_to_nixl(ucp_request_check_status(req));
        if (ret == NIXL_SUCCESS) {
            worker->reqRelease(req);  // 释放 UCX request
        } else if (ret == NIXL_IN_PROG) {
            requests_[incomplete++] = req;  // 保留未完成的
        } else {
            return ret;  // 错误
        }
    }
    requests_.resize(incomplete);
    
    // 4. 如果全部完成且有待发通知，发送通知
    if (requests_.empty() && notif.has_value()) {
        // ... send notification via AM ...
    }
    
    return requests_.empty() ? NIXL_SUCCESS : NIXL_IN_PROG;
}
```

**`worker->progress()` 的作用：**
- UCX 是事件驱动的，但需要定期 "progress" 来处理完成事件
- `progress()` 内部会 poll 网络 CQ（Completion Queue），调用回调函数
- 如果启用了 progress thread，这个调用会快速返回（后台线程在做工作）

---

## 7.6 通知机制

UCX 后端使用 **UCP Active Message (AM)** 实现通知：

### 7.6.1 注册 AM Handler

```cpp
// 在引擎构造时注册
ucp_am_handler_param_t param;
param.field_mask = UCP_AM_HANDLER_PARAM_FIELD_ID |
                   UCP_AM_HANDLER_PARAM_FIELD_CB |
                   UCP_AM_HANDLER_PARAM_FIELD_ARG;
param.id = NOTIF_STR;  // AM ID
param.cb = notifAmCb;  // 回调函数
param.arg = this;      // 用户数据（引擎指针）
ucp_worker_set_am_recv_handler(worker, &param);
```

### 7.6.2 发送通知

```cpp
nixl_status_t nixlUcxEngine::genNotif(
    const std::string &remote_agent,
    const nixl_blob_t &msg) const
{
    auto conn = getConnection(remote_agent);
    auto& ep = conn->getEp(worker_id);
    
    // 通过 AM 发送消息
    // header = 发送方 agent 名（长度 + 字符串）
    // data = 消息内容
    nixlUcxReq req = ep->sendAM(NOTIF_STR, header, header_len, msg.data(), msg.size());
    
    // 等待完成或返回 IN_PROG
    ...
}
```

### 7.6.3 接收通知回调

```cpp
ucs_status_t nixlUcxEngine::notifAmCb(
    void *arg,                    // 引擎指针
    const void *header,           // header（发送方 agent 名）
    size_t header_length,
    void *data,                   // 消息内容
    size_t length,
    const ucp_am_recv_param_t *param)
{
    nixlUcxEngine* engine = static_cast<nixlUcxEngine*>(arg);
    
    // 1. 从 header 提取发送方 agent 名
    std::string remote_name((const char*)header, header_length);
    
    // 2. 从 data 提取消息
    std::string msg((const char*)data, length);
    
    // 3. 加入通知列表
    engine->appendNotif(remote_name, msg);
    
    return UCS_OK;
}
```

**AM 的优势：**
- 不依赖已有的传输请求，独立通道
- 轻量级，适合小控制消息
- 可以利用同一条网络连接（endpoint）

---

## 7.7 Progress Thread

### 为什么需要 Progress Thread？

UCX 的传输是异步的，但"异步"需要有人去 "poll" 网络事件。有两种模式：

| 模式 | 机制 | 适用场景 |
|------|------|----------|
| **应用驱动** | 应用每次 `checkXfer` 时调用 `progress()` | 传输密集，应用本身就在频繁检查 |
| **Progress Thread** | 后台线程持续 poll | 应用不能频繁检查，需要低延迟 |

### nixlUcxSharedThread

```cpp
class nixlUcxSharedThread : public nixlUcxThread {
protected:
    void run() override {
        // 创建 control pipe（用于线程唤醒/退出）
        pipe(controlPipe_);
        
        // 主循环
        while (threadActive_) {
            // 1. poll UCX worker 和网络 fd
            int ret = poll(fds, nfds, timeout);
            
            // 2. 如果有事件，调用 progress
            if (ret > 0) {
                for (auto* worker : workers_) {
                    while (worker->progress()) {}  // 处理所有事件
                }
            }
            
            // 3. 定期检查是否有新通知需要处理
            // ...
        }
    }
};
```

Progress thread 确保：
- 即使应用主线程在忙其他事情，网络事件也能及时处理
- 通知的延迟不依赖于应用的 `getNotifs` 调用频率
- 但会消耗一个 CPU 核心（或部分时间片）

---

## 7.8 UCX 后端文件结构

```
src/plugins/ucx/
├── ucx_backend.h        # nixlUcxEngine 类定义
├── ucx_backend.cpp      # 引擎实现（注册、传输、通知）
├── ucx_plugin.cpp       # 插件入口（create_engine/destroy_engine）
├── ucx_utils.h/cpp      # UCX 对象包装（worker、ep、context）
├── mem_list.h           # 内存列表管理
├── rkey.h/cpp           # rkey 序列化/反序列化
└── config.h/cpp         # 配置解析
```

---

## 7.9 课后练习

1. **思考题**：UCX 的 `ucp_mem_map` 会 pin 内存页。如果在 GPU 显存上注册大量内存，会有什么副作用？NIXL 的 "注册一次、多次传输" 设计如何缓解这个问题？
2. **代码题**：查看 `ucx_backend.cpp` 中的 `nixlUcxBackendH::release()`，解释当传输还在进行中时，它是如何尝试取消请求的。这个取消操作是同步的还是异步的？
3. **思考题**：`checkXfer` 中先检查最后一个请求再检查前面的，这种"逆序优化"在什么假设下成立？如果请求之间没有顺序保证，这个优化还安全吗？
4. **探索题**：查看 `ucx_utils.h`，找到 `nixlUcxWorker` 和 `nixlUcxEp` 的类定义，理解它们分别包装了 UCX 的哪些对象（`ucp_worker_h`? `ucp_ep_h`?）。
5. **思考题**：Progress thread 使用 `poll()` 等待网络事件。在 InfiniBand 网络中，`poll()` 等待的是什么文件描述符？（提示：和 Verbs 的 `comp_channel` 有关）

---

## 7.10 下节预告

下一章 **[08-高级示例与实战](08-高级示例与实战/)**，我们将学习 `expanded_two_peers.py`、GDS 示例、Etcd 元数据管理、以及 Remote Storage 示例，覆盖更多实际生产场景。
