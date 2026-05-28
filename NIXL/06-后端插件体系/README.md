# 06 - 后端插件体系

> 本章目标：理解 NIXL 的插件化架构，掌握 Plugin Manager 的工作原理和后端开发接口。

---

## 6.1 为什么需要插件架构？

NIXL 要支持多种传输后端：UCX（网络）、GDS（存储）、POSIX（文件）、S3（对象存储）……每种后端：
- 依赖不同的库（libucx、libcufile、libs3……）
- 有不同的初始化参数和配置
- 有不同的能力（有的支持远程，有的不支持）
- 可能有不同的版本，需要兼容

**如果全部静态链接到 NIXL 主库中：**
- 二进制体积爆炸
- 依赖链复杂（装 NIXL 必须装所有后端的依赖）
- 无法灵活扩展（新增后端必须重新编译 NIXL）

**NIXL 的解决方案：动态插件架构**
- 核心库只包含 Agent、Plugin Manager、公共基础设施
- 每个后端编译成独立的 `.so` 动态库
- 运行时按需加载
- 新增后端 = 新增一个 `.so` 文件，无需改动核心

---

## 6.2 插件发现与加载

### 6.2.1 插件搜索路径

Plugin Manager 在 NIXL 库加载时，搜索预配置或环境变量指定的目录：

```
默认搜索路径（按优先级）：
1. 环境变量 NIXL_PLUGIN_DIR 指定的目录
2. 编译时配置的安装目录（如 /usr/lib/nixl/plugins/）
3. 当前工作目录下的 plugins/ 子目录
```

查看你的 NIXL 安装：
```bash
# 如果通过 pip 安装
python -c "import nixl; print(nixl.__file__)"
# 然后查找附近的 .so 文件

# 如果通过源码安装
find /path/to/nixl/install -name "*.so" | grep plugin
```

### 6.2.2 插件验证流程

```
扫描插件目录中的所有 .so 文件
    │
    ▼
尝试 dlopen() 加载
    │
    ▼
检查是否导出必需的符号：
    - get_plugin_name
    - get_plugin_version
    - create_engine
    - destroy_engine
    - get_backend_mems
    - get_backend_options
    │
    ▼
验证 SB API 版本兼容性
    │
    ▼
保留在内存中，等待用户 createBackend 时实例化
```

**源码位置**：`src/core/nixl_plugin_manager.cpp`

---

## 6.3 插件接口（Plugin Manager API）

每个 NIXL 插件必须实现以下 C 接口（用于 Plugin Manager 发现和生命周期管理）：

### 6.3.1 信息查询接口

```cpp
// 返回插件名称，如 "UCX"
const char* get_plugin_name();

// 返回插件版本，如 "1.0.0"
const char* get_plugin_version();

// 返回支持的内存类型列表
nixl_mem_list_t get_backend_mems();

// 返回初始化参数及其默认值（key-value 字典）
nixl_b_params_t get_backend_options();
```

### 6.3.2 生命周期接口

```cpp
// 创建后端引擎实例
nixlBackendEngine* create_engine(const nixlBackendInitParams* params);

// 销毁后端引擎实例
void destroy_engine(nixlBackendEngine* engine);
```

### 6.3.3 版本兼容性

Plugin Manager 维护这些接口的 API 版本号。这允许：
- NIXL 核心升级后，旧插件仍能工作（向后兼容）
- 新插件在旧版 NIXL 上也能加载（向前兼容，部分功能可能受限）

---

## 6.4 南向接口（SB API）

SB API（South Bound API）是 Agent 与 Backend Engine 之间的标准接口。这是 NIXL 插件架构的核心。

### 6.4.1 后端引擎基类

所有后端必须继承 `nixlBackendEngine`（定义在 `src/api/cpp/backend/backend_engine.h`）：

