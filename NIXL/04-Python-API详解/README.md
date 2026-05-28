# 04 - Python API 详解

> 本章目标：理解 NIXL Python API 的设计理念，掌握 `nixl_agent` 的所有常用方法。

---

## 4.1 Python API 的定位

NIXL 的 Python API 是**面向推理框架开发者**的高级封装。它在底层 C++ API（通过 pybind11 绑定）之上，提供了：

1. **更友好的接口**：自动处理 tensor 到描述符的转换
2. **资源管理**：RAII 包装器自动释放句柄
3. **状态简化**：把 C++ 的 `nixl_status_t` 转换成易读的字符串（`"DONE"`/`"PROC"`/`"ERR"`）
4. **类型多态**：支持 `torch.Tensor`、`numpy.ndarray`、元组列表等多种输入

### 架构层次

```
你的 Python 代码
      │
      ▼
nixl_agent (Python 封装, _api.py)
      │
      ▼
_bindings (pybind11 C++ 绑定)
      │
      ▼
nixlAgent (C++ 类, nixl.h)
      │
      ▼
Backend Engines (UCX, GDS, etc.)
```

**两个 Python 包：**
- `nixl`（PyPI 安装）：包含 `_api.py` + `_bindings` + 预编译的 C++ 库
- `nixl-meta`（源码构建）：用于元数据管理的辅助工具

---

## 4.2 核心类概览

### 4.2.1 `nixl_agent_config` —— Agent 配置

```python
class nixl_agent_config:
    def __init__(
        self,
        enable_prog_thread: bool = True,      # 是否启用 progress thread
        enable_listen_thread: bool = False,   # 是否启用监听线程（用于 P2P 元数据交换）
        listen_port: int = 0,                 # 监听端口（0 = 让 OS 分配）
        capture_telemetry: bool = False,      # 是否采集遥测数据
        num_threads: int = 0,                 # 后端使用的线程数
        backends: list[str] = ["UCX"],        # 默认初始化的后端列表
    ):
```

**`enable_prog_thread` 的作用：**
- 某些后端（如 UCX）需要定期调用 `progress()` 来推进网络状态
- 如果启用，NIXL 会创建一个后台线程自动调用
- 如果禁用，你需要在应用层定期调用（或依赖异步事件）

**`enable_listen_thread` 的作用：**
- 启用后，Agent 会监听指定端口，接受其他节点的 P2P 元数据请求
- 如果不启用，元数据交换需要通过 ETCD 或应用层 socket 手动处理

### 4.2.2 `nixl_agent` —— 主类

这是你在 Python 中 99% 时间要操作的类。

#### 构造与初始化

```python
class nixl_agent:
    def __init__(
        self,
        agent_name: str,                              # 全局唯一名称
        nixl_conf: Optional[nixl_agent_config] = None, # 配置
        instantiate_all: bool = False,                 # 是否初始化所有可用插件
    ):
```

**构造函数内部做了什么？**

```python
# 1. 创建底层 C++ Agent
self.agent = nixlBind.nixlAgent(agent_name, agent_config)

# 2. 发现所有可用插件
self.plugin_list = self.agent.getAvailPlugins()
# 例: ["UCX", "GDS", "POSIX"]

# 3. 查询每个插件的参数和 supported memory types
for plugin in self.plugin_list:
    (backend_options, mem_types) = self.agent.getPluginParams(plugin)

# 4. 初始化配置中指定的后端
for bknd in nixl_conf.backends:
    self.create_backend(bknd, init_params)

# 5. 建立类型映射字典
self.nixl_mems = {
    "DRAM": nixlBind.DRAM_SEG,
    "VRAM": nixlBind.VRAM_SEG,
    "FILE": nixlBind.FILE_SEG,
    "BLOCK": nixlBind.BLK_SEG,
    "OBJ": nixlBind.OBJ_SEG,
    "cpu": nixlBind.DRAM_SEG,     # 别名
    "cuda": nixlBind.VRAM_SEG,    # 别名
}
self.nixl_ops = {
    "WRITE": nixlBind.NIXL_WRITE,
    "READ": nixlBind.NIXL_READ,
}
```

### 4.2.3 `nixl_xfer_handle` —— 传输请求句柄

