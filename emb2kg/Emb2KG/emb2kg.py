import h5py
import numpy as np
from sklearn.cluster import KMeans
import umap
import pandas as pd
import json
import argparse
import os
import re
from Emb2KG.src.utils import *
    
def main():
    
    parser = argparse.ArgumentParser(description="Process to create entities and relations from evidence mining pipeline")
    parser.add_argument(
        "--trait_label",
        type=str,
        default=None,
        required=False,
        help="prefix label for the output directory and files",
    )
    
    parser.add_argument(
        "--input_path",
        type=str,
        default="litminer/LitMiner/output/adx",
        required=False,
        help="Path to the output of LitMiner",
    )
    
    parser.add_argument(
        "--output_path",
        type=str,
        default="viz/GENETViz/static/data",
        required=False,
        help="Path to the output of LitMiner",
    )
    
    parser.add_argument(
        "--n_clusters",
        type=int,
        default=10,
        required=False,
        help="Number of clusters to identify in entities and relations",
    )

    args = parser.parse_args()
    if args.trait_label == None:
        trait_label = args.input_path.split('/')[-1]
    else:
        trait_label = args.trait_label
    
    input_path = args.input_path
    output_path = args.output_path
    n_clusters = args.n_clusters
    
    _, __ = run_biobert_command(input_path)
    print(_)
    print(__)
    
    filename_entities = os.path.join(input_path,'entities_and_types.h5')
    filepath_entities = os.path.join(input_path,'entities_and_types.txt')
    filename_relations = os.path.join(input_path, 'relations.h5')
    filepath_relations = os.path.join(input_path, 'relations.txt')
    all_relations_path = os.path.join(input_path, 'all_relations_with_entity_and_type.csv')
    
    # Entity Column Names
    col_entity_1 = 'entity1_and_type'
    col_entity_2 = 'entity2_and_type'
    col_relation = 'relation'
    
    # JSON Output Path
    os.makedirs(f'{output_path}/{trait_label}', exist_ok=True)
    existing_graph_files = [int(re.findall(r'_v(\d+)', item)[0]) if re.findall(r'_v(\d+)', item) else -9999 for item in os.listdir(f'{output_path}/{trait_label}')]
    if len(existing_graph_files) > 0:
        n = max(existing_graph_files) + 1
    else:
        n = 0
    graph_entities_path = f'{output_path}/{trait_label}/graph_entities_v{str(n)}.csv'
    graph_relations_path = f'{output_path}/{trait_label}/graph_relations_v{str(n)}.csv'
    json_output_path = f'{output_path}/{trait_label}/graph_v{str(n)}.json'

    extracted_embeddings_entities = extract_embeddings_from_hdf5(filename_entities)
    extracted_embeddings_relations = extract_embeddings_from_hdf5(filename_relations)

    # Clustering + UMAP
    kmeans_entities = KMeans(init="k-means++", n_clusters=n_clusters, n_init=4, random_state=0)
    kmeans_entities.fit(extracted_embeddings_entities)
    two_d_embedding_entities = umap.UMAP().fit_transform(extracted_embeddings_entities)


    kmeans_relations = KMeans(init="k-means++", n_clusters=n_clusters, n_init=4, random_state=0)
    kmeans_relations.fit(extracted_embeddings_relations)
    two_d_embedding_relations = umap.UMAP().fit_transform(extracted_embeddings_relations)

    # Dataframes with Cluster Indices and Dimensionality Reduction for Entities and Relations

    with open(filepath_entities, 'r') as f:
        lines_entities = f.readlines()
    lines_entities = [line.replace('"', '').replace("'", '').replace('-', '').strip() for line in lines_entities]

    df_emb_entities = pd.DataFrame(two_d_embedding_entities)
    df_emb_entities.columns = ['x', 'y']
    df_emb_entities['c'] = kmeans_entities.labels_
    df_emb_entities['entity'] = lines_entities

    with open(filepath_relations, 'r') as f:
        lines_relations = f.readlines() # Read all lines into a list
    # Clean up newline characters if needed:
    lines_relations = [line.replace('"', '').replace("'", '').replace('-', '').strip() for line in lines_relations]  # Remove leading/trailing whitespaces

    df_emb_relations = pd.DataFrame(two_d_embedding_relations)
    df_emb_relations.columns = ['x', 'y']
    df_emb_relations['c'] = kmeans_relations.labels_
    df_emb_relations['relation'] = lines_relations
    

    # generate lookup dictionaries
    entity_cluster_lookup_dict = {item['entity']: int(item['c']) for index, item in df_emb_entities.iterrows()}
    relation_cluster_lookup_dict = {item['relation']: int(item['c']) for index, item in df_emb_relations.iterrows()}


    # import relations dataset
    df_all_relations = pd.read_csv(all_relations_path, index_col=False)
    # filter out if NAN in any of: entities or relations
    df_all_relations = df_all_relations.fillna('missing')
    # df_all_relations = df_all_relations.dropna(subset=[col_entity_1, col_entity_2, col_relation])
    for col in [col_entity_1, col_entity_2, col_relation]:
        df_all_relations[col] = df_all_relations[col].map(lambda a: a.replace('"', '').replace("'", '').replace('-', '').strip())
        
    
    # adding cluster indices for entities and relations
    df_all_relations['entity1_cluster'] = pd.Series(df_all_relations[col_entity_1].str.lower()).map(entity_cluster_lookup_dict)
    df_all_relations['entity2_cluster'] = pd.Series(df_all_relations[col_entity_2].str.lower()).map(entity_cluster_lookup_dict)
    df_all_relations['relation_cluster'] = pd.Series(df_all_relations[col_relation].str.lower()).map(relation_cluster_lookup_dict)


    # export graph data for MVP visualizations
    ### entities = [{entity_id: , entity: , entity_cluster_id: }]
    graph_entities = df_emb_entities[['entity', 'c']].reset_index()
    graph_entities.columns = ['entity_id', 'entity', 'entity_cluster_id']
    graph_entities.to_csv(graph_entities_path, index=False)


    ### relations = [{relation_id: , entity1_id:, entity2_id:, relation: , text: , entity1_cluster_id: , entity2_cluster_id: , relation_cluster_id: }]
    entity_id_lookup_dict = {item['entity'].replace('"', '').replace("'", '').replace('-', '').strip(): item['entity_id'] for index, item in graph_entities.iterrows()}
    for ind, col in enumerate([col_entity_1, col_entity_2]):
        df_all_relations[f'entity{str(ind+1)}_id'] = df_all_relations[col].map(lambda a: entity_id_lookup_dict[a.lower().replace('"', '').replace("'", '').replace('-', '').strip()])
    graph_relations = df_all_relations.reset_index()
    if 'doc_id' in graph_relations.columns:
        gr_columns = ['index', 'entity1_id', 'entity2_id', 'relation', 'text', 'entity1_cluster', 'entity2_cluster', 'relation_cluster', 'doc_id']
        gr_update_columns = ['relation_id', 'entity1_id', 'entity2_id', 'relation', 'text', 'entity1_cluster_id', 'entity2_cluster_id', 'relation_cluster_id', 'doc_id']
    elif 'doi' in graph_relations.columns:
        gr_columns = ['index', 'entity1_id', 'entity2_id', 'relation', 'text', 'entity1_cluster', 'entity2_cluster', 'relation_cluster', 'doi']
        gr_update_columns = ['relation_id', 'entity1_id', 'entity2_id', 'relation', 'text', 'entity1_cluster_id', 'entity2_cluster_id', 'relation_cluster_id', 'doi']
    else: 
        gr_columns = ['index', 'entity1_id', 'entity2_id', 'relation', 'text', 'entity1_cluster', 'entity2_cluster', 'relation_cluster']
        gr_update_columns = ['relation_id', 'entity1_id', 'entity2_id', 'relation', 'text', 'entity1_cluster_id', 'entity2_cluster_id', 'relation_cluster_id']
    graph_relations = graph_relations[gr_columns]
    graph_relations.columns = gr_update_columns
    graph_relations.to_csv(graph_relations_path, index=False)
    
    graph_nodes = create_list_of_dictionaries_for_graph_nodes(graph_entities)
    graph_links = create_list_of_dictionaries_for_graph_links(graph_relations)
    graph = {'nodes': graph_nodes, 'links': graph_links}
    
    with open(json_output_path, 'w') as f:
        json.dump(graph, f)

def create_list_of_dictionaries_for_graph_nodes(df):
    result = []
    for category in sorted(df['entity_cluster_id'].unique().tolist()):
        values_b = df.loc[df['entity_cluster_id'] == category, 'entity_id'].tolist()
        result.append({'entity_cluster_id': category, 'entity_ids': values_b})
    return result

def create_list_of_dictionaries_for_graph_links(df):
    result = []
    grdf = df.groupby(['entity1_cluster_id', 'entity2_cluster_id'])['relation_id'].count().reset_index()
    for index, item in grdf.iterrows():
        values_b = df.loc[(df['entity1_cluster_id'] == item['entity1_cluster_id']) & (df['entity2_cluster_id'] == item['entity2_cluster_id']), 'relation_id'].tolist()
        result.append({'source': int(item['entity1_cluster_id']), 'target': int(item['entity2_cluster_id']), 'relation_ids': values_b, 'value': len(values_b)})
    return result


    

if __name__ == "__main__":
    main()