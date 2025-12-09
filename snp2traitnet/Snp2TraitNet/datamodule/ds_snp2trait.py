
import torch
from torch.utils.data import Dataset
import random

class SnpTraitPairDataset(Dataset):
    def __init__(self, positive_pairs, num_snp, num_trait, num_negatives=1):
        self.positive_pairs = set(positive_pairs)
        self.num_snp = num_snp
        self.num_trait = num_trait
        self.num_negatives = num_negatives
        self.data = self._generate_data()

    def _generate_data(self):
        data = []
        for a, b in self.positive_pairs:
            data.append((a, b, 1))
            for _ in range(self.num_negatives):
                b_neg = random.randint(0, self.num_trait - 1)
                while (a, b_neg) in self.positive_pairs:
                    b_neg = random.randint(0, self.num_trait - 1)
                data.append((a, b_neg, 0))
        return data

    def __len__(self):
        return len(self.data)

    def __getitem__(self, idx):
        return tuple(torch.tensor(x) for x in self.data[idx])
