from flask import Flask, render_template
import simplejson
import os
from GENETViz.src.utils import *
import sys

app = Flask(__name__)
DATA_DIR = os.path.join(app.static_folder, 'data')
llm_service = sys.argv[1] if len(sys.argv) > 1 else "ollama" # rits or ollama

def main():
    app.run(debug=True, port=11748)

@app.route('/')
def index():
    datasets = gather_datasets_info(DATA_DIR)
    dataset_key, dataset_items = pick_random(datasets)
    if dataset_key is not None and dataset_items is not None:
        dataset_path = os.path.join(DATA_DIR, dataset_key)
        filedict = extract_graph_files(dataset_path, dataset_items[0])
        datasets_info = gather_datasets_info(DATA_DIR)
    else:
        filedict = {}
        datasets_info = {}
    return render_template('index.html', data=simplejson.dumps(filedict, ignore_nan=True), datasets_info=simplejson.dumps(datasets_info, ignore_nan=True), llm_service=llm_service)


@app.route('/api/datasets')
def list_datasets():
    datasets = gather_datasets_info(DATA_DIR)
    return simplejson.dumps(datasets, ignore_nan=True)


@app.route('/api/files/<dataset>/<version>')
def get_files(dataset, version):
    dataset_path = os.path.join(DATA_DIR, dataset)
    filedict = extract_graph_files(dataset_path, version)
    return simplejson.dumps(filedict, ignore_nan=True)



if __name__ == '__main__':
    app.run(debug=True, port=11748)