```python
class nixl_xfer_handle:
    def __init__(self, agent, value: int):
        self._handle = int(value)    # 底层 C++ 句柄（整数）
        self._agent = agent
        self._released = False

    def release(self):
        if not self._released:
            self._agent.releaseXferReq(self._handle)
            self._released = True

    def __del__(self):
        # 析构时自动释放（最佳努力）
        if not self._released:
            try:
                self._agent.releaseXferReq(self._handle)
            except Exception:
                # 如果释放失败，加入泄漏列表，Agent 销毁时重试
                self._agent._leaked_xfer_handles.append(self._handle)
```

**关键设计**：
- Python 的 GC 不保证立即调用 `__del__`，所以提供了显式的 `release()` 方法
- 如果 `__del__` 中释放失败（例如 Agent 已提前销毁），会把句柄加入 `_leaked_xfer_handles`
- Agent 的 `__del__` 会遍历并尝试释放所有泄漏的句柄

### 4.2.4 `nixl_prepped_dlist_handle` —— 预准备描述符句柄

```python
class nixl_prepped_dlist_handle:
    def __init__(self, agent, value: int):
        self._handle = int(value)
        self._agent = agent
        self._released = False

    def release(self):
        if not self._released:
            self._agent.releasedDlistH(self._handle)
            self._released = True
```

---

## 4.3 方法详解（按使用流程）

### 4.3.1 后端管理

```python
# 查看可用插件
agent.get_plugin_list()              # -> ["UCX", "GDS", "POSIX", ...]

# 查看某插件支持的内存类型
agent.get_plugin_mem_types("UCX")    # -> ["DRAM", "VRAM"]

# 查看某插件的初始化参数
agent.get_plugin_params("UCX")       # -> {"device": "mlx5_0", "num_threads": "0", ...}

# 创建后端实例
agent.create_backend("UCX", {"device": "mlx5_0"})

# 查看已创建后端的参数（创建后可能和插件参数不同）
agent.get_backend_params("UCX")
agent.get_backend_mem_types("UCX")
```

### 4.3.2 内存注册

```python
# 方式 1：注册单个 torch tensor
import torch
tensor = torch.zeros((1024, 1024), dtype=torch.float32)  # CPU tensor
reg_descs = agent.register_memory(tensor)

# 方式 2：注册单个 CUDA tensor
tensor_gpu = torch.zeros((1024, 1024), dtype=torch.float32, device="cuda:0")
reg_descs = agent.register_memory(tensor_gpu)

# 方式 3：注册多个 tensor
tensors = [torch.zeros((100,), device="cuda:0") for _ in range(10)]
reg_descs = agent.register_memory(tensors)

# 方式 4：手动指定地址（低级用法）
import numpy as np
dlist = np.array([[0x7f0000000000, 4096, 0]], dtype=np.uint64)  # addr, len, devId
reg_descs = agent.register_memory(dlist, mem_type="cpu")

# 方式 5：只注册到指定后端
reg_descs = agent.register_memory(tensor, backends=["UCX"])

# 注销
agent.deregister_memory(reg_descs)
```

**`register_memory` 的内部逻辑：**

```python
def register_memory(self, reg_list, mem_type=None, backends=[]):
    # 1. 把各种输入转换为 nixlRegDList
    reg_descs = self.get_reg_descs(reg_list, mem_type)
    
    # 2. 把后端名字转换为底层句柄
    handle_list = [self.backends[b] for b in backends]
    
    # 3. 调用 C++ API
    self.agent.registerMem(reg_descs, handle_list)
    
    return reg_descs   # 返回注册描述符，后续注销需要用到
```

**`get_reg_descs` 的自动类型识别：**

| 输入类型 | 处理方式 |
|----------|----------|
| `nixlRegDList` | 直接透传 |
| `torch.Tensor`（单个） | 提取 `data_ptr()`, `numel()*element_size()`, `device` |
| `List[torch.Tensor]` | 逐个提取，构建 Nx3 numpy 数组 |
| `List[tuple]`（4 元组） | 直接构建 `nixlRegDList` |
| `np.ndarray`（Nx3） | 直接构建 `nixlRegDList`，需指定 `mem_type` |

**重要约束**：tensor 必须是 **contiguous**（内存连续）的！

### 4.3.3 传输描述符构建