```cpp
class nixlBackendEngine {
public:
    // ========== 构造与析构 ==========
    nixlBackendEngine(const nixlBackendInitParams* params);
    virtual ~nixlBackendEngine();

    // ========== 能力查询 ==========
    virtual bool supportsLocal() = 0;     // 节点内传输
    virtual bool supportsRemote() = 0;    // 跨节点传输
    virtual bool supportsNotif() = 0;     // 通知机制
    virtual nixl_mem_list_t getSupportedMems() = 0;

    // ========== 连接管理 ==========
    virtual nixl_status_t connect(const std::string& remote_agent) = 0;
    virtual nixl_status_t disconnect(const std::string& remote_agent) = 0;
    virtual nixl_status_t getConnInfo(nixl_blob_t& conn_info) = 0;
    virtual nixl_status_t loadRemoteConnInfo(const nixl_blob_t& conn_info) = 0;

    // ========== 内存管理 ==========
    virtual nixl_status_t registerMem(const nixlStringDesc& desc,
                                       nixl_mem_t mem_type,
                                       nixlBackendMD*& md) = 0;
    virtual nixl_status_t deregisterMem(nixlBackendMD* md) = 0;

    // ========== 元数据管理 ==========
    virtual nixl_status_t getPublicData(nixlBackendMD* md,
                                         nixl_blob_t& public_data) = 0;
    virtual nixl_status_t loadRemoteMD(const nixl_blob_t& remote_info,
                                        nixlBackendMD*& md) = 0;
    virtual nixl_status_t loadLocalMD(nixlBackendMD* local_md,
                                       nixlBackendMD*& md) = 0;
    virtual nixl_status_t unloadMD(nixlBackendMD* md) = 0;

    // ========== 传输操作 ==========
    virtual nixl_status_t prepXfer(const nixl_xfer_op_t& op,
                                    const nixl_xfer_dlist_t& local_descs,
                                    const nixl_xfer_dlist_t& remote_descs,
                                    const std::string& remote_agent,
                                    nixlBackendReqH*& handle) = 0;
    virtual nixl_status_t postXfer(nixlBackendReqH* handle) = 0;
    virtual nixl_status_t checkXfer(nixlBackendReqH* handle) = 0;
    virtual nixl_status_t releaseReqH(nixlBackendReqH* handle) = 0;

    // ========== 通知操作 ==========
    virtual nixl_status_t getNotifs(nixl_notifs_t& notif_map) = 0;
    virtual nixl_status_t genNotif(const std::string& remote_agent,
                                    const nixl_blob_t& msg) = 0;
};
```

### 6.4.2 能力标志决定必须实现的接口

根据 `supportsLocal()`、`supportsRemote()`、`supportsNotif()` 的返回值，某些接口可以不实现或做空操作：

| 方法 | 必须实现的条件 |
|------|---------------|
| `connect` / `disconnect` | `supportsLocal \|\| supportsRemote`（至少支持一种传输） |
| `getConnInfo` / `loadRemoteConnInfo` | `supportsRemote`（需要远程通信） |
| `getPublicData` / `loadRemoteMD` | `supportsRemote`（需要远程内存访问） |
| `loadLocalMD` | `supportsLocal`（需要本地传输） |
| `getNotifs` / `genNotif` | `supportsNotif`（需要通知机制） |

### 6.4.3 Metadata 基类

后端还需要继承 `nixlBackendMD` 来存储每块注册内存的元数据：

```cpp
class nixlBackendMD {
public:
    virtual ~nixlBackendMD() = default;
};
```

非常简单！后端可以自由定义子类，存储任何需要的信息：
- **UCX**：存储 `ucp_mem_h`（内存句柄）和序列化的 `ucp_rkey`（远程密钥）
- **GDS**：存储 `cuFileHandle` 和文件描述符信息
- **POSIX**：存储文件偏移量和 fd

### 6.4.4 传输请求基类

```cpp
class nixlBackendReqH {
public:
    virtual ~nixlBackendReqH() = default;
};
```

后端继承此类存储传输状态：
- **UCX**：存储 `ucp_request*`、完成标志、回调状态
- **GDS**：存储 `cuFileIOEvents` 或异步 I/O 状态

---

## 6.5 两个后端对比：UCX vs GDS

### UCX 后端（全能型）

```cpp
class nixlUcxBackend : public nixlBackendEngine {
public:
    bool supportsLocal() override  { return true; }
    bool supportsRemote() override { return true; }
    bool supportsNotif() override  { return true; }
    
    nixl_mem_list_t getSupportedMems() override {
        return {DRAM_SEG, VRAM_SEG};
    }
    
    // 实现全部 SB API 方法...
};
```

**特点：**
- 支持节点内（GPU↔CPU）和节点间（RDMA）传输
- 支持通知（通过 UCX active message）
- 需要建立 UCP worker 之间的连接
- 内存注册生成 rkey，远程需要 rkey 才能访问

### GDS 后端（精简型）

```cpp
class nixlGdsBackend : public nixlBackendEngine {
public:
    bool supportsLocal() override  { return true; }
    bool supportsRemote() override { return false; }
    bool supportsNotif() override  { return false; }
    
    nixl_mem_list_t getSupportedMems() override {
        return {VRAM_SEG, FILE_SEG};
    }
    
    // connect/disconnect: 直接返回 SUCCESS（无需连接）
    // getConnInfo/loadRemoteConnInfo: 不需要（不支持远程）
    // getNotifs/genNotif: 不需要（不支持通知）
    // loadLocalMD: 直接返回输入指针（无需转换）
    
    // 必须实现的只有：
    // registerMem, deregisterMem, prepXfer, postXfer, checkXfer, releaseReqH
};
```

