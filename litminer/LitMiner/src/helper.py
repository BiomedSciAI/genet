import pandas as pd
from mellea import MelleaSession, start_session
from mellea.backends.types import ModelOption
from LitMiner.src.rits import RITSBackend, RITS
import os
from dotenv import load_dotenv
from pathlib import Path

# Load .env from the root directory
env_path = Path(__file__).resolve().parents[2] / '.env'
load_dotenv(dotenv_path=env_path)

def flatten_if_contains_list(lst: list) -> list:
    if any(isinstance(i, list) for i in lst):
        return [item for sublist in lst for item in (sublist if isinstance(sublist, list) else [sublist])]
    return lst

def extract_and_process_terms_from_txt(query:str):
    if not os.path.isfile(query):
        return {'name': query, 'term': query}
        
    with open(query, 'r') as file:
        terms = [line.strip() for line in file if line.strip()]

    if len(terms) < 2:
        encoded_query = terms[0]
        return encoded_query

    base_term = terms[0]
    other_terms = terms[1:]

    query_parts = flatten_if_contains_list([f"({base_term} AND {term.strip()})" if ',' not in term else [f"({base_term} AND {t.strip()})" for t in term.split(',')] for term in other_terms])
    query_parts = [base_term] + query_parts
    encoded_query = " OR ".join(query_parts)

    return {'name': base_term, 'term': encoded_query}


def instantiate_mellea(backend:str):
    model_id = os.environ["OLLAMA_MODEL"] if os.environ["OLLAMA_MODEL"] else ''
    if backend == 'ollama':
        m = start_session(
            backend_name="ollama",
            model_id=model_id,
            model_options={ModelOption.MAX_NEW_TOKENS: 1000,
                           ModelOption.SEED: 101, 
                           ModelOption.TEMPERATURE:1}
        )
    elif backend == 'rits':
        m = MelleaSession(
            backend=RITSBackend(
                RITS.DEEPSEEK_V3,
                model_options={ModelOption.MAX_NEW_TOKENS: 1000, 
                               ModelOption.SEED: 101, 
                               ModelOption.TEMPERATURE:1}
            )
        )
    return m

def derive_acronym(s: str) -> str:
    words = s.split()
    
    if len(words) == 1:
        return s.lower()
    
    acronym = ''
    for word in words:
        acronym += word[:1]
    
    if len(acronym) < 3:
        acronym = ''.join(word[0] for word in words)
        acronym = acronym.ljust(3, 'X')
    
    return acronym[:max(3, len(acronym))].lower()

def flexible_dict_match(item, criteria):
    common_keys = set(item.keys()) & set(criteria.keys())
    
    for key in common_keys:
        item_val = item[key]
        criteria_val = criteria[key]
        
        if item_val is None:
            continue
        
        if isinstance(item_val, list) and isinstance(criteria_val, list):
            if item_val != criteria_val:
                return False
        
        # Otherwise, do a direct comparison
        elif item_val != criteria_val:
            return False
    
    return True


def export_column_to_txt(df, column_name, output_filename):
    try:
        column_series = pd.Series(df[column_name].astype(str).str.lower().unique())
        column_series.to_csv(output_filename, header=False, index=False, lineterminator='\n')
        print(f"Column '{column_name}' exported to '{output_filename}' successfully.")
    except KeyError:
        print(f"Error: Column '{column_name}' not found in the DataFrame.")
    except Exception as e:
        print(f"An error occurred during file export: {e}")
        
