"""
第01课：自注意力机制 (Self-Attention) — 纯 NumPy 实现

目标：从零手写自注意力，观察每一步的计算过程。
"""

import numpy as np


def softmax(x):
    """对每一行分别做 softmax"""
    # 减去最大值是为了数值稳定性，防止指数爆炸
    exp_x = np.exp(x - np.max(x, axis=-1, keepdims=True))
    return exp_x / np.sum(exp_x, axis=-1, keepdims=True)


# =============================================================================
# 封装成一个类（为后续课程做准备）
# =============================================================================
class SelfAttention:
    """
    自注意力层。
    
    参数:
        d_model: 模型维度（输入和输出的向量维度）
    """
    def __init__(self, d_model):
        self.d_model = d_model
        self.W_Q = np.random.randn(d_model, d_model)
        self.W_K = np.random.randn(d_model, d_model)
        self.W_V = np.random.randn(d_model, d_model)
    
    def forward(self, X):
        """
        前向传播。
        
        参数:
            X: 输入矩阵，形状 (seq_len, d_model)
        
        返回:
            output: 输出矩阵，形状 (seq_len, d_model)
            attention_weights: 注意力权重，形状 (seq_len, seq_len)
        """
        Q = X @ self.W_Q
        K = X @ self.W_K
        V = X @ self.W_V
        
        scores = Q @ K.T / np.sqrt(self.d_model)
        attention_weights = softmax(scores)
        output = attention_weights @ V
        
        return output, attention_weights


def demonstrate():
    """完整的自注意力逐步演示（第01课教学用）"""
    np.random.seed(42)
    
    seq_len = 4
    d_model = 8
    
    print("=" * 70)
    print("第0步：准备输入序列")
    print("=" * 70)
    print(f"句子：['我', '喜欢', '深度', '学习']")
    print(f"序列长度 seq_len = {seq_len}")
    print(f"模型维度 d_model = {d_model}")
    print()
    
    X = np.random.randn(seq_len, d_model)
    print(f"输入矩阵 X 的形状: {X.shape}")
    print("X =")
    print(np.round(X, 3))
    print()
    
    # 第1步
    print("=" * 70)
    print("第1步：生成 Query / Key / Value")
    print("=" * 70)
    W_Q = np.random.randn(d_model, d_model)
    W_K = np.random.randn(d_model, d_model)
    W_V = np.random.randn(d_model, d_model)
    Q = X @ W_Q
    K = X @ W_K
    V = X @ W_V
    print(f"Q 的形状: {Q.shape}")
    print(f"K 的形状: {K.shape}")
    print(f"V 的形状: {V.shape}")
    print()
    
    # 第2步
    print("=" * 70)
    print("第2步：计算注意力分数  scores = Q @ K.T")
    print("=" * 70)
    scores = Q @ K.T
    print(f"scores 的形状: {scores.shape}")
    print("scores =")
    print(np.round(scores, 3))
    print()
    
    # 第3步
    print("=" * 70)
    print("第3步：缩放  scores = scores / sqrt(d_k)")
    print("=" * 70)
    scores = scores / np.sqrt(d_model)
    print("缩放后的 scores =")
    print(np.round(scores, 3))
    print()
    
    # 第4步
    print("=" * 70)
    print("第4步：Softmax — 将分数转换为注意力权重")
    print("=" * 70)
    attention_weights = softmax(scores)
    print(f"attention_weights 的形状: {attention_weights.shape}")
    print("attention_weights =")
    print(np.round(attention_weights, 4))
    print("每行求和验证:", np.round(np.sum(attention_weights, axis=1), 6))
    print()
    
    # 第5步
    print("=" * 70)
    print("第5步：加权求和  output = attention_weights @ V")
    print("=" * 70)
    output = attention_weights @ V
    print(f"output 的形状: {output.shape}")
    print("output =")
    print(np.round(output, 3))
    print()
    
    # 总结
    print("=" * 70)
    print("总结：自注意力的完整流程")
    print("=" * 70)
    print("""
输入 X (seq_len, d_model)
    │
    ├──→ Q = X @ W_Q ──┐
    ├──→ K = X @ W_K ──┼→ scores = Q @ K.T / sqrt(d_k)
    └──→ V = X @ W_V ──┘              │
                                       ▼
                              attention_weights = softmax(scores)
                                       │
                                       ▼
                                    output = weights @ V

关键洞察：
• Q/K/V 都来自同一个 X，只是经过不同的线性变换
• 注意力权重矩阵是 (seq_len, seq_len)，每行是一个概率分布
• 每个输出位置都能看到所有输入位置，没有距离限制
""")


if __name__ == "__main__":
    demonstrate()
    
    print("=" * 70)
    print("验证封装好的 SelfAttention 类")
    print("=" * 70)
    
    attn = SelfAttention(d_model=8)
    X_test = np.random.randn(4, 8)
    out, weights = attn.forward(X_test)
    
    print(f"输入形状:  {X_test.shape}")
    print(f"输出形状:  {out.shape}")
    print(f"权重形状:  {weights.shape}")
    print()
    print("✅ 自注意力实现完成！")
    print()
    print("接下来可以运行: python visualize.py")
    print("查看注意力权重的可视化热力图。")