**特点：**
- 只支持本地传输（从 NIXL Agent 角度看）
- 实际可能通过本地存储客户端（如 NFS/S3 客户端）访问远程存储
- 不需要连接、不需要通知
- 6 个核心方法即可工作

---

## 6.6 静态插件 vs 动态插件

NIXL 支持两种插件加载方式：

### 动态插件（默认）

```
编译：每个后端独立编译为 libnixl_ucx.so、libnixl_gds.so...
加载：运行时 dlopen()
优点：按需加载，减小主库体积，可独立升级
缺点：稍有一点点加载开销（可忽略）
```

### 静态插件

```
编译：后端代码直接链接到 libnixl.so 中
加载：程序启动时即存在
优点：微微微的性能优势（省了一次函数指针跳转）
缺点：主库体积大，不能独立升级后端
```

**Meson 构建选项控制：**
```bash
# 静态编译 UCX 和 GDS 后端
meson setup build -Dstatic_plugins=UCX,GDS

# 只编译特定后端
meson setup build -Denable_plugins=UCX,POSIX

# 排除某些后端
meson setup build -Ddisable_plugins=GDS
```

---

## 6.7 Agent 如何使用后端

回顾 Agent 的生命周期，看看后端在什么时候被调用：

```
1. createBackend("UCX", params)
   └── PluginManager::createEngine("UCX")
       └── dlopen "libnixl_ucx.so"
       └── 调用 create_engine(params) → 返回 nixlUcxBackend*
   └── 调用 backend->getConnInfo() → 保存连接信息
   └── 如果 supportsLocal: 调用 backend->connect(self_name)

2. registerMem(descs)
   └── 对每个 desc，找到支持其 mem_type 的后端
   └── 调用 backend->registerMem(desc, mem_type, md)
   └── 保存 md 指针
   └── 如果 supportsLocal: 调用 backend->loadLocalMD(md, local_md)

3. getLocalMD()
   └── 对每个支持 remote 的后端：
       └── 调用 backend->getConnInfo() → 加入 metadata
   └── 对每个已注册的内存：
       └── 调用 backend->getPublicData(md) → 加入 metadata
   └── 序列化所有信息

4. loadRemoteMD(remote_metadata)
   └── 反序列化，提取远程 Agent 名称
   └── 对每个后端的连接信息：
       └── 调用 backend->loadRemoteConnInfo(conn_info)
   └── 对每个远程内存标识符：
       └── 调用 backend->loadRemoteMD(public_data, remote_md)
   └── 保存 remote_md 指针

5. createXferReq(...)
   └── 选择最优后端
   └── 不需要调用 SB API（纯 Agent 内部逻辑）

6. postXferReq(handle)
   └── 调用 backend->postXfer(backend_handle)

7. getXferStatus(handle)
   └── 调用 backend->checkXfer(backend_handle)

8. releaseXferReq(handle)
   └── 调用 backend->releaseReqH(backend_handle)

9. invalidateRemoteMD(remote_agent)
   └── 调用 backend->disconnect(remote_agent)
   └── 调用 backend->unloadMD(remote_md) 对每个远程 metadata

10. ~nixlAgent()
    └── deregisterMem 所有剩余内存
    └── 调用每个 backend 的析构函数
```

---

## 6.8 课后练习

1. **思考题**：为什么 Plugin Manager 在 `dlopen` 后还要检查符号是否存在？直接调用不行吗？
2. **代码题**：如果要给 NIXL 写一个自定义后端（比如通过 `mmap` 做共享内存传输），根据 SB API，哪些方法是必须实现的？哪些可以空实现？
3. **思考题**：UCX 后端需要实现 20+ 个 SB API 方法，而 GDS 只需要 6 个。从软件工程角度，这种"全接口继承"的设计有什么优缺点？有没有更好的替代方案？
4. **探索题**：查看 `src/plugins/ucx/ucx_plugin.cpp`，找到 `create_engine` 和 `destroy_engine` 的实现，看看它们是怎么把 `nixlUcxBackend` 实例包装成插件的。
5. **思考题**：静态插件相比动态插件，"微微微的性能优势"具体指什么？在什么场景下这个优势可能变得显著？

---

## 6.9 下节预告

下一章 **[07-UCX 后端深入](07-UCX-后端深入/)**，我们将深入 NIXL 最核心、最复杂的后端——UCX。理解它是如何把 NIXL 的抽象映射到 UCX 的 UCP API 上的。
