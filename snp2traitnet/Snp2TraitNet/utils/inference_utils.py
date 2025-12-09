from typing import List, Dict, Optional, Union, Callable, Tuple, Set
import requests
import json
import time
from bs4 import BeautifulSoup
import html
import re
import urllib.parse
import os
import pandas as pd
from Snp2TraitNet.trainers.lm_stttm import Snp2TraitTwoTowerLightningModule
from Snp2TraitNet.datamodule.dm_snp2trait import Snp2TraitDataModule
# from Snp2TraitNet.utils.inference_utils import *
from dotenv import load_dotenv
load_dotenv()
user_agent = os.getenv("USERAGENT")
orphanet_api_key = os.getenv("ORPHANET_API_KEY")
full_ontologies_list = ['EFO', 'GO', 'HP', 'MONDO', 'Orphanet', 'HANCESTRO', 'NCIT', 'OBA', 'PATO', 'MedGen', 'OMIM', 'MeSH']
ontologies_minus_omim = ['EFO', 'GO', 'HP', 'MONDO', 'Orphanet', 'HANCESTRO', 'NCIT', 'OBA', 'PATO', 'MedGen', 'MeSH']
codes_to_filter = ['MedGen:CN517202', 'MedGen:CN169374']

def load_snp2trait_net(data_path: str ='Snp2TraitNet/datasets/snp2trait.csv', checkpoint_path:str ='Snp2TraitNet/output/snp2trait/checkpoints/stttm-epochepoch=14-stepstep=247734-vallossval_loss=0.12.ckpt') ->  Tuple[Snp2TraitDataModule, pd.DataFrame, Snp2TraitTwoTowerLightningModule]:
    # Load data module
    s2tdm = Snp2TraitDataModule(csv_path=data_path,
        batch_size= 512,
        num_negatives= 10,
        a_col_name= 'SNP',
        b_col_name= 'TRAIT',
        seed_everything= 101)
    s2tdm.prepare_data()

    # Load dataset
    df = pd.read_csv(data_path, index_col=False)

    # Load model checkpoint
    lm = Snp2TraitTwoTowerLightningModule.load_from_checkpoint(
        checkpoint_path,
        model_class='Snp2TraitNet.models.stttm.Snp2TraitTwoTowerModel',
        model_params={
            'num_a': 548627,
            'num_b': 16014,
            'embedding_dim': 256,
            'hidden_dim': 512,
            'num_hidden_layers': 2,
            'dropout_rate': 0.1,
            'activation': 'ReLU'
        }
    )
    
    return s2tdm, df, lm

def searh_codes_in_ontologies(term: str, ontologies_list: List[str] = ontologies_minus_omim) -> List[str]: # we can limit ontologies to EFO and MONDO
    codes = []
    for ont in ontologies_list:
        codes = codes + search_ontology(term, ontology=ont)
    return codes

def filter_codes_by_dataframe(codes: List[str], df: pd.DataFrame, excluded_codes: List[str] = codes_to_filter) -> List[str]:
    trait_set = set(df['TRAIT'].str.replace(':','_'))
    filtered_codes = [c['short_form'] for c in codes if c['short_form'].replace(':', '_') in trait_set and c['short_form'].replace(':', '_') not in excluded_codes]
    return filtered_codes

def retrieve_snps_from_trait_codes(codes: List[str], s2tdm: Snp2TraitDataModule, lm: Snp2TraitTwoTowerLightningModule, topk=1) -> List[Tuple[str, float]]:
    snps_list = []
    for fc in codes:
        topk_indices, topk_probs = lm.model.top_k_a(s2tdm.trait2id[fc], k=topk)
        snps_list = snps_list + list(zip(topk_indices, topk_probs))
    return snps_list

