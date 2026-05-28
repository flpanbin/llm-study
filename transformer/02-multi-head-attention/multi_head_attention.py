"""
第02课：多头注意力 (Multi-Head Attention) — 纯 NumPy 实现

目标：在单头自注意力的基础上，实现多组并行的注意力头。
"""

import numpy as np
import sys
sys.path.append('../01-self-attention')
from self_attention import SelfAttention, softmax

np.random.seed(42)

# =============================================================================
# 第0步：准备输入
# =============================================================================
seq_len = 4       # 序列长度
d_model = 8       # 模型维度（必须能被 num_heads 整除）
num_heads = 4     # 注意力头的数量
d_k = d_model // num_heads   # 每个头的维度

words = ['猫', '喜欢', '鱼', '它']

print("=" * 70)
print("第0步：准备参数")
print("=" * 70)
print(f"句子: {words}")
print(f"序列长度 seq_len   = {seq_len}")
print(f"模型维度 d_model    = {d_model}")
print(f"注意力头数 num_heads = {num_heads}")
print(f"每个头的维度 d_k     = d_model / num_heads = {d_k}")
print()

# 输入矩阵
X = np.random.randn(seq_len, d_model)
print(f"输入 X 的形状: {X.shape}")
print()

# =============================================================================
# 第1步：生成总体的 Q / K / V
# =============================================================================
# 注意：多头的 Q/K/V 先生成总体的，然后再切分

print("=" * 70)
print("第1步：生成总体的 Q / K / V")
print("=" * 70)
print("先像单头一样生成总体的 Q/K/V，然后再切分成多份")
print()

W_Q = np.random.randn(d_model, d_model)
W_K = np.random.randn(d_model, d_model)
W_V = np.random.randn(d_model, d_model)

Q = X @ W_Q   # (seq_len, d_model)
K = X @ W_K   # (seq_len, d_model)
V = X @ W_V   # (seq_len, d_model)

print(f"Q 的形状: {Q.shape}")
print(f"K 的形状: {K.shape}")
print(f"V 的形状: {V.shape}")
print()

# =============================================================================
# 第2步：切分成多头 (Reshape)
# =============================================================================
# 这是多头注意力的核心操作：
# 把 (seq_len, d_model) 变成 (num_heads, seq_len, d_k)
#
# 直观理解：把每个词的向量切成 num_heads 段，
#          每段包含 d_k 个维度，代表一个"子空间"

print("=" * 70)
print("第2步：切分成多头")
print("=" * 70)
print(f"把 Q/K/V 从 (seq_len={seq_len}, d_model={d_model})")
print(f"     变成 (num_heads={num_heads}, seq_len={seq_len}, d_k={d_k})")
print()

# reshape: (seq_len, d_model) -> (seq_len, num_heads, d_k) -> (num_heads, seq_len, d_k)
Q_heads = Q.reshape(seq_len, num_heads, d_k).transpose(1, 0, 2)   # (h, seq, d_k)
K_heads = K.reshape(seq_len, num_heads, d_k).transpose(1, 0, 2)
V_heads = V.reshape(seq_len, num_heads, d_k).transpose(1, 0, 2)

print(f"Q_heads 的形状: {Q_heads.shape}")
print(f"K_heads 的形状: {K_heads.shape}")
print(f"V_heads 的形状: {V_heads.shape}")
print()

# 验证一下切分的结果
print("验证：Q 的第一个头的前3个值")
print(f"  原始 Q[0] 前6个值:     {np.round(Q[0, :6], 3)}")
print(f"  切分后 Q_heads[0,0]  : {np.round(Q_heads[0, 0], 3)}")
print(f"  → 可以看到原始向量的前2维变成了头0，接下来2维变成了头1...")
print()

# =============================================================================
# 第3步：每个头独立计算自注意力
# =============================================================================

print("=" * 70)
print("第3步：每个头独立计算自注意力")
print("=" * 70)
print("现在我们有 num_heads 个独立的自注意力在并行计算！")
print()

# 存储每个头的输出
head_outputs = []

for h in range(num_heads):
    Q_h = Q_heads[h]   # (seq_len, d_k)
    K_h = K_heads[h]   # (seq_len, d_k)
    V_h = V_heads[h]   # (seq_len, d_k)
    
    # 计算注意力
    scores = Q_h @ K_h.T / np.sqrt(d_k)
    weights = softmax(scores)
    output_h = weights @ V_h   # (seq_len, d_k)
    
    head_outputs.append(output_h)
    
    print(f"头 {h}: output 形状 = {output_h.shape}")
    print(f"  注意力权重矩阵:")
    print(np.round(weights, 3))
    print()

# =============================================================================
# 第4步：拼接所有头的输出 (Concat)
# =============================================================================

print("=" * 70)
print("第4步：拼接所有头的输出")
print("=" * 70)
print("把 num_heads 个 (seq_len, d_k) 的矩阵拼接成 (seq_len, d_model)")
print()

