import argparse
import os
from LitMiner.src.litsearch import *
from mellea import MelleaSession
from mellea.backends.types import ModelOption
from mellea.stdlib.sampling import RejectionSamplingStrategy
from mellea.stdlib.requirement import req, check, simple_validate
from LitMiner.src.rits import RITSBackend, RITS
from mellea.backends.ollama import OllamaModelBackend
from mellea.backends import model_ids
from LitMiner.src.helper import *
import json
import pandas as pd
from typing import Dict
from tqdm import tqdm

def main():
        
    parser = argparse.ArgumentParser(description="Tiny Literature Miner.")
    parser.add_argument("--query", type=str, default="age-related macular degeneration", help="Term to search in pubmed.")
    parser.add_argument("--retmax", type=int, default=50000, help="Max number of articles to retrieve")
    parser.add_argument("--output_path", type=str, default="litminer/LitMiner/output", help="Output path")
    parser.add_argument("--extraction_config_json", type=str, default="litminer/LitMiner/config/entity_relation_extraction.json", help="Config json for mellea initialization")
    parser.add_argument("--categorization_config_json", type=str, default="litminer/LitMiner/config/entity_type_categorization.json", help="Config json for mellea initialization")
    parser.add_argument("--backend", type=str, default="ollama", help="LLM service: ollama, rits, etc")
    
    args = parser.parse_args()
    query_dict = extract_and_process_terms_from_txt(args.query)
    
    query = query_dict['name']
    query_encoded = query_dict['term']
    articles_path = os.path.join(args.output_path, derive_acronym(query), 'articles.json')
    
    # 1. Run query to fetch pubmed ids and metadata to process
    pmids = search_pubmed(query_encoded, retmax=args.retmax)
    os.makedirs(args.output_path, exist_ok=True)
    os.makedirs(os.path.join(args.output_path, derive_acronym(query)), exist_ok=True)
    articles = fetch_metadata(pmids)
    with open(articles_path, "w") as json_file:
        json.dump(articles, json_file, indent=4)
        
    # Skp 1. Load json
    with open(articles_path, 'r') as f:
        articles = json.load(f)
    
    # 2. Initialize mellea chat session with RITS models
    m = instantiate_mellea(args.backend)
    
    # 3. Load config and initialize knowledge graph extraction function
    with open(args.extraction_config_json, 'r') as f:
        config = json.load(f)
    
    namespace = {'json': json, 'req': req, 'simple_validate': simple_validate, 'RejectionSamplingStrategy': RejectionSamplingStrategy}
    for item in config['requirements']:
        if 'validation_fn' in item:
            exec(item['validation_fn']['arg']['fn'], namespace)
            
    def extract_entities_and_relations(m: MelleaSession, title:str, abstract:str, **kwargs):
        entitites_and_relations = m.instruct(
            config['prompt'],
            requirements=[
                namespace[item['name']](item['arg']) if 'validation_fn' not in item else namespace[item['name']](item['arg'], validation_fn=namespace[item['validation_fn']['fn']](lambda x: namespace[item['validation_fn']['arg']['name']](x))) for item in config['requirements']
            ],
            strategy=namespace[config['strategy']['name']](**config['strategy']['params']),
            user_variables={"title": title, "abstract": abstract},
            return_sampling_results=config['return_sampling_results'],
        )
        if entitites_and_relations.success:
            print(f'THIS IS THE SUCCESSFUL RESPONSE: {str(entitites_and_relations.result)}')
            result = json.loads(str(entitites_and_relations.result))
            for r in result:
                r.update(kwargs)
            return result
        else:
            print(f'THIS IS THE FAILED RESPONSE: {str(entitites_and_relations.result)}')
            for i in range(len(entitites_and_relations.sample_actions)):
                # Get the generated sample and its corresponding validations
                sample_generation = entitites_and_relations.sample_generations[i]
                sample_validations = entitites_and_relations.sample_validations[i]
                for res, val in sample_validations:
                    print(res.description)
                    print(val.as_bool(), val.reason)
            return []
        
    # 4. loop over articles and process each article and save them
    relations_path = os.path.join(args.output_path, derive_acronym(query), 'relations.json')
    er_list = []
    keys_to_remove = ['title', 'abstract']
    print('biomedical entity relation extraction started')
    for article in tqdm(articles):
        m = instantiate_mellea(args.backend)
        kwargs = {k: v for k, v in article.items() if k not in keys_to_remove}
        result = extract_entities_and_relations(m, article['title'], article['abstract'], **kwargs)
        er_list += result
        with open(relations_path, "w") as json_file:
            json.dump(er_list, json_file, indent=4)
            
    # Skip 1-4. Option load articles and relations
    articles_path = os.path.join(args.output_path, derive_acronym(query), 'articles.json')
    relations_path = os.path.join(args.output_path, derive_acronym(query), 'relations.json')
    with open(articles_path, 'r') as f:
        articles = json.load(f)
    with open(relations_path, 'r') as f:
        relations = json.load(f)
            
    # 5. label entity types
    et_config_json = args.categorization_config_json
    with open(et_config_json, 'r') as f:
        et_config = json.load(f)

    namespace = {'json': json, 'req': req, 'simple_validate': simple_validate, 'RejectionSamplingStrategy': RejectionSamplingStrategy}
    for item in et_config['requirements']:
        if 'validation_fn' in item:
            exec(item['validation_fn']['arg']['fn'], namespace)
            
    def categorize_entity_type(m: MelleaSession, entity:str, context:str, **kwargs):
        entity_type = m.instruct(
            et_config['prompt'],
            requirements=[
                namespace[item['name']](item['arg']) if 'validation_fn' not in item else namespace[item['name']](item['arg'], validation_fn=namespace[item['validation_fn']['fn']](lambda x: namespace[item['validation_fn']['arg']['name']](x))) for item in et_config['requirements']
            ],
            strategy=namespace[et_config['strategy']['name']](**et_config['strategy']['params']),
            user_variables={"entity": entity, "context": context},
            return_sampling_results=et_config['return_sampling_results'],
            grounding_context={
                "entity": entity,
                "paragraph": context
            },
        )
        if entity_type.success:
            result = str(entity_type.result)
            return result
        else:
            return "others"
    
    relations_with_provenance_path = os.path.join(args.output_path, derive_acronym(query), 'relations_with_provenance.json')
    rwp = []
    print('biomedical entity categorization and annotation started')
    for item in tqdm(relations):
        criteria = {k:v for k, v in item.items() if k in ['authors', 'year', 'journal', 'doi']}
        selected_articles = [article for article in articles if flexible_dict_match(article, criteria)]
        if len(selected_articles) == 0:
            print(f"I could not find matching articles for the following criteria: \nCRT: {criteria}")
            continue
        else:
            try:
                abstract = selected_articles[0]['abstract']
                doi = selected_articles[0]['doi']
                if not isinstance(abstract, str):
                    continue
            except:
                print(f"For some reason this article doesn't have abstract: \nART: {selected_articles[0]}")
                continue
        try:
            new_dict = {}
            m = instantiate_mellea(args.backend)
            result1 = categorize_entity_type(m, item['entity1'], abstract)
            new_dict['entity1'] = item['entity1']
            new_dict['entity1_type'] = result1
            
            m = instantiate_mellea(args.backend)
            result2 = categorize_entity_type(m, item['entity2'], abstract)
            new_dict['entity2'] = item['entity2']
            new_dict['entity2_type'] = result2
            new_dict['relation'] = item['relation']
            new_dict['text'] = abstract
            new_dict['doi'] = doi
            rwp.append(new_dict)
            with open(relations_with_provenance_path, "w") as json_file:
                json.dump(rwp, json_file, indent=4)
        except:
            continue
    
    # Skip 1-5. Option load articles and relations
    articles_path = os.path.join(args.output_path, derive_acronym(query), 'articles.json')
    relations_path = os.path.join(args.output_path, derive_acronym(query), 'relations.json')
    relations_with_provenance_path = os.path.join(args.output_path, derive_acronym(query), 'relations_with_provenance.json')
    with open(articles_path, 'r') as f:
        articles = json.load(f)
    with open(relations_path, 'r') as f:
        relations = json.load(f)
    with open(relations_with_provenance_path, 'r') as f:
        relations_with_provenance = json.load(f)
        
    #6. Process litminer output
    df_relations_with_provenance = pd.DataFrame(relations_with_provenance)
    entities_series = pd.Series(sorted(list(set(df_relations_with_provenance['entity1'].to_list() + df_relations_with_provenance['entity2'].to_list()))))
    entities_series.to_csv(os.path.join(args.output_path, derive_acronym(query), 'entities.txt'), header=False, index=False, lineterminator='\n')
    
    relation_series = pd.Series(sorted(list(set(df_relations_with_provenance['relation'].to_list()))))
    relation_series.to_csv(os.path.join(args.output_path, derive_acronym(query), 'relations.txt'), header=False, index=False, lineterminator='\n')
    
    ser1 = df_relations_with_provenance['entity1'] + ' ' + df_relations_with_provenance['entity1_type']
    ser2 = df_relations_with_provenance['entity2'] + ' ' + df_relations_with_provenance['entity2_type']
    combined_series = pd.Series(pd.concat([ser1, ser2], ignore_index=True).astype(str).str.lower().unique())
    combined_series.to_csv(os.path.join(args.output_path, derive_acronym(query), 'entities_and_types.txt'), header=False, index=False, lineterminator='\n')
    
    df_relations_with_provenance['entity1_and_type'] = ser1
    df_relations_with_provenance['entity2_and_type'] = ser2
    df_relations_with_provenance.to_csv(os.path.join(args.output_path, derive_acronym(query),'all_relations_with_entity_and_type.csv'), index=False)
    


if __name__ == "__main__":

    main()