def retrieve_traits_from_snps_list(snps_list: List[str], s2tdm: Snp2TraitDataModule, lm: Snp2TraitTwoTowerLightningModule, topk: int=1 ) -> List[Tuple[str, float]]:
    traits_list = []
    for fs in snps_list:
        topk_indices, topk_probs = lm.model.top_k_b(s2tdm.snp2id[fs], k=topk)
        traits_list = traits_list + list(zip(topk_indices, topk_probs))
    traits_list = sorted(traits_list, key=lambda x: x[1], reverse=True)
    return traits_list

def retrieve_traits_names(traits_list: List[str], s2tdm: Snp2TraitDataModule, df: pd.DataFrame, ontologies_list: List[str] = ['EFO', 'MONDO'], excluded_codes: List[str] = codes_to_filter):
    trait_codes = get_unique_preserving_order([s2tdm.id2trait[trait] for trait, _ in traits_list])
    trait_codes = [t for t in trait_codes if t not in excluded_codes]
    traits_names = [get_ontology_info(tc.split('_')[0], tc) if '_' in tc else get_ontology_info(tc.split(':')[0], tc) for tc in trait_codes]
    traits_names = deduplicate_dicts(traits_names, keys=['label'])
    traits_names = [t['label'] for t in traits_names if (t['label'].lower() != 'not specified') & (t['label'].lower() != 'not provided')]
    traits_names = list(set(traits_names))
    return traits_names

def get_gene_names_from_snps_list(snps_list: List[Tuple[str, float]], filtered_codes: List[str], s2tdm: Snp2TraitDataModule, df: pd.DataFrame) -> List[str]:
    rs_ids = [s2tdm.id2snp[snp] for snp, _ in snps_list]
    filtered_df_by_rsids = df[df['SNP'].isin(rs_ids)]
    rs_ids = filtered_df_by_rsids[~filtered_df_by_rsids['TRAIT'].isin(filtered_codes)]['SNP'].tolist()
    snp_data = get_snp_data(rs_ids)
    potential_genes = list(set([b for a in list(snp_data.values()) for b in a]))
    return potential_genes

def get_snp_data(rs_ids):
    """
    Fetches SNP data for a RS ID from the NCBI Entrez API.

    Args:
        rs_ids (str): A list of RS ID strings (e.g., ['rs1045648', 'rs1805105']).

    Returns:
        dict: A dictionary where keys are the RS ID and values are the
              corresponding JSON summary data.
    """

    chunk_size = 100
    headers = {"User-Agent": user_agent}
    all_id_list = []

    for start in range(0, len(rs_ids), chunk_size):
        # Step 1: Use esearch to find the UIDs for the RS ID
        chunk = rs_ids[start:start + chunk_size]
        search_term = " OR ".join(chunk)
        search_term = urllib.parse.quote(search_term)

        esearch_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=snp&retmode=json&retmax={len(chunk)}&term={search_term}"

        resp = requests.get(esearch_url, headers=headers)
        resp.raise_for_status()
        search_data = resp.json()

        # Step 2: Extract the list of UIDs from the search results
        ids = search_data.get("esearchresult", {}).get("idlist", [])
        if not ids:
            continue

        all_id_list.extend(ids)

        # Respect NCBI’s rate‑limit policy
        time.sleep(0.25)
    
    # Step 3: Use esummary to fetch the summary data for the UIDs
    snp_details = {}
    for start in range(0, len(all_id_list), chunk_size):
        chunk = all_id_list[start:start + chunk_size]
        id_string = ",".join(chunk)
        esummary_url = f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=snp&id={id_string}&retmode=json"

        esummary_response = requests.get(esummary_url, headers=headers)
        esummary_response.raise_for_status()
        summary_data = esummary_response.json()

        result_list = summary_data.get("result", {})
        if "uids" in result_list:
            for uid in result_list["uids"]:
                snp_details[f'rs{uid}'] = set()
                docsum = result_list.get(uid, {})
                snp_details[f'rs{uid}'].update([d.get('name', '') for d in docsum.get('genes',[])])
                snp_details[f'rs{uid}'] = list(snp_details[f'rs{uid}'])
    return snp_details

