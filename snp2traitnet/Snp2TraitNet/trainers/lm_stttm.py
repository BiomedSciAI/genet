import torch
from torch import nn
import pytorch_lightning as pl
import torch.nn.functional as F
from torchmetrics.classification import BinaryAccuracy, BinaryPrecision, BinaryRecall, BinaryAUROC
from Snp2TraitNet.utils.trainer_utils import import_class

class Snp2TraitTwoTowerLightningModule(pl.LightningModule):
    def __init__(self, model_class, model_params, learning_rate=1e-3, weight_decay=0.0, optimizer_name="adam"):
        super().__init__()
        mcls = import_class(model_class)
        self.model = mcls(**model_params)
        self.learning_rate = learning_rate
        self.weight_decay = weight_decay
        self.optimizer_name = optimizer_name

        self.train_metrics = nn.ModuleDict({
            'acc': BinaryAccuracy(),
            'prec': BinaryPrecision(),
            'rec': BinaryRecall(),
            'auc': BinaryAUROC()
        })
        self.val_metrics = nn.ModuleDict({
            'acc': BinaryAccuracy(),
            'prec': BinaryPrecision(),
            'rec': BinaryRecall(),
            'auc': BinaryAUROC()
        })
        self.test_metrics = nn.ModuleDict({
            'acc': BinaryAccuracy(),
            'prec': BinaryPrecision(),
            'rec': BinaryRecall(),
            'auc': BinaryAUROC()
        })


    def forward(self, a_ids, b_ids):
        return self.model(a_ids, b_ids)

    def step(self, batch, stage):
        a_ids, b_ids, labels = batch
        logits = self(a_ids, b_ids)
        loss = F.binary_cross_entropy_with_logits(logits, labels.float())
        probs = torch.sigmoid(logits)

        metrics = getattr(self, f"{stage}_metrics")
        for name, metric in metrics.items():
            metric.update(probs, labels)
        self.log(f"{stage}_loss", loss, prog_bar=True)
        for name, metric in metrics.items():
            self.log(f"{stage}_{name}", metric.compute(), prog_bar=True)
            metric.reset()
        return loss
    
    def on_train_start(self):
        for metric in self.train_metrics.values():
            metric.to(self.device)

    def on_validation_start(self):
        for metric in self.val_metrics.values():
            metric.to(self.device)

    def on_test_start(self):
        for metric in self.test_metrics.values():
            metric.to(self.device)

    def training_step(self, batch, batch_idx):
        return self.step(batch, 'train')

    def validation_step(self, batch, batch_idx):
        return self.step(batch, 'val')

    def test_step(self, batch, batch_idx):
        return self.step(batch, 'test')

    def configure_optimizers(self):
        if self.optimizer_name.lower() == "adam":
            optimizer = torch.optim.Adam(self.parameters(), lr=self.learning_rate, weight_decay=self.weight_decay)
        elif self.optimizer_name.lower() == "adamw":
            optimizer = torch.optim.AdamW(self.parameters(), lr=self.learning_rate, weight_decay=self.weight_decay)
        else:
            raise ValueError(f"Unsupported optimizer: {self.optimizer_name}")
        return optimizer