```python
# 和 register_memory 类似，但生成的是 xfer_dlist（不含 extra 字段）
xfer_descs = agent.get_xfer_descs(tensor)
xfer_descs = agent.get_xfer_descs(tensors)
xfer_descs = agent.get_xfer_descs([(addr, len, dev_id)], mem_type="cpu")
```

### 4.3.4 元数据交换（P2P 模式）

```python
# === Node A (Target) ===
agent = nixl_agent("target", config)
# ... register memory ...

# 发送本地元数据给 initiator
agent.send_local_metadata(ip_addr="192.168.1.10", port=5555)

# === Node B (Initiator) ===
agent = nixl_agent("initiator", config)
# ... register memory ...

# 发送本地元数据给 target
agent.send_local_metadata(ip_addr="192.168.1.20", port=5555)

# 拉取 target 的元数据
agent.fetch_remote_metadata("target", ip_addr="192.168.1.20", port=5555)

# 检查是否已加载
if agent.check_remote_metadata("target"):
    print("可以开始传输了！")
```

### 4.3.5 元数据交换（Side Channel 模式）

```python
# === Node A ===
md = agent.get_agent_metadata()  # bytes
# 通过 socket / file / 任何方式传给 B

# === Node B ===
# 收到 md 后
agent.add_remote_agent(md)
agent_name = agent.add_remote_agent(md)  # 返回 "node-a"
```

### 4.3.6 传输操作（Combined Flow）

```python
# 1. 获取本地和远程描述符
local_descs = agent.get_xfer_descs(local_tensor)
remote_descs = agent.get_xfer_descs(remote_tensor)

# 2. 创建传输请求
xfer_handle = agent.initialize_xfer(
    "READ",              # 或 "WRITE"
    local_descs,
    remote_descs,
    "target",            # 远程 Agent 名称
    notif_msg=b"Done"    # 可选：传输完成后发送通知
)

# 3. 提交传输
state = agent.transfer(xfer_handle)
# 返回: "DONE"（已完成）, "PROC"（进行中）, "ERR"（错误）

# 4. 轮询状态
while True:
    state = agent.check_xfer_state(xfer_handle)
    if state == "DONE":
        break
    elif state == "ERR":
        raise RuntimeError("Transfer failed")
    # 做其他工作...

# 5. 释放
agent.release_xfer_handle(xfer_handle)
```

### 4.3.7 传输操作（Prepped Flow）

```python
# 1. 预先准备描述符列表（只做一次）
local_prepped = agent.prep_xfer_dlist("NIXL_INIT_AGENT", local_blocks)
remote_prepped = agent.prep_xfer_dlist("target", remote_blocks)

# 2. 运行时选择索引创建传输请求（可反复做）
xfer_handle = agent.make_prepped_xfer(
    "READ",
    local_prepped,   [0, 2, 4],    # 本地第 0, 2, 4 块
    remote_prepped,  [1, 3, 5],    # 远程第 1, 3, 5 块
    notif_msg=b"Done"
)

# 3. 提交和检查（同上）
state = agent.transfer(xfer_handle)
...

# 4. 同一 handle 可以 repost（完成后）
# 或创建新的 handle 换索引组合
xfer_handle2 = agent.make_prepped_xfer(
    "READ",
    local_prepped,   [1, 3],
    remote_prepped,  [0, 2],
)

# 5. 清理
agent.release_xfer_handle(xfer_handle)
agent.release_dlist_handle(local_prepped)
agent.release_dlist_handle(remote_prepped)
```

### 4.3.8 通知机制

```python
# 获取所有新通知
notifs = agent.get_new_notifs()
# 返回: {"remote_agent_name": [b"msg1", b"msg2", ...], ...}

# 累积通知（不丢失之前的）
all_notifs = agent.update_notifs()

# 检查特定通知（自动从累积列表中移除）
found = agent.check_remote_xfer_done(
    "target",
    lookup_tag=b"Done",
    tag_is_prefix=True   # 匹配前缀
)

# 发送独立通知（不绑定传输）
agent.send_notif("target", b"Hello from initiator!")
```

### 4.3.9 遥测

