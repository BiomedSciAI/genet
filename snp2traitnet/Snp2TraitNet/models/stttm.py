
import torch
import torch.nn as nn

class Snp2TraitTwoTowerModel(nn.Module):
    def __init__(
        self,
        num_a,
        num_b,
        embedding_dim=128,
        hidden_dim=256,
        num_hidden_layers=2,
        dropout_rate=0.1,
        activation="ReLU"
    ):
        super().__init__()
        self.num_a = num_a
        self.num_b = num_b

        self.a_embedding = nn.Embedding(num_a, embedding_dim)
        self.b_embedding = nn.Embedding(num_b, embedding_dim)

        self.layernorm_a = nn.LayerNorm(embedding_dim)
        self.layernorm_b = nn.LayerNorm(embedding_dim)

        act_fn = getattr(nn, activation)()

        layers = []
        input_dim = embedding_dim * 2
        for _ in range(num_hidden_layers):
            layers.append(nn.Linear(input_dim, hidden_dim))
            layers.append(act_fn)
            layers.append(nn.LayerNorm(hidden_dim))
            layers.append(nn.Dropout(dropout_rate))
            input_dim = hidden_dim
        layers.append(nn.Linear(hidden_dim, 1))

        self.scorer = nn.Sequential(*layers)

    def forward(self, a_ids, b_ids):
        a_emb = self.layernorm_a(self.a_embedding(a_ids))
        b_emb = self.layernorm_b(self.b_embedding(b_ids))
        combined = torch.cat([a_emb, b_emb], dim=-1)
        score = self.scorer(combined).squeeze(-1)
        return score

    @torch.no_grad()
    def predict_associated_b(self, a_id, threshold=0.5):
        a_tensor = torch.tensor([a_id] * self.num_b)
        b_tensor = torch.arange(self.num_b)
        logits = self.forward(a_tensor, b_tensor)
        probs = torch.sigmoid(logits)
        associated_b_ids = torch.where(probs > threshold)[0].tolist()
        return associated_b_ids, probs[associated_b_ids].tolist()

    @torch.no_grad()
    def predict_associated_a(self, b_id, threshold=0.5):
        b_tensor = torch.tensor([b_id] * self.num_a)
        a_tensor = torch.arange(self.num_a)
        logits = self.forward(a_tensor, b_tensor)
        probs = torch.sigmoid(logits)
        associated_a_ids = torch.where(probs > threshold)[0].tolist()
        return associated_a_ids, probs[associated_a_ids].tolist()

    @torch.no_grad()
    def predict_association_score(self, a_id, b_id):
        a_tensor = torch.tensor([a_id])
        b_tensor = torch.tensor([b_id])
        logit = self.forward(a_tensor, b_tensor).item()
        prob = torch.sigmoid(torch.tensor(logit)).item()
        return logit, prob

    @torch.no_grad()
    def top_k_b(self, a_id, k=10):
        a_tensor = torch.tensor([a_id] * self.num_b)
        b_tensor = torch.arange(self.num_b)
        logits = self.forward(a_tensor, b_tensor)
        probs = torch.sigmoid(logits)
        topk_probs, topk_indices = torch.topk(probs, k)
        return topk_indices.tolist(), topk_probs.tolist()

    @torch.no_grad()
    def top_k_a(self, b_id, k=10):
        b_tensor = torch.tensor([b_id] * self.num_a)
        a_tensor = torch.arange(self.num_a)
        logits = self.forward(a_tensor, b_tensor)
        probs = torch.sigmoid(logits)
        topk_probs, topk_indices = torch.topk(probs, k)
        return topk_indices.tolist(), topk_probs.tolist()
