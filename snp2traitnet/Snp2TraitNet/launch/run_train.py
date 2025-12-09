import os
from pytorch_lightning.cli import LightningCLI
import datetime
from clearml import Task

class snp2traitCLI(LightningCLI):
    
    def add_arguments_to_parser(self, parser):
        parser.add_argument("--project_name", type=str, default="genet")
        parser.add_argument("--task_name", type=str, default="snp2trait")

    def before_instantiate_classes(self):

        os.makedirs(self.config[self.config["subcommand"]]["trainer"]["default_root_dir"], exist_ok=True)
        
        now = datetime.datetime.now()
        datetime_string = now.strftime("%Y-%m-%d-%H-%M-%S")

        Task.init(
            project_name=self.config[self.config["subcommand"]]["project_name"],
            task_name=f"{self.config[self.config['subcommand']]['task_name']}_lm_batch{self.config[self.config['subcommand']]['data']['init_args']['batch_size']}_edim{self.config[self.config['subcommand']]['model']['init_args']['model_params']['embedding_dim']}_hlayers{self.config[self.config['subcommand']]['model']['init_args']['model_params']['num_hidden_layers']}_drate{self.config[self.config['subcommand']]['model']['init_args']['model_params']['dropout_rate']}_{datetime_string}",
        )

if __name__ == '__main__':
    snp2traitCLI()