def get_gene_description_by_symbol(gene_symbol):
    """
    Fetches the description for a gene symbol from the NCBI Entrez Gene database.

    Args:
        gene_symbol (str): The gene symbol (e.g., 'APOE').

    Returns:
        str: The full gene description or a message indicating it was not found.
    """
    # Step 1: Search for the Gene ID (UID) using the gene symbol
    esearch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    esearch_params = {
        "db": "gene",
        "term": f"{gene_symbol}[sym] AND human[orgn]",  # Search for symbol in human
        "retmode": "json",
    }
    headers = {
        'User-Agent': user_agent
    }

    esearch_response = requests.get(esearch_url, params=esearch_params, headers=headers)
    esearch_response.raise_for_status()
    search_data = esearch_response.json()

    id_list = search_data.get("esearchresult", {}).get("idlist", [])
    if not id_list:
        return f"Gene symbol '{gene_symbol}' not found in the human gene database."

    gene_id = id_list[0]
    time.sleep(.25)

    # Step 2: Fetch the document summary using the Gene ID
    esummary_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
    esummary_params = {
        "db": "gene",
        "id": gene_id,
        "retmode": "json",
    }
    headers = {
        'User-Agent': user_agent
    }

    esummary_response = requests.get(esummary_url, params=esummary_params, headers=headers)
    esummary_response.raise_for_status()
    summary_data = esummary_response.json()

    # Step 3: Extract the description from the JSON
    docsum = summary_data.get("result", {}).get(str(gene_id), {})
    description = docsum.get("summary", "Description not found.")
    
    return description

def get_ontology_info(ontology_name, term_id):
    """
    Fetches the label and description of a term from the OLS API.
    
    Parameters:
        ontology_name (str): The ontology short name (e.g., 'mondo', 'efo').
        term_id (str): The full term ID (e.g., 'MONDO:0005148').
    
    Returns:
        dict: A dictionary with 'label' and 'description' if found, else an error message.
    """
    headers = {
        'User-Agent': user_agent
    }
    base_url = "https://www.ebi.ac.uk/ols/api/ontologies"
    term_id_encoded = term_id.replace(":", "_")
    url = f"{base_url}/{ontology_name}/terms?iri=http://purl.obolibrary.org/obo/{term_id_encoded}"
    if ontology_name.lower() == 'medgen':
        return get_medgen_info(term_id)
    elif ontology_name.lower() =='orphanet':
        return get_orphanet_info(term_id)
    elif ontology_name.lower() == 'omim':
        return get_omim_info(term_id)
    elif ontology_name.lower() =='pato':
        return get_pato_info(term_id)
    elif ontology_name.lower() =='efo':
        return get_efo_info(term_id_encoded)
    else:
        if ontology_name.lower() == 'mesh':
            term_id_extracted = term_id_encoded.split('_')[-1]
            url = f"{base_url}/{ontology_name}/terms?iri=http://id.nlm.nih.gov/mesh/{term_id_extracted}"
        response = requests.get(url,headers=headers)
        time.sleep(.25)
        data = response.json()
        if response.status_code == 200:
            return {
                'label': [', '.join(d['synonyms']) if d['synonyms'] else 'Not found' for d in data['_embedded']['terms']][0], 
                'description': [', '.join(d['description']) if d['description'] else 'Not found' for d in data['_embedded']['terms']][0]
            }
        else:
            if ontology_name.lower() == 'hp':
                result = requests.get(f'https://www.ebi.ac.uk/ols4/api/search?q={term_id.replace("_", ":")}&ontology=hp&exact=true', headers=headers)
                time.sleep(.25)
                data = result.json()
                docs = data.get('response', {}).get('docs', [])
                new_target_iri = docs[0].get('iri', '') if docs else ''
                url = f"{base_url}/{ontology_name}/terms?iri={new_target_iri}"
                response = requests.get(url,headers=headers)
                time.sleep(.25)
                data = response.json()
                if response.status_code == 200:
                    return {
                        'label': [', '.join(d['synonyms']) if d['synonyms'] else 'Not found' for d in data['_embedded']['terms']][0], 
                        'description': [', '.join(d['description']) if d['description'] else 'Not found' for d in data['_embedded']['terms']][0]
                    }                    
                
            return {'label': 'Not found', 'description': 'Not found', 'error': f'Failed to fetch: {term_id_encoded}'}

