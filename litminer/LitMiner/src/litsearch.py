import requests
from xml.etree import ElementTree

def search_pubmed(query, retmax=100, sort="relevance"):
    """Search PubMed and return a list of PMIDs."""
    esearch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    params = {
        "db": "pubmed",
        "term": query,
        "sort": sort,  # or "relevance", "date", "pub+date", etc.
        "retmode": "json",
        "retmax": retmax
    }
    response = requests.get(esearch_url, params=params)
    response.raise_for_status()
    data = response.json()
    return data["esearchresult"]["idlist"]

def fetch_metadata(pmids):
    """Fetch detailed metadata for a list of PMIDs."""
    efetch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
    
    articles = []
    batch_size = 100
    for i in range(0, len(pmids), batch_size):
        params = {
            "db": "pubmed",
            "id": ",".join(pmids[i: i + batch_size]),
            "retmode": "xml"
        }
        response = requests.get(efetch_url, params=params)
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
        
        for article in root.findall(".//PubmedArticle"):
            title = article.findtext(".//ArticleTitle")
            abstract = article.findtext(".//Abstract/AbstractText")
            journal = article.findtext(".//Journal/Title")
            pub_date = article.find(".//PubDate")
            year = pub_date.findtext("Year") if pub_date is not None else None

            # Authors
            authors = []
            for author in article.findall(".//Author"):
                last = author.findtext("LastName")
                fore = author.findtext("ForeName")
                if last and fore:
                    authors.append(f"{fore} {last}")

            # DOI
            doi = None
            for id_elem in article.findall(".//ArticleId"):
                if id_elem.attrib.get("IdType") == "doi":
                    doi = id_elem.text
                    break

            articles.append({
                "title": title,
                "abstract": abstract,
                "authors": authors,
                "year": year,
                "journal": journal,
                "doi": doi
            })
    return articles