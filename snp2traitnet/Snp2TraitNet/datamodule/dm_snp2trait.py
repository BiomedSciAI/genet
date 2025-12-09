
import pandas as pd
from torch.utils.data import DataLoader
from sklearn.model_selection import train_test_split
import pytorch_lightning as pl
from Snp2TraitNet.datamodule.ds_snp2trait import SnpTraitPairDataset

class Snp2TraitDataModule(pl.LightningDataModule):
    def __init__(self, csv_path, batch_size=128, num_negatives=1, a_col_name='SNP', b_col_name='TRAIT', seed_everything=101):
        super().__init__()
        self.csv_path = csv_path
        self.batch_size = batch_size
        self.num_negatives = num_negatives
        self.a_col_name = a_col_name
        self.b_col_name = b_col_name
        self.seed_everything = int(seed_everything)

    def prepare_data(self):
        df = pd.read_csv(self.csv_path, index_col=False)
        df = df[[self.a_col_name, self.b_col_name]]
        self.snp_vocab = sorted(df[self.a_col_name].unique())
        self.trait_vocab = sorted(df[self.b_col_name].unique())
        self.snp2id = {a: i for i, a in enumerate(self.snp_vocab)}
        self.id2snp = {v: k for k, v in self.snp2id.items()}
        self.trait2id = {b: i for i, b in enumerate(self.trait_vocab)}
        self.id2trait = {v: k for k, v in self.trait2id.items()}
        df[self.a_col_name] = df[self.a_col_name].map(self.snp2id)
        df[self.b_col_name] = df[self.b_col_name].map(self.trait2id)
        self.pairs = list(df.itertuples(index=False, name=None))
        self.num_snp = len(self.snp2id)
        self.num_trait = len(self.trait2id)

    def setup(self, stage=None):
        train_val, test = train_test_split(self.pairs, test_size=0.15, random_state=self.seed_everything)
        train, val = train_test_split(train_val, test_size=0.15, random_state=self.seed_everything)
        self.train_dataset = SnpTraitPairDataset(train, self.num_snp, self.num_trait, self.num_negatives)
        self.val_dataset = SnpTraitPairDataset(val, self.num_snp, self.num_trait, self.num_negatives)
        self.test_dataset = SnpTraitPairDataset(test, self.num_snp, self.num_trait, self.num_negatives)

    def train_dataloader(self):
        return DataLoader(self.train_dataset, batch_size=self.batch_size, shuffle=True)

    def val_dataloader(self):
        return DataLoader(self.val_dataset, batch_size=self.batch_size)

    def test_dataloader(self):
        return DataLoader(self.test_dataset, batch_size=self.batch_size)
