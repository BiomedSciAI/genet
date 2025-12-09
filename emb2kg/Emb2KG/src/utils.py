import h5py
import numpy as np
import subprocess
import os
import argparse

def extract_embeddings_from_hdf5(hdf5_filepath):
    try:
        with h5py.File(hdf5_filepath, 'r') as f:
            embeddings = []
            for key in f.keys():  # Iterate through the groups (text_ids or texts)
                group = f[key]
                if 'embedding' in group:
                    embedding = group['embedding'][:] #[:] gets the data
                    embeddings.append(embedding)

            if embeddings:
                return np.array(embeddings)
            else:
                return np.array([]) # Return empty array if no embeddings are found

    except OSError as e:  # Handle file opening errors
        raise Exception(f"Error opening HDF5 file: {e}")
    except Exception as e:
        raise Exception(f"An unexpected error occurred: {e}")

def run_biobert_command(input_path):
    script_path = os.path.join(os.path.dirname(__file__), "biobert-pytorch", "embedding", "run_embedding.py")
    
    relation_command = f'python {script_path} --model_name_or_path dmis-lab/biobert-base-cased-v1.1 --data_path {os.path.join(input_path, "relations.txt")} --output_path {os.path.join(input_path, "relations.h5")} --pooling mean'
    
    relation_result = subprocess.run(relation_command, 
                                     shell=True,
                                     capture_output=True, 
                                     text=True)
    
    et_command = f'python {script_path} --model_name_or_path dmis-lab/biobert-base-cased-v1.1 --data_path {os.path.join(input_path, "entities_and_types.txt")} --output_path {os.path.join(input_path, "entities_and_types.h5")} --pooling mean'
    
    et_result = subprocess.run(et_command,
                               shell=True,
                               capture_output=True,
                               text=True)

    return relation_result, et_result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Process to generate embeddings")
    
    parser.add_argument(
        "--input_path",
        type=str,
        default="litminer/output/amd",
        required=False,
        help="Path to the output of LitMiner",
    )
    
    args = parser.parse_args()
    run_biobert_command(args.input_path)