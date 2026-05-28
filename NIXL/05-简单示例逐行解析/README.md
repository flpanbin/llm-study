# 05 - 简单示例逐行解析

> 本章目标：逐行精读 `examples/python/basic_two_peers.py`，把前面学到的概念落地到实际代码中。

---

## 5.1 示例概述

`basic_two_peers.py` 是 NIXL 官方推荐的最简入门示例。它演示了：

- 两个节点（Initiator 和 Target）之间的点对点数据传输
- 使用 P2P socket 进行元数据交换
- 使用通知机制协调传输完成
- 使用 torch tensor 作为传输载体

**运行方式（需要两台机器或两个终端）：**

```bash
# Terminal 1 (Target)
python basic_two_peers.py --ip <initiator_ip> --mode target

# Terminal 2 (Initiator)
python basic_two_peers.py --ip <target_ip> --mode initiator
```

---

## 5.2 完整代码 + 逐行注释

```python
#!/usr/bin/env python3

# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0

import argparse
import torch
from nixl import nixl_agent, nixl_agent_config
from nixl.logging import get_logger

logger = get_logger(__name__)


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ip", type=str, required=True)
    parser.add_argument("--port", type=int, default=5555)
    parser.add_argument("--use_cuda", type=bool, default=False)
    parser.add_argument(
        "--mode",
        type=str,
        default="initiator",
        help="Local IP in target, peer IP (target's) in initiator",
    )
    return parser.parse_args()
```

**解析：**
- `--ip`：对方的 IP 地址（initiator 填 target 的 IP，target 填 initiator 的 IP）
- `--port`：监听端口，target 在此端口监听，initiator 连接此端口
- `--mode`：`target` 被动等待，`initiator` 主动发起

---

### 5.2.1 初始化 Agent

```python
if __name__ == "__main__":
    args = parse_args()

    # initiator use default port
    listen_port = args.port
    if args.mode != "target":
        listen_port = 0    # ← initiator 不需要监听

    if args.use_cuda:
        torch.set_default_device("cuda:0")
    else:
        torch.set_default_device("cpu")

    config = nixl_agent_config(True, True, listen_port)
    #           ↑prog_thread  ↑listen_thread  ↑port
    # 两个 True：启用 progress thread + 启用监听线程
```

**关键点：**
- **Target** 需要监听端口（`listen_port = 5555`），因为 initiator 会主动连接它来交换元数据
- **Initiator** 不需要监听（`listen_port = 0`），因为它只主动发元数据、拉取元数据
- `enable_listen_thread = True` 开启了 NIXL 内置的 P2P 元数据交换服务

---

### 5.2.2 创建 Agent 和内存

```python
    # Allocate memory and register with NIXL
    agent = nixl_agent(args.mode, config)
    #     ↑ agent_name 就是 "target" 或 "initiator"
```

这里 `agent_name` 用 `args.mode` 直接作为名称。在实际生产中，应该用全局唯一的节点 ID（如 `"node-0"`、`"node-1"`）。

```python
    # Use a single 2D tensor with 10 tensors of size 16
    if args.mode == "target":
        tensor = torch.ones((10, 16), dtype=torch.float32)
        # target 初始化数据为 1.0
    else:
        tensor = torch.zeros((10, 16), dtype=torch.float32)
        # initiator 初始化为 0.0，后续会读到 target 的 1.0

    logger.info(
        "Running test with tensor shape %s in mode %s", tuple(tensor.shape), args.mode
    )
```

---

### 5.2.3 注册内存

```python
    # Register the single 2D tensor
    reg_descs = agent.register_memory(tensor)
    if not reg_descs:
        logger.error("Memory registration failed.")
        exit(1)
```

**内部发生了什么？**
1. `get_reg_descs(tensor)` 自动识别：
   - `tensor.device` → CPU 或 CUDA
   - `data_ptr()` → 起始地址
   - `numel() * element_size()` → 总字节数 = 10 * 16 * 4 = 640 字节
   - `get_device()` → GPU ID（CPU 为 -1，转 0）
2. 生成 `nixlRegDList(DRAM_SEG, [(addr, 640, 0)])`
3. 调用 `agent.registerMem()` → 向所有支持 DRAM 的后端（默认 UCX）注册
4. UCX 后端调用 `ucp_mem_map()` 固定内存页，生成本地 metadata

---

### 5.2.4 Target 侧代码

```python
    # Target code
    if args.mode == "target":
        ready = False

        # Build transfer descriptors by unraveling first dim into list of row tensors
        target_rows = [tensor[i, :] for i in range(tensor.shape[0])]
        target_descs = agent.get_xfer_descs(target_rows)
        if not target_descs:
            logger.error("Failed to build target transfer descriptors.")
            exit(1)
        target_desc_str = agent.get_serialized_descs(target_descs)
```

