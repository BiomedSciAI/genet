import os
import simplejson
import pandas as pd
import re
import random

def pick_random(d):
    if not d: return (None, None)
    k = random.choice(list(d))
    return (k, random.choice(d[k]))


def extract_graph_files(dataset_path, version):
    filedict = {}
    for f in os.listdir(dataset_path):
        if version not in f:
            continue
        if '.json' in f:
            with open(os.path.join(dataset_path,f), 'r') as file:
                graph = simplejson.load(file)
            filedict['graph'] = graph
        elif 'entities' in f:
            filedict['graph_entities'] = pd.read_csv(os.path.join(dataset_path,f), index_col=False).to_dict(orient='records')
        elif 'relations' in f:
            filedict['graph_relations'] = pd.read_csv(os.path.join(dataset_path,f), index_col=False).to_dict(orient='records')
    return filedict

def gather_datasets_info(data_path):
    datasets = {}
    for dataset_name in os.listdir(data_path):
        dataset_path = os.path.join(data_path, dataset_name)
        if os.path.isdir(dataset_path):
            versions = set()
            for filename in os.listdir(dataset_path):
                match = re.search(r'_v(\d+)\.', filename)
                if match:
                    versions.add(f"v{match.group(1)}")
            datasets[dataset_name] = sorted(list(versions))
    return datasets