def get_medgen_info(medgen_id):
    if ':' in medgen_id:
        term_extracted = medgen_id.split(':')[-1]
    elif '_' in medgen_id:
        term_extracted = medgen_id.split('_')[-1]
    
    headers = {
        'User-Agent': user_agent
    }
    url = f"https://www.ncbi.nlm.nih.gov/medgen/{term_extracted}?report=XML"
    response = requests.get(url, headers=headers)
    time.sleep(.25)
    if response.status_code == 200:
        text = html.unescape(response.text)
        try:
            soup = BeautifulSoup(text, "lxml-xml")
            title = soup.find('Title').text
            description = soup.find('Definition').text
            return {
                'label': title if title else "Not found",
                'description': re.sub(r'(\\n)+', '', description) if description else "Not found"
            }
        except:
            return {'label': 'Not found', 'description': 'Not found', 'error': f'Failed to fetch: {medgen_id}'}
    else:
        return {'label': 'Not found', 'description': 'Not found', 'error': f'Failed to fetch: {medgen_id}'}
    
def get_orphanet_info(orphacode_id):
    info = {}

    headers = {
        "accept": "application/json",
        "apiKey": orphanet_api_key,
        'User-Agent': user_agent
    }

    if ':' in orphacode_id:
        orphacode = orphacode_id.split(':')[-1]
    elif '_' in orphacode_id:
        orphacode = orphacode_id.split('_')[-1]
    name_url = f"https://api.orphacode.org/EN/ClinicalEntity/orphacode/{orphacode}/Name"
    name = requests.get(name_url, headers = headers)
    time.sleep(.25)
    
    if name.status_code == 200:
        name_data = name.json()
        info['label'] = name_data.get("Preferred term", "Not found")
    else:
        info['label'] = 'Not found'
    
    def_url = f"https://api.orphacode.org/EN/ClinicalEntity/orphacode/{orphacode}/Definition"
    defi = requests.get(def_url, headers = headers)
    time.sleep(.25)
    
    if defi.status_code == 200:
        defi_data = defi.json()
        info['description'] = defi_data.get("Definition", "Not found")
    else:
        info['description'] = 'Not found'

    if info.get('description') == 'Not found' and info.get('label') == 'Not found':
        info['error'] = f'Failed to fetch: {orphacode_id}'
    return info

def get_omim_info(omim_id):
    return {'label': 'Not found', 'description': 'Not found', "error": f"Failed to fetch OMIM data for {omim_id}"}

def get_pato_info(pato_id):
    iri = f"http://purl.obolibrary.org/obo/{pato_id.replace(':', '_')}"
    url = f"https://www.ebi.ac.uk/ols/api/terms?iri={iri}"
    headers = {
        'User-Agent': user_agent
    }
    response = requests.get(url, headers=headers)
    if response.status_code == 200:
        data = response.json()
        return {
            "label": data.get("_embedded", {}).get("terms", [])[0].get("label", "Not found"),
            "description": data.get("_embedded", {}).get("terms", [])[0].get("description", [])[0]
        }
    else:
        return {'label': 'Not found', 'description': 'Not found', "error": f"Failed to fetch PATO data for {pato_id}"}
    