**拆解：**
1. `tensor[i, :]` 提取每一行，得到 10 个长度为 16 的 1D tensor
2. `get_xfer_descs(target_rows)`：
   - 检查所有 tensor 是否同设备类型（都是 CPU 或都是 CUDA）
   - 检查是否 contiguous
   - 生成 `nixlXferDList`，包含 10 个描述符
3. `get_serialized_descs()`：用 pickle 把描述符序列化为 `bytes`
   - 注意：这里序列化的是**描述符**（地址、长度、设备ID），不是 tensor 数据本身！
   - 数据是通过 NIXL 的 RDMA 直接传输的，不走 Python 序列化

```python
        # Send desc list to initiator when metadata is ready
        while not ready:
            ready = agent.check_remote_metadata("initiator")
        agent.send_notif("initiator", target_desc_str)
```

**流程：**
1. `check_remote_metadata("initiator")`：检查 initiator 的元数据是否已加载
   - Target 通过 `fetch_remote_metadata` 或直接等 initiator 发过来
   - 但注意这个示例中 target 并没有显式调用 `fetch_remote_metadata`！
   - 这是因为 `enable_listen_thread=True` 时，NIXL 的监听线程会自动接收对方发来的元数据
2. 一旦 initiator 的元数据就绪，target 通过 `send_notif` 把自己的**传输描述符**发给 initiator
   - 这里用通知通道传描述符，是一种轻量级的 side channel

```python
        logger.info("Waiting for transfer")

        # Waiting for transfer
        while True:
            notifs = agent.get_new_notifs()
            if "initiator" in notifs and b"Done_reading" in notifs["initiator"]:
                break
```

Target 进入等待循环，直到收到 initiator 发来的 `"Done_reading"` 通知。

---

### 5.2.5 Initiator 侧代码

```python
    # Initiator code
    else:
        logger.info("Initiator sending to %s", args.ip)
        agent.fetch_remote_metadata("target", args.ip, args.port)
        agent.send_local_metadata(args.ip, args.port)
```

**拆解：**
1. `fetch_remote_metadata("target", args.ip, args.port)`：
   - 向 target 的 IP:port 发起请求，拉取 target 的 Agent 元数据
   - 元数据包含 target 的 UCX 连接信息 + 已注册内存的 remote identifier
2. `send_local_metadata(args.ip, args.port)`：
   - 把自己的元数据发给 target
   - 这样 target 才能知道 initiator 的存在，也才能发通知给 initiator

```python
        notifs = agent.get_new_notifs()
        while len(notifs) == 0:
            notifs = agent.get_new_notifs()
        target_descs = agent.deserialize_descs(notifs["target"][0])
```

**流程：**
1. 轮询通知，等待 target 发来描述符
2. 收到后 `deserialize_descs()` 反序列化，得到 `nixlXferDList`
   - 这些描述符包含 target  tensor 各行的地址信息

```python
        # Build local transfer descriptors by unraveling first dim into list of row tensors
        initiator_rows = [tensor[i, :] for i in range(tensor.shape[0])]
        initiator_descs = agent.get_xfer_descs(initiator_rows)
        if not initiator_descs:
            logger.error("Initiator's local descriptors creation failed.")
            exit(1)
```

Initiator 也把自己的 tensor 拆成 10 行，生成本地传输描述符。

```python
        # Ensure remote metadata has arrived from fetch
        ready = False
        while not ready:
            ready = agent.check_remote_metadata("target")

        logger.info("Ready for transfer")
```

双重确认：虽然 `fetch_remote_metadata` 是同步返回的，但实际元数据解析可能有延迟，所以用 `check_remote_metadata` 循环确认。

```python
        xfer_handle = agent.initialize_xfer(
            "READ", initiator_descs, target_descs, "target", "Done_reading"
        )
```

**关键调用！** 创建传输请求：
- 操作：`READ` → 从 target 读到 initiator
- 本地描述符：`initiator_rows`（10 行，当前全 0）
- 远程描述符：`target_descs`（10 行，当前全 1）
- 目标 Agent：`"target"`
- 通知：传输完成后给 target 发 `"Done_reading"`

```python
        state = agent.transfer(xfer_handle)
        if state == "ERR":
            logger.error("Posting transfer failed.")
            exit(1)
```

提交传输。如果是小数据可能直接返回 `"DONE"`，但这里大概率返回 `"PROC"`。

```python
        while True:
            state = agent.check_xfer_state(xfer_handle)
            if state == "ERR":
                logger.error("Transfer got to Error state.")
                exit(1)
            elif state == "DONE":
                break
```

轮询等待传输完成。此时 initiator 的 tensor 已经从全 0 变成了全 1（从 target 读取的数据）。

```python
        # Verify data after read
        if not torch.allclose(tensor, torch.ones((10, 16))):
            logger.error("Data verification failed.")
            exit()
        logger.info("%s Data verification passed", args.mode)
```

