# NIXL 深度学习教程

> **NVIDIA Inference Xfer Library (NIXL)** —— 专为 AI 推理框架设计的点对点通信加速库。

---

## 📚 课程目录

| 章节 | 内容 | 目标 |
|------|------|------|
| [01-项目概览与架构](01-项目概览与架构/) | NIXL 是什么、解决什么问题、整体架构图 | 建立宏观认知 |
| [02-核心概念详解](02-核心概念详解/) | Agent、Memory Section、Backend、Metadata、Descriptor | 掌握核心抽象 |
| [03-C++ API 详解](03-C++-API详解/) | `nixl.h`、`nixl_types.h`、`nixl_descriptors.h` | 理解 C++ 接口设计 |
| [04-Python API 详解](04-Python-API详解/) | Python 绑定、`nixl_agent`、配置参数 | 掌握 Python 用法 |
| [05-简单示例逐行解析](05-简单示例逐行解析/) | `basic_two_peers.py` 完整走读 | 看懂第一个可运行示例 |
| [06-后端插件体系](06-后端插件体系/) | Plugin Manager、SB API、Backend Engine | 理解插件化架构 |
| [07-UCX 后端深入](07-UCX-后端深入/) | UCX backend 实现、内存注册、传输流程 | 深入最核心网络后端 |
| [08-高级示例与实战](08-高级示例与实战/) | GDS、Etcd、Expanded Two Peers、Remote Storage | 学习高级用法 |
| [09-核心源码走读](09-核心源码走读/) | `nixl_agent.cpp`、`plugin_manager`、传输状态机 | 打通源码到接口的映射 |

---

## 🎯 学习建议

1. **循序渐进**：每章都有依赖关系，建议按顺序学习。
2. **对照源码**：所有内容都基于 `/Users/panbin/Documents/Project/github/nixl/nixl-fork/nixl` 中的真实源码。
3. **动手实践**：每章末尾都有「课后练习」，务必完成。
4. **多问自己**：这个设计解决了什么问题？如果不这样做会怎样？

---

## 🔗 关键源码路径速查

```
nixl/
├── src/api/cpp/           # C++ 核心 API 头文件
│   ├── nixl.h             # 主 API（Agent 类）
│   ├── nixl_types.h       # 类型定义、枚举、常量
│   ├── nixl_descriptors.h # Descriptor 列表抽象
│   └── backend/           # Backend 插件接口（SB API）
├── src/core/              # 核心实现
│   ├── nixl_agent.cpp     # Agent 实现
│   └── nixl_plugin_manager.cpp  # 插件管理器
├── src/plugins/           # 各后端插件实现
│   ├── ucx/               # UCX 网络后端（最核心）
│   ├── cuda_gds/          # GPUDirect Storage
│   └── posix/             # POSIX 文件后端
├── examples/python/       # Python 示例
│   ├── basic_two_peers.py
│   └── expanded_two_peers.py
└── docs/
    ├── nixl.md            # 官方架构文档
    ├── python_api.md      # Python API 文档
    └── BackendGuide.md    # 后端开发指南
```

---

## 📝 术语表

| 术语 | 英文全称 | 含义 |
|------|----------|------|
| Agent | Transfer Agent | 传输代理，每个节点一个，管理所有传输 |
| Backend | Transfer Backend | 传输后端，如 UCX、GDS |
| SB API | South Bound API | 南向接口，Agent 与 Backend 之间的标准接口 |
| NB API | North Bound API | 北向接口，用户面向 Agent 的接口 |
| Descriptor | Memory Descriptor | 内存描述符，标识一段内存/存储区域 |
| Metadata | Agent Metadata | 代理元数据，包含连接信息和内存注册信息 |
| DRAM/VRAM/BLK/FILE/OBJ | 内存类型 | CPU 内存/GPU 内存/块存储/文件/对象存储 |

---

准备好了吗？我们从 **[01-项目概览与架构](01-项目概览与架构/)** 开始！