```python
# 获取传输的遥测数据
telem = agent.get_xfer_telemetry(xfer_handle)
# telem 包含:
# - startTime: 开始时间（微秒级时间戳）
# - postDuration: post 操作耗时
# - xferDuration: 实际传输耗时
# - totalBytes: 总字节数
# - descCount: 描述符数量（合并后）

# 预估传输成本
duration_us, err_margin_us, method = agent.estimate_xfer_cost(xfer_handle)
```

### 4.3.10 查询后端

```python
# 查看某个传输请求实际使用了哪个后端
backend_name = agent.query_xfer_backend(xfer_handle)
print(f"使用了后端: {backend_name}")
```

### 4.3.11 内存查询

```python
# 查询某块内存是否已注册，以及注册到了哪些后端
results = agent.query_memory(tensor, backend="UCX")
# 返回列表，每个元素是 dict（参数信息）或 None（未注册）
```

### 4.3.12 序列化描述符

```python
# 描述符可以通过 pickle 序列化后网络传输
#（用于旁路通道交换 buffer 地址）
serialized = agent.get_serialized_descs(xfer_descs)
# 通过网络发给对方...
received_descs = agent.deserialize_descs(serialized)
```

---

## 4.4 Python vs C++ API 对比

| 特性 | C++ API | Python API |
|------|---------|------------|
| 状态码 | `nixl_status_t` 枚举（整数） | `"DONE"`/`"PROC"`/`"ERR"` 字符串 |
| 描述符创建 | 手动构造 `nixl_xfer_dlist_t` | 自动从 `torch.Tensor`/`numpy` 转换 |
| 句柄管理 | 裸指针，手动 `releaseXferReq` | RAII 包装器，`release()` + `__del__` |
| 元数据交换 | 裸 `nixl_blob_t`（string） | 直接返回 `bytes` |
| 通知 | 手动解析 `nixl_notifs_t` | `dict[str, list[bytes]]` |
| 后端参数 | `unordered_map<string, string>` | `dict[str, str]` |
| 适用场景 | 生产环境、极致性能 | 快速原型、算法验证、框架集成 |

---

## 4.5 常见错误与调试

### 错误 1：`RuntimeError: No plugins available for NIXL`

**原因**：NIXL 的插件（`.so` 文件）没有找到。

**解决**：
```bash
# 检查插件路径
export NIXL_PLUGIN_DIR=/path/to/nixl/plugins

# 或确保 pip 安装的 nixl 包完整
pip install nixl[cu12] --force-reinstall
```

### 错误 2：`Memory registration failed`

**原因**：
- tensor 不是 contiguous：`tensor = tensor.contiguous()`
- 内存类型不支持：检查 `get_plugin_mem_types`
- 后端未初始化：确认 `create_backend` 成功

### 错误 3：`ERR` on transfer

**原因**：
- 远程 metadata 未加载：先 `fetch_remote_metadata` / `add_remote_agent`
- 描述符未注册：先 `register_memory`
- 后端不匹配：两端没有共同支持的后端

### 错误 4：通知收不到

**原因**：
- 没有定期调用 `get_new_notifs()` 或 `update_notifs()`
- 后端不支持通知：检查 `get_plugin_mem_types`

---

## 4.6 课后练习

1. **代码题**：用 Python API 写一段代码，创建一个 Agent，发现所有可用插件，打印每个插件的名称、支持的内存类型和初始化参数。
2. **思考题**：Python API 的 `transfer()` 返回 `"PROC"` 后，如果在 `check_xfer_state()` 返回 `"DONE"` 之前，程序抛异常退出了，`nixl_xfer_handle` 的 `__del__` 会如何处理？有什么潜在问题？
3. **代码题**：`get_xfer_descs` 支持 `torch.Tensor` 自动转换。查看源码，写出它是如何根据 `tensor.device` 判断内存类型（`DRAM` vs `VRAM`）的。
4. **思考题**：为什么 `register_memory` 返回 `nixlRegDList`，而 `get_xfer_descs` 返回 `nixlXferDList`？为什么不能把注册描述符直接用于传输？
5. **实践题**：阅读 `examples/python/basic_two_peers.py`，尝试理解每个 API 调用对应本章的哪个方法。

---

## 4.7 下节预告

下一章 **[05-简单示例逐行解析](05-简单示例逐行解析/)**，我们将逐行精读 `basic_two_peers.py`，把本章学到的 API 放到实际场景中理解。