验证数据正确性。这是端到端测试的关键一步！

---

### 5.2.6 清理

```python
    # Tear down
    if args.mode != "target":
        agent.remove_remote_agent("target")
        agent.release_xfer_handle(xfer_handle)
        agent.invalidate_local_metadata(args.ip, args.port)

    agent.deregister_memory(reg_descs)

    logger.info("Test Complete.")
```

**清理顺序：**
1. `remove_remote_agent("target")`：断开与 target 的连接，清理缓存的元数据
2. `release_xfer_handle(xfer_handle)`：释放传输请求句柄
3. `invalidate_local_metadata()`：让 target 失效本地的元数据（双向清理）
4. `deregister_memory(reg_descs)`：注销内存，释放 UCX 的内存注册资源

**注意**：target 侧没有这些清理操作，是因为 target 只是被动等待，没有创建 `xfer_handle`。

---

## 5.3 完整时序图

```
Time ──────────────────────────────────────────────────────────────▶

Target ("target")                          Initiator ("initiator")
    │                                            │
    │  1. create_agent("target", config)         │
    │  2. register_memory(tensor_ones)           │  1. create_agent("initiator", config)
    │  3. listen on port 5555                    │  2. register_memory(tensor_zeros)
    │                                            │  3. fetch_remote_metadata("target")
    │ ◀───────────── 4. send_local_metadata() ───│
    │  5. auto-receive metadata                  │
    │                                            │
    │  6. check_remote_metadata("initiator") ───▶│  (returns True)
    │                                            │
    │  7. get_xfer_descs(rows)                   │  8. get_xfer_descs(rows)
    │  8. serialize_descs                        │
    │                                            │  9. wait for notif...
    │  9. send_notif("initiator", descs) ───────▶│  10. receive notif
    │                                            │  11. deserialize_descs
    │                                            │
    │  10. wait for notif...                     │  12. initialize_xfer("READ", ...)
    │                                            │  13. transfer(xfer_handle)
    │                                            │  14. while check_xfer_state != DONE:
    │                                            │        poll...
    │                                            │  15. DONE! tensor now all ones
    │                                            │
    │ ◀─────────── 16. "Done_reading" notif ─────│  (attached to xfer)
    │  17. break loop                            │
    │                                            │  18. verify data
    │                                            │  19. cleanup
    │  20. exit                                  │  20. exit
```

---

## 5.4 设计亮点分析

### 亮点 1：元数据与数据分离

示例中通过 `send_notif` 传输的是**描述符**（地址、长度），而实际 tensor 数据是通过 UCX RDMA 直接传输的。

- 描述符很小（几十字节），走通知通道没问题
- 数据很大（640 字节 ~ 几 GB），走 RDMA 零拷贝

### 亮点 2：通知的多用途

通知在示例中扮演了两种角色：
1. **控制信号**：target 告诉 initiator "我的描述符准备好了"
2. **完成确认**：initiator 告诉 target "我读完了"

这展示了 NIXL 通知机制的灵活性。

### 亮点 3：简单的轮询模型

示例用了最简单的 `while` 轮询：
```python
while state != "DONE":
    state = agent.check_xfer_state(xfer_handle)
```

在生产环境中，可以改为：
- 使用 `asyncio` + `await`
- 使用条件变量 + progress thread 回调
- 使用 CUDA event 同步（GPU 传输场景）

---

## 5.5 可以改进的地方

1. **Agent 名称**：用 `"target"`/`"initiator"` 作名称太简单，实际应该用 UUID 或节点 ID
2. **错误处理**：很多 `exit(1)` 可以改成抛异常
3. **轮询效率**：可以加 `time.sleep(0.001)` 避免 CPU 空转
4. **双向传输**：示例只有 initiator→target 的 READ，可以扩展为双向

---

## 5.6 课后练习

1. **画图题**：画出本示例中 initiator 侧 `tensor` 的内存布局，标注出 `initiator_rows[0]` 到 `initiator_rows[9]` 各自的 `data_ptr` 和长度。
2. **思考题**：为什么 target 不需要调用 `fetch_remote_metadata`？NIXL 的监听线程是如何让 target 自动收到 initiator 的元数据的？
3. **代码题**：在 initiator 的 `while True` 轮询循环中加入 `time.sleep(0.001)`，并解释如果不加会有什么后果。
4. **思考题**：target 在收到 `"Done_reading"` 通知后就直接退出了，没有做显式清理。这会有资源泄漏吗？为什么？
5. **改造题**：把示例改成 initiator 做 `WRITE` 操作（把 initiator 的数据写到 target），target 侧做数据验证。

---

## 5.7 下节预告

下一章 **[06-后端插件体系](06-后端插件体系/)**，我们将深入 NIXL 的插件化架构，理解 Plugin Manager 如何发现、加载、管理后端，以及后端需要实现哪些接口才能成为 NIXL 的插件。
