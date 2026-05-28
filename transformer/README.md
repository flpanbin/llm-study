# 🧠 从零实现迷你 Transformer

> 本项目面向初学者，通过**逐层拆解 + 纯 Python/NumPy 实现 + 可视化**，手把手带你理解 Transformer 的每个组件。

## 📚 学习路线

| 课程 | 目录 | 核心内容 |
|------|------|----------|
| 01 | [`01-self-attention`](01-self-attention/) ✅ | 自注意力机制：Query/Key/Value 的本质 |
| 02 | [`02-multi-head-attention`](02-multi-head-attention/) 🚧 | 多头注意力：并行多视角 |
| 03 | `03-positional-encoding` (待更新) | 位置编码：给序列注入顺序信息 |
| 04 | `04-feed-forward` (待更新) | 前馈网络 & 归一化 |
| 05 | `05-encoder` (待更新) | 组装完整的 Encoder 层 |
| 06 | `06-decoder` (待更新) | 掩码注意力 & Decoder 层 |
| 07 | `07-mini-transformer` (待更新) | 完整迷你 Transformer |
| 08 | `08-training` (待更新) | 实战训练：中英翻译 |

## 🎯 学习建议

1. **每课都先读 README**，理解直觉层面的"为什么"
2. **再运行代码**，观察每一步的矩阵变化
3. **修改参数**（如维度、序列长度），看看结果如何变化
4. **完成课后练习**，巩固理解

## 🛠️ 环境要求

```bash
pip install numpy matplotlib
```

> 所有代码仅依赖 NumPy 和 Matplotlib，不依赖 PyTorch/TensorFlow，目的是让你看到最底层的计算过程。