def get_efo_info(efo_id):
    url = f'https://www.ebi.ac.uk/ols4/api/terms?iri=http://www.ebi.ac.uk/efo/{efo_id}'
    headers = {
        'User-Agent': user_agent
    }
    response = requests.get(url, headers=headers)
    if response.status_code == 200:
        data = response.json()
        if len(data.get("_embedded", {}).get("terms", []))>0:
            return {
                "label": data.get("_embedded", {}).get("terms", [])[0].get("label", "Not found"),
                "description": data.get("_embedded", {}).get("terms", [])[0].get("description", [])[0] if len(data.get("_embedded", {}).get("terms", [])[0].get("description", [])) > 0 else 'Not found'
            }
        else:
            return {'label': 'Not found', 'description': 'Not found', "error": f"Failed to fetch EFO data for {efo_id}"}
    else:
        return {'label': 'Not found', 'description': 'Not found', "error": f"Failed to fetch EFO data for {efo_id}"}


def search_medgen(term):
    base_url = 'https://www.ncbi.nlm.nih.gov'
    search_url = f"{base_url}/medgen/?term={term}"
    headers = {
        'User-Agent': user_agent
    }
    search_response = requests.get(search_url, headers=headers)
    time.sleep(.25)
    search_soup = BeautifulSoup(search_response.text, 'html.parser')

    pattern = re.compile(r'^/medgen/\d+$')
    first_link_tags = search_soup.find_all('a', href=pattern)
    
    if len(first_link_tags) == 0:
        return []

    flts = []
    for flt in first_link_tags:
        first_link = flt['href']
        if not first_link.startswith('http'):
            first_link = f"{base_url}{first_link}"
        result = {
            'iri': first_link,
            'ontology_name': 'medgen',
            'ontology_prefix': 'medgen',
            'short_form': f'MedGen_{first_link.split('/')[-1]}',
            'description': [],
            'label': '',
            'obo_id': f'MedGen_{first_link.split('/')[-1]}',
            'type': 'class'
        }
        desc = get_medgen_info(f'MedGen_{first_link.split('/')[-1]}')
        result.update(desc)
        flts.append(result)
    return flts

def search_omim(term):
    return []

def search_ontology(term, ontology='efo'):
    headers = {
        'User-Agent': user_agent
    }
    if ontology.lower() == 'medgen':
        return search_medgen(term)
    elif ontology.lower() == 'omim':
        return search_omim(term)
    else:
        url = f"https://www.ebi.ac.uk/ols4/api/search?q={term}&ontology={ontology.lower()}"
        response = requests.get(url, headers=headers)
        result = response.json()
        codes = result.get('response', {}).get('docs', [])
        # process further if needed
        if ontology.lower() == 'ordo':
            for c in codes:
                if 'ORDO_' in c['short_form']:
                    c['short_form'] = c['iri'].split('/')[-1]
        return codes

def get_snps_by_gene_name(gene_symbol: str, df: pd.DataFrame) -> List[str]:
    server = "https://rest.ensembl.org"
    ext = f"/lookup/symbol/homo_sapiens/{gene_symbol}?expand=1"
    headers = {
        "Content-Type": "application/json",
        'User-Agent': user_agent
    }

    response = requests.get(server + ext, headers=headers)
    response.raise_for_status()
    gene_data = response.json()
    gene_id = gene_data['id']
    time.sleep(.25)

    variation_ext = f"/overlap/id/{gene_id}?feature=variation"
    variation_response = requests.get(server + variation_ext, headers=headers)
    variation_response.raise_for_status()
    variations = variation_response.json()

    snps = [var['id'] for var in variations if var['id'].startswith('rs')]
    snp_set = set(df['SNP'])
    filtered_snps = [s for s in snps if s in snp_set]
    
    return filtered_snps

def get_unique_preserving_order(input_list):
    unique_list = []
    seen = set()
    for item in input_list:
        if item not in seen:
            unique_list.append(item)
            seen.add(item)
    return unique_list

def deduplicate_dicts(data: List[Dict[str, str]], keys=['label', 'description']) -> List[Dict[str, str]]:
    seen = set()
    unique_data = []
    for item in data:
        key = (item[key].strip().lower() for key in keys)
        if key not in seen:
            seen.add(key)
            unique_data.append(item)
    return unique_data