# 先把所有头的输出堆叠起来，再调整维度
# head_outputs 是列表，每个元素是 (seq_len, d_k)
# 堆叠后: (num_heads, seq_len, d_k)
# 转置后: (seq_len, num_heads, d_k)
# reshape: (seq_len, d_model)

concat = np.stack(head_outputs, axis=0).transpose(1, 0, 2).reshape(seq_len, d_model)

print(f"拼接后的形状: {concat.shape}")
print(f"  = {seq_len} × ({num_heads}个头 × 每个头{d_k}维) = {seq_len} × {d_model}")
print()

# =============================================================================
# 第5步：线性投影 (W_O)
# =============================================================================
# 为什么需要 W_O？
# 拼接后的向量只是简单地把不同头的信息拼在一起，
# W_O 的作用是让模型学习如何"融合"这些信息，形成最终的统一表示。

print("=" * 70)
print("第5步：线性投影 W_O")
print("=" * 70)
print("用一个 d_model × d_model 的矩阵把拼接后的向量投影回统一空间")
print("作用：让模型学习如何融合不同头的信息")
print()

W_O = np.random.randn(d_model, d_model)
final_output = concat @ W_O

print(f"W_O 的形状: {W_O.shape}")
print(f"最终输出形状: {final_output.shape}")
print("final_output =")
print(np.round(final_output, 3))
print()

# =============================================================================
# 第6步：与单头注意力对比
# =============================================================================

print("=" * 70)
print("第6步：与单头注意力对比")
print("=" * 70)

single_attn = SelfAttention(d_model=d_model)
single_output, single_weights = single_attn.forward(X)

print("单头注意力:")
print(f"  输出形状: {single_output.shape}")
print(f"  权重形状: {single_weights.shape}")
print()
print("多头注意力:")
print(f"  输出形状: {final_output.shape}")
print(f"  权重数量: {num_heads} 个 {single_weights.shape} 的矩阵")
print()
print("关键区别:")
print("  • 单头：只有一个 (seq_len, seq_len) 的注意力矩阵")
print("  • 多头：有 num_heads 个独立的注意力矩阵，捕捉不同模式")
print()

# =============================================================================
# 封装成一个类
# =============================================================================
class MultiHeadAttention:
    """
    多头注意力层。
    
    参数:
        d_model: 模型维度
        num_heads: 注意力头的数量（必须能整除 d_model）
    """
    def __init__(self, d_model, num_heads):
        assert d_model % num_heads == 0, "d_model 必须能被 num_heads 整除"
        
        self.d_model = d_model
        self.num_heads = num_heads
        self.d_k = d_model // num_heads
        
        # 总体投影矩阵
        self.W_Q = np.random.randn(d_model, d_model)
        self.W_K = np.random.randn(d_model, d_model)
        self.W_V = np.random.randn(d_model, d_model)
        self.W_O = np.random.randn(d_model, d_model)
    
    def forward(self, X):
        """
        前向传播。
        
        参数:
            X: 输入矩阵，形状 (seq_len, d_model)
        
        返回:
            output: 输出矩阵，形状 (seq_len, d_model)
            all_weights: 所有头的注意力权重，形状 (num_heads, seq_len, seq_len)
        """
        seq_len = X.shape[0]
        
        # 1. 生成总体 Q/K/V
        Q = X @ self.W_Q
        K = X @ self.W_K
        V = X @ self.W_V
        
        # 2. 切分成多头
        Q_heads = Q.reshape(seq_len, self.num_heads, self.d_k).transpose(1, 0, 2)
        K_heads = K.reshape(seq_len, self.num_heads, self.d_k).transpose(1, 0, 2)
        V_heads = V.reshape(seq_len, self.num_heads, self.d_k).transpose(1, 0, 2)
        
        # 3. 每个头独立计算
        head_outputs = []
        all_weights = []
        
        for h in range(self.num_heads):
            scores = Q_heads[h] @ K_heads[h].T / np.sqrt(self.d_k)
            weights = softmax(scores)
            output_h = weights @ V_heads[h]
            
            head_outputs.append(output_h)
            all_weights.append(weights)
        
        # 4. 拼接
        concat = np.stack(head_outputs, axis=0).transpose(1, 0, 2).reshape(seq_len, self.d_model)
        
        # 5. 投影
        output = concat @ self.W_O
        
        return output, np.array(all_weights)


if __name__ == "__main__":
    print("=" * 70)
    print("验证封装好的 MultiHeadAttention 类")
    print("=" * 70)
    
    mha = MultiHeadAttention(d_model=8, num_heads=4)
    X_test = np.random.randn(4, 8)
    out, weights = mha.forward(X_test)
    
    print(f"输入形状:  {X_test.shape}")
    print(f"输出形状:  {out.shape}")
    print(f"权重形状:  {weights.shape}  (num_heads, seq_len, seq_len)")
    print()
    print("✅ 多头注意力实现完成！")
    print()
    print("对比总结:")
    print("  单头注意力: 1 个视角，1 个权重矩阵")
    print("  多头注意力: num_heads 个视角，num_heads 个权重矩阵，最后拼接+投影")
