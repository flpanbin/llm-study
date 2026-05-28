"""
第01课：可视化注意力权重

生成一个热力图，直观展示序列中每个词对其他词的关注程度。
"""

import numpy as np
import matplotlib.pyplot as plt
from self_attention import SelfAttention, softmax

# 设置中文字体（如果系统没有 SimHei，可以换成其他中文字体）
plt.rcParams['font.sans-serif'] = ['SimHei', 'Arial Unicode MS', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False

np.random.seed(42)

# =============================================================================
# 构造一个有意义的例子
# =============================================================================
# 我们用简单的语义模拟：
# 假设有4个词，我们希望模型学到特定的注意力模式。
# 为了让可视化更直观，我们手动构造输入，使得某些词的相似度更高。

words = ['猫', '喜欢', '鱼', '它']
seq_len = len(words)
d_model = 8

# 手动构造词向量，让语义相关的词向量更相似
# 例如：'猫'和'它'的向量应该比较接近（代词关系）
#       '猫'和'鱼'的向量也应该有一定关联（猫吃鱼）

X = np.zeros((seq_len, d_model))

# "猫" — 动物语义
X[0] = [1.0, 0.8, 0.1, 0.1, 0.0, 0.0, 0.2, 0.0]
# "喜欢" — 动作语义
X[1] = [0.0, 0.1, 1.0, 0.9, 0.0, 0.0, 0.0, 0.0]
# "鱼" — 动物/食物语义，和"猫"有部分重叠
X[2] = [0.8, 0.7, 0.0, 0.1, 0.3, 0.0, 0.1, 0.0]
# "它" — 代词，应该和"猫"高度相关
X[3] = [0.9, 0.7, 0.0, 0.0, 0.0, 0.0, 0.1, 0.0]

print("输入词语:", words)
print("输入矩阵 X:")
print(np.round(X, 2))
print()

# =============================================================================
# 计算自注意力
# =============================================================================
# 为了演示"学习到的"注意力模式，我们手动设置一组有意义的权重矩阵
# 使得 "它" 更关注 "猫"，"猫" 更关注 "鱼"

attn = SelfAttention(d_model=d_model)

# 手动调整权重，制造一些有趣的注意力模式
# 注意：实际训练中这些权重是自动学习的
attn.W_Q = np.eye(d_model) * 0.5 + np.random.randn(d_model, d_model) * 0.1
attn.W_K = np.eye(d_model) * 0.5 + np.random.randn(d_model, d_model) * 0.1
attn.W_V = np.eye(d_model)

output, attention_weights = attn.forward(X)

print("注意力权重矩阵:")
print(np.round(attention_weights, 3))
print()

# =============================================================================
# 绘制热力图
# =============================================================================
fig, ax = plt.subplots(figsize=(8, 6))

# 绘制热力图
im = ax.imshow(attention_weights, cmap='YlOrRd', aspect='auto', vmin=0, vmax=1)

# 设置坐标轴
ax.set_xticks(np.arange(seq_len))
ax.set_yticks(np.arange(seq_len))
ax.set_xticklabels(words, fontsize=12)
ax.set_yticklabels(words, fontsize=12)

# 在每个格子里显示数值
for i in range(seq_len):
    for j in range(seq_len):
        text = ax.text(j, i, f'{attention_weights[i, j]:.2f}',
                       ha="center", va="center", color="black", fontsize=11,
                       fontweight='bold' if attention_weights[i, j] > 0.3 else 'normal')

ax.set_xlabel('被关注的词 (Key)', fontsize=12)
ax.set_ylabel('当前词 (Query)', fontsize=12)
ax.set_title('自注意力权重热力图\n(每行表示一个 Query 对所有 Key 的关注程度)', fontsize=14)

# 添加颜色条
cbar = plt.colorbar(im, ax=ax)
cbar.set_label('注意力权重', fontsize=11)

plt.tight_layout()
plt.savefig('attention_heatmap.png', dpi=150, bbox_inches='tight')
print("✅ 热力图已保存为 attention_heatmap.png")
plt.show()

# =============================================================================
# 额外：展示一个"理想"的注意力模式
# =============================================================================
# 假设我们已经训练好了模型，现在看看如果句子是：
# "它喜欢猫" — "它" 应该主要关注 "猫"

print("\n" + "=" * 70)
print("思考题：理想情况下的注意力模式")
print("=" * 70)
print("""
如果模型已经训练好，对于句子 ['它', '喜欢', '猫']：

              被关注的词
              它    喜欢   猫
当前词    它  [0.1,  0.1,  0.8]   ← "它" 主要关注"猫"
          喜欢 [0.2,  0.5,  0.3]   ← "喜欢" 比较均匀（动词通常关注宾语）
          猫  [0.3,  0.2,  0.5]   ← "猫" 可能关注"它"或自己

这说明：自注意力让代词能"找到"它指代的名词！
这正是 Transformer 的强大之处。
""")
