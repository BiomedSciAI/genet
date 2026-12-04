import datetime as dt
import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from xml.etree import ElementTree as ET
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
IDCONV = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
PUBTATOR3 = "https://www.ncbi.nlm.nih.gov/research/pubtator3-api"
BIOC_PMC = "https://www.ncbi.nlm.nih.gov/research/bionlp/RESTful/pmcoa.cgi/BioC_json/{pmcid}/unicode"
PMC_S3 = "https://pmc-oa-opendata.s3.amazonaws.com"
EUROPEPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"


class RateLimiter:
    def __init__(self, rate_per_s: float):
        self.interval = 1.0 / rate_per_s
        self.lock = threading.Lock()
        self.next_t = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            if now < self.next_t:
                time.sleep(self.next_t - now)
                now = time.monotonic()
            self.next_t = now + self.interval


class Cache:

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self.local = threading.local()
        self.connections = []
        self.lock = threading.Lock()
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v BLOB, ts REAL)")

    def _conn(self):
        if not hasattr(self.local, "conn"):
            self.local.conn = sqlite3.connect(self.path, timeout=60, check_same_thread=False)
            self.local.conn.execute("PRAGMA journal_mode=WAL")
            with self.lock:
                self.connections.append(self.local.conn)
        return self.local.conn

    def close(self):
        for connection in self.connections:
            connection.close()
        self.connections.clear()
        self.local = threading.local()

    def get(self, k: str) -> Optional[bytes]:
        row = self._conn().execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return row[0] if row else None

    def put(self, k: str, v: bytes):
        c = self._conn()
        c.execute("INSERT OR REPLACE INTO kv VALUES (?,?,?)", (k, v, time.time()))
        c.commit()


class HttpClient:
    def __init__(self, cache_path: Path, ncbi_rate: Optional[float] = None, tool: str = "genet-study",
                 frozen: bool = False, api_key: Optional[str] = None, email: Optional[str] = None):
        self.frozen = frozen
        self.api_key = api_key
        self.email = email
        self.tool = tool
        rate = ncbi_rate or (9.0 if self.api_key else 2.8)
        self.ncbi = RateLimiter(rate)
        self.pubtator = RateLimiter(2.8)
        self.other = RateLimiter(20.0)
        self.epmc = RateLimiter(5.0)
        self.cache = Cache(cache_path)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = f"{tool} (mailto:{self.email or 'unknown'})"
        self.stats: Dict[str, int] = {}
        self.stats_lock = threading.Lock()

    def _count(self, key: str):
        with self.stats_lock:
            self.stats[key] = self.stats.get(key, 0) + 1

    def _limiter(self, url: str) -> RateLimiter:
        if "pubtator3-api" in url:
            return self.pubtator
        if "eutils.ncbi" in url or "pmc.ncbi" in url or "bionlp/RESTful" in url:
            return self.ncbi
        if "ebi.ac.uk/europepmc" in url:
            return self.epmc
        return self.other

    def get(self, url: str, params: Optional[dict] = None, use_cache: bool = True, data: Optional[dict] = None,
            retries: int = 6, timeout: int = 120, allow_404: bool = False) -> Optional[bytes]:
        params = dict(params or {})
        if "eutils.ncbi" in url:
            params.setdefault("tool", self.tool)
            if self.email:
                params.setdefault("email", self.email)
            if self.api_key:
                params.setdefault("api_key", self.api_key)
        key_params = {k: v for k, v in params.items() if k not in ("api_key", "email", "tool")}
        key = hashlib.sha256(json.dumps([url, key_params, data], sort_keys=True).encode()).hexdigest()
        if use_cache or self.frozen:
            hit = self.cache.get(key)
            if hit is not None:
                self._count("cache_hit")
                return None if hit == b"__404__" else hit
        if self.frozen:
            raise RuntimeError(f"Missing frozen HTTP response: {key}")
        delay = 2.0
        for attempt in range(retries):
            self._limiter(url).wait()
            try:
                if data is not None:
                    r = self.session.post(url, params=params, data=data, timeout=timeout)
                else:
                    r = self.session.get(url, params=params, timeout=timeout)
            except requests.RequestException:
                self._count("net_error")
                time.sleep(delay)
                delay *= 2
                continue
            self._count(f"http_{r.status_code}")
            if r.status_code == 200:
                body = r.content
                if b'"ERROR"' in body[:300] and b"API rate limit" in body[:300]:
                    time.sleep(delay)
                    delay *= 2
                    continue
                if use_cache:
                    self.cache.put(key, body)
                return body
            if r.status_code in (403, 404) and allow_404:
                if use_cache:
                    self.cache.put(key, b"__404__")
                return None
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            raise RuntimeError(f"HTTP request failed: status {r.status_code}, request {key}") from None
        raise RuntimeError(f"HTTP request failed after {retries} attempts: request {key}") from None

    def get_json(self, url, params=None, **kw):
        b = self.get(url, params, **kw)
        return None if b is None else json.loads(b)

    def close(self):
        self.session.close()
        self.cache.close()

    def esearch_count(self, term: str, db: str = "pubmed", use_cache: bool = True) -> int:
        j = self.get_json(f"{EUTILS}/esearch.fcgi", {"db": db, "term": term, "retmode": "json", "rettype": "count"},
                          use_cache=use_cache)
        return int(j["esearchresult"]["count"])

    def esearch_ids(self, term: str, db: str = "pubmed", use_cache: bool = True) -> Dict:
        j = self.get_json(f"{EUTILS}/esearch.fcgi",
                          {"db": db, "term": term, "retmode": "json", "retmax": 9999, "sort": "pub_date"},
                          use_cache=use_cache)
        r = j["esearchresult"]
        if "ERROR" in r:
            raise RuntimeError(r["ERROR"])
        count = int(r["count"])
        if count > 9999:
            raise ValueError(f"esearch count {count} > 9999 for {term}; split the query")
        return {"ids": [int(x) for x in r["idlist"]], "count": count,
                "querytranslation": r.get("querytranslation", "")}

    def esummary(self, ids: Iterable, db: str = "pubmed", batch: int = 200) -> Dict[str, dict]:
        ids = [str(i) for i in ids]
        out = {}
        for i in range(0, len(ids), batch):
            chunk = ids[i:i + batch]
            j = self.get_json(f"{EUTILS}/esummary.fcgi", data={"db": db, "id": ",".join(chunk), "retmode": "json"})
            res = j.get("result", {})
            for u in res.get("uids", []):
                out[u] = res[u]
        return out

    def efetch_pubmed_xml(self, pmids: List, batch: int = 200) -> List[bytes]:
        out = []
        pmids = [str(p) for p in pmids]
        for i in range(0, len(pmids), batch):
            out.append(self.get(f"{EUTILS}/efetch.fcgi", data={"db": "pubmed", "id": ",".join(pmids[i:i + batch]),
                                                                "retmode": "xml"}))
        return out

    def idconv(self, pmids: List, batch: int = 200) -> Dict[int, dict]:
        out = {}
        pmids = [str(p) for p in pmids]
        for i in range(0, len(pmids), batch):
            j = self.get_json(IDCONV, {"ids": ",".join(pmids[i:i + batch]), "format": "json", "tool": self.tool,
                                       "email": self.email or "unknown@example.org"})
            for rec in j.get("records", []):
                if "pmid" in rec:
                    out[int(rec["pmid"])] = rec
        return out


EXCLUDED_PT = ["review", "systematic review", "meta-analysis", "editorial", "comment", "letter", "case reports",
               "retracted publication", "published erratum"]


def build_query(mesh: str, start: str, end: str, field: str = "MeSH Major Topic", use_dp: bool = False) -> str:
    q = f'"{mesh}"[{field}] AND {start}:{end}[edat]'
    if use_dp:
        q += f" AND {start}:{end}[dp]"
    q += ' AND "pubmed pmc open access"[filter] AND journal article[pt] NOT ('
    q += " OR ".join(f"{p}[pt]" for p in EXCLUDED_PT) + ")"
    return q


def _text(el) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def parse_pubmed_xml(xml_bytes: bytes) -> List[Dict]:
    root = ET.fromstring(xml_bytes)
    out = []
    for art in root.findall("PubmedArticle"):
        mc = art.find("MedlineCitation")
        pmid = int(mc.findtext("PMID"))
        a = mc.find("Article")
        abstract_parts = []
        for at in a.findall("Abstract/AbstractText"):
            label = at.get("Label")
            t = _text(at)
            if t:
                abstract_parts.append(f"{label}: {t}" if label else t)
        hist = {}
        for d in art.findall("PubmedData/History/PubMedPubDate"):
            try:
                hist[d.get("PubStatus")] = dt.date(int(d.findtext("Year")), int(d.findtext("Month")),
                                                   int(d.findtext("Day"))).isoformat()
            except (TypeError, ValueError):
                pass
        ids = {i.get("IdType"): i.text for i in art.findall("PubmedData/ArticleIdList/ArticleId")}
        pd_el = a.find("Journal/JournalIssue/PubDate")
        dp = " ".join(x for x in [pd_el.findtext("Year"), pd_el.findtext("Month"), pd_el.findtext("Day"),
                                  pd_el.findtext("MedlineDate")] if x) if pd_el is not None else ""
        mesh = []
        for mh in mc.findall("MeshHeadingList/MeshHeading"):
            d = mh.find("DescriptorName")
            mesh.append({"ui": d.get("UI"), "name": d.text, "major": d.get("MajorTopicYN") == "Y" or any(
                q.get("MajorTopicYN") == "Y" for q in mh.findall("QualifierName"))})
        out.append({
            "pmid": pmid,
            "title": _text(a.find("ArticleTitle")),
            "abstract": "\n".join(abstract_parts),
            "journal": a.findtext("Journal/Title") or "",
            "dp": dp,
            "edat": hist.get("entrez") or hist.get("pubmed"),
            "pubmed_date": hist.get("pubmed"),
            "pmcid": ids.get("pmc"),
            "doi": ids.get("doi"),
            "pub_types": [p.text for p in a.findall("PublicationTypeList/PublicationType")],
            "mesh": mesh,
        })
    return out


def retrieve_corpus(client: HttpClient, mesh: str, years: List[int], out_dir: Path, t0: str = "2022-12-31",
                    field: str = "MeSH Major Topic", edat_min: str = None, edat_max: str = None) -> Dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    lo, hi = edat_min, edat_max or t0
    manifest = {"mesh": mesh, "field": field, "t0": t0, "edat_window": [lo, hi], "years": {},
                "run_utc": dt.datetime.utcnow().isoformat() + "Z"}
    pmids: List[int] = []
    for y in years:
        s, e = f"{y}-01-01", f"{y}-12-31"
        s, e = max(s, lo) if lo else s, min(e, hi)
        s, e = s.replace("-", "/"), e.replace("-", "/")
        q = build_query(mesh, s, e, field)
        r = client.esearch_ids(q, use_cache=False)
        manifest["years"][y] = {"query": q, "querytranslation": r["querytranslation"], "count": r["count"]}
        pmids.extend(r["ids"])
    pmids = sorted(set(pmids))
    manifest["pool_total"] = len(pmids)
    papers = []
    for xml in client.efetch_pubmed_xml(pmids):
        papers.extend(parse_pubmed_xml(xml))
    by_pmid = {p["pmid"]: p for p in papers}
    missing = [p for p in pmids if p not in by_pmid]
    late = [p["pmid"] for p in papers if not p["edat"] or p["edat"] > hi or (lo and p["edat"] < lo)]
    manifest["efetch_missing"] = missing
    manifest["edat_after_t0" if not lo else "edat_outside_window"] = late
    manifest["n_papers"] = len(papers)
    with open(out_dir / "papers.jsonl", "w") as f:
        for p in sorted(papers, key=lambda x: x["pmid"]):
            if p["pmid"] in late:
                continue
            f.write(json.dumps(p) + "\n")
    with open(out_dir / "manifest.json", "w") as f:
        json.dump(manifest, f, indent=2)
    return manifest


def load_papers(path: Path) -> List[Dict]:
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]


KEEP_SECTIONS = {"TITLE", "ABSTRACT", "INTRO", "RESULTS", "DISCUSS", "CONCL", "FIG", "TABLE", "CASE", "OTHER"}
KEEP_TABLE_TYPES = {"table_caption", "table_title_caption"}
BODY_SECTIONS = {"RESULTS", "DISCUSS", "CONCL", "FIG", "TABLE", "CASE", "OTHER"}

TYPE_MAP = {
    "gene": "gene/protein", "species": "organism/microbe", "chemical": "chemical/drug", "disease": "disease/phenotype",
    "mutation": "variant", "dnamutation": "variant", "proteinmutation": "variant", "snp": "variant",
    "sequencevariant": "variant", "variant": "variant", "cellline": "cell/tissue/anatomy", "chromosome": "other",
}


def s3_versions(client: HttpClient, pmcid: str) -> List[int]:
    body = client.get(f"{PMC_S3}/", {"list-type": "2", "prefix": f"metadata/{pmcid}."})
    return sorted(int(v) for v in re.findall(rf"<Key>metadata/{pmcid}\.(\d+)\.json</Key>", body.decode()))


def s3_metadata(client: HttpClient, pmcid: str, version: int) -> Optional[dict]:
    return client.get_json(f"{PMC_S3}/metadata/{pmcid}.{version}.json", allow_404=True)


def pubtator_biocjson(client: HttpClient, pmids: List[int], batch: int = 100) -> Dict[int, dict]:
    out = {}
    for i in range(0, len(pmids), batch):
        chunk = pmids[i:i + batch]
        j = client.get_json(f"{PUBTATOR3}/publications/export/biocjson",
                            {"pmids": ",".join(map(str, chunk)), "full": "true"}, timeout=300)
        for doc in (j or {}).get("PubTator3", []):
            out[int(doc["pmid"])] = doc
    return out


def _ann_entity(a: dict) -> Optional[dict]:
    inf = a.get("infons", {})
    ident = inf.get("identifier")
    if not ident or ident in ("-", "None"):
        return None
    t = (inf.get("type") or "").lower()
    prefix = {"gene": "Gene", "species": "Taxon", "cellline": "CellLine", "chromosome": "Chr"}.get(t)
    if t in ("mutation", "dnamutation", "proteinmutation", "snp", "sequencevariant", "variant"):
        m = re.search(r"RS#:(\d+)", str(ident)) or re.search(r"\brs(\d+)\b", str(ident)) or \
            re.search(r"\brs(\d+)\b", inf.get("name") or "")
        eid = f"rs{m.group(1)}" if m else f"Var:{ident}"
    elif prefix == "CellLine":
        eid = "CellLine:" + str(ident).split(";")[0].replace(":", "_")
    elif prefix:
        eid = f"{prefix}:{str(ident).split(';')[0]}"
    else:
        eid = str(ident).split(";")[0].replace("MESH:", "MeSH:")
    return {"id": eid, "name": inf.get("name") or a.get("text"), "type": TYPE_MAP.get(t, "other"),
            "pt_type": inf.get("type")}


def passages_from_bioc(doc: dict) -> Tuple[List[dict], Dict[str, dict], str]:
    passages, mentions, abbr = [], {}, []
    for p in doc.get("passages", []):
        inf = p.get("infons", {})
        sec = inf.get("section_type") or ("TITLE" if inf.get("type") in ("title", "front") else "ABSTRACT")
        ptype = inf.get("type", "")
        ents = []
        for a in p.get("annotations", []):
            e = _ann_entity(a)
            if not e:
                continue
            for loc in a.get("locations", []):
                ents.append({**e, "start": loc["offset"] - p["offset"], "end": loc["offset"] - p["offset"] + loc["length"],
                             "text": a.get("text")})
            if a.get("text"):
                mentions.setdefault(a["text"].lower(), e)
        if sec == "ABBR":
            abbr.append(p.get("text", ""))
            continue
        if sec not in KEEP_SECTIONS or ptype.startswith("title") and sec not in ("TITLE",):
            continue
        if sec == "TABLE" and ptype not in KEEP_TABLE_TYPES:
            continue
        if sec == "FIG" and ptype not in ("fig_caption", "fig_title_caption"):
            continue
        if ptype.endswith("footnote") or ptype == "ref":
            continue
        text = p.get("text", "")
        if text.strip():
            passages.append({"section": sec, "type": ptype, "text": text, "entities": ents})
    return passages, mentions, "\n".join(abbr)


def _sec_type(title: str, sec_type: str) -> str:
    s = f"{sec_type} {title}".lower()
    if re.search(r"method|material|patients and|subjects|participants|statistic|experimental procedure", s):
        return "METHODS"
    if re.search(r"result", s):
        return "RESULTS"
    if re.search(r"discussion", s):
        return "DISCUSS"
    if re.search(r"conclu|summary", s):
        return "CONCL"
    if re.search(r"intro|background", s):
        return "INTRO"
    if re.search(r"supplement|acknowledg|funding|conflict|competing|author contrib|data availab|ethic|abbrev", s):
        return "DROP"
    return "OTHER"


def _itertext(el) -> str:
    skip = {"xref", "table", "graphic", "inline-formula", "disp-formula", "media"}
    parts = []

    def rec(e):
        if e.tag in skip and e.tag != "xref":
            if e.tail:
                parts.append(e.tail)
            return
        if e.text:
            parts.append(e.text)
        for c in e:
            rec(c)
        if e.tail:
            parts.append(e.tail)

    rec(el)
    s = "".join(parts)
    if el.tail:
        s = s[: len(s) - len(el.tail)]
    return re.sub(r"\s+", " ", s).strip()


def passages_from_jats(xml: bytes) -> List[dict]:
    root = ET.fromstring(xml)
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    out = []
    t = root.find(".//article-meta/title-group/article-title")
    if t is not None:
        out.append({"section": "TITLE", "type": "front", "text": _itertext(t), "entities": []})
    for ab in root.findall(".//article-meta/abstract"):
        if ab.get("abstract-type") in ("graphical", "teaser"):
            continue
        txt = " ".join(_itertext(p) for p in ab.iter("p"))
        if txt:
            out.append({"section": "ABSTRACT", "type": "abstract", "text": txt, "entities": []})
    body = root.find(".//body")
    if body is not None:
        def walk(sec, inherited):
            title = sec.findtext("title") or ""
            st = _sec_type(title, sec.get("sec-type", "")) if inherited in (None, "OTHER") else inherited
            for child in sec:
                if child.tag == "p" and st not in ("METHODS", "DROP"):
                    txt = _itertext(child)
                    if txt:
                        out.append({"section": st, "type": "paragraph", "text": txt, "entities": []})
                elif child.tag == "sec":
                    walk(child, st)
        for child in body:
            if child.tag == "sec":
                walk(child, None)
            elif child.tag == "p":
                txt = _itertext(child)
                if txt:
                    out.append({"section": "OTHER", "type": "paragraph", "text": txt, "entities": []})
    for fig in root.iter("fig"):
        cap = fig.find("caption")
        if cap is not None and _itertext(cap):
            out.append({"section": "FIG", "type": "fig_caption", "text": _itertext(cap), "entities": []})
    for tw in root.iter("table-wrap"):
        cap = tw.find("caption")
        if cap is not None and _itertext(cap):
            out.append({"section": "TABLE", "type": "table_caption", "text": _itertext(cap), "entities": []})
    return out


def project_mentions(passages: List[dict], mentions: Dict[str, dict]) -> None:
    keys = sorted((k for k in mentions if len(k) >= 3), key=len, reverse=True)
    if not keys:
        return
    pat = re.compile(r"(?<![\w-])(" + "|".join(re.escape(k) for k in keys[:3000]) + r")(?![\w-])", re.I)
    for p in passages:
        for m in pat.finditer(p["text"]):
            e = mentions.get(m.group(1).lower())
            if e:
                p["entities"].append({**e, "start": m.start(), "end": m.end(), "text": m.group(1)})


SECTION_CLASS = {"TITLE": "front", "ABSTRACT": "front", "INTRO": "background", "FIG": "caption", "TABLE": "caption"}
CLASS_ORDER = {"front": 0, "background": 1, "body": 2, "caption": 3}


def section_class(sec: str) -> str:
    return SECTION_CLASS.get(sec, "body")


def chunk_passages(passages: List[dict], title: str, max_chars: int = 6000, min_chars: int = 2400) -> List[dict]:
    chunks = []
    cur: List[dict] = []
    cur_sec = None
    passages = sorted(passages, key=lambda p: CLASS_ORDER[section_class(p["section"])])

    def flush():
        nonlocal cur
        if not cur:
            return
        text, ents, spans = "", [], []
        for p in cur:
            if text:
                text += "\n\n"
            off = len(text)
            text += p["text"]
            spans.append([off, len(text), p["section"]])
            for e in p["entities"]:
                ents.append({**e, "start": e["start"] + off, "end": e["end"] + off})
        secs = []
        for s in spans:
            if s[2] not in secs:
                secs.append(s[2])
        chunks.append({"section": "+".join(secs), "sections": secs, "spans": spans, "text": text, "entities": ents,
                       "n_passages": len(cur), "section_class": section_class(cur[0]["section"])})
        cur = []

    for p in passages:
        sec = section_class(p["section"])
        size = sum(len(x["text"]) for x in cur)
        if cur and (sec != cur_sec or (size >= min_chars and size + len(p["text"]) > max_chars)):
            flush()
        if len(p["text"]) > max_chars:
            flush()
            sents = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", p["text"])
            buf, start = "", 0
            pos = 0
            for s in sents:
                idx = p["text"].find(s, pos)
                pos = idx + len(s)
                if buf and len(buf) + len(s) > max_chars:
                    end = start + len(buf)
                    cur = [{**p, "text": p["text"][start:end].strip(), "entities": [
                        {**e, "start": e["start"] - start, "end": e["end"] - start} for e in p["entities"]
                        if start <= e["start"] and e["end"] <= end]}]
                    flush()
                    buf, start = "", idx
                buf = p["text"][start:pos]
            if buf:
                cur = [{**p, "text": p["text"][start:].strip(), "entities": [
                    {**e, "start": e["start"] - start, "end": e["end"] - start} for e in p["entities"]
                    if start <= e["start"]]}]
                flush()
            cur_sec = sec
            continue
        cur.append(p)
        cur_sec = sec
    flush()
    for i, c in enumerate(chunks):
        c["chunk_idx"] = i
        uniq = {}
        for e in c["entities"]:
            uniq.setdefault(e["id"], e)
        c["entity_ids"] = sorted(uniq)
        c["n_entities"] = len(uniq)
    return chunks


class FullTextFetcher:
    def __init__(self, client: HttpClient, out_dir: Path, workers: int = 8):
        self.client = client
        self.out_dir = out_dir
        self.workers = workers
        out_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()

    def _meta(self, pmcid: str) -> dict:
        versions = s3_versions(self.client, pmcid)
        if not versions:
            return {"versions": [], "status": "no_s3_record"}
        m1 = s3_metadata(self.client, pmcid, versions[0]) or {}
        mlast = s3_metadata(self.client, pmcid, versions[-1]) if len(versions) > 1 else m1
        return {"versions": versions, "license": m1.get("license_code"), "is_oa": m1.get("is_pmc_openaccess"),
                "is_retracted": bool(m1.get("is_retracted") or (mlast or {}).get("is_retracted")),
                "is_manuscript": m1.get("is_manuscript"), "xml_url_v1": m1.get("xml_url"), "status": "ok"}

    def _jats_v1(self, pmcid: str, version: int) -> Optional[bytes]:
        return self.client.get(f"{PMC_S3}/{pmcid}.{version}/{pmcid}.{version}.xml", allow_404=True)

    def _epmc(self, pmcid: str) -> Optional[bytes]:
        return self.client.get(f"{EUROPEPMC}/{pmcid}/fullTextXML", allow_404=True)

    def process(self, papers: List[dict]) -> Dict:
        pmids = [p["pmid"] for p in papers]
        bioc = pubtator_biocjson(self.client, pmids)
        stats = {"n_input": len(papers), "no_pmcid": 0, "no_s3_record": 0, "not_oa": 0, "retracted": 0,
                 "source": {}, "no_fulltext": 0, "multi_version": 0}
        results = {}

        def one(p):
            pmid = p["pmid"]
            doc = bioc.get(pmid)
            pmcid = p.get("pmcid") or (doc or {}).get("pmcid")
            rec = {"pmid": pmid, "pmcid": pmcid}
            if not pmcid:
                rec["status"] = "no_pmcid"
                return rec
            meta = self._meta(pmcid)
            rec.update({k: v for k, v in meta.items() if k != "xml_url_v1"})
            if meta["status"] != "ok":
                return rec
            if meta.get("is_oa") is False:
                rec["status"] = "not_oa"
                return rec
            if meta["is_retracted"]:
                rec["status"] = "retracted"
                return rec
            passages, mentions, abbr = passages_from_bioc(doc) if doc else ([], {}, "")
            has_body = any(x["section"] in BODY_SECTIONS for x in passages)
            source = None
            if has_body and len(meta["versions"]) == 1:
                source = "pubtator3_bioc"
            else:
                xml = self._jats_v1(pmcid, meta["versions"][0])
                src = "pmc_s3_v1_jats"
                if xml is None:
                    xml, src = self._epmc(pmcid), "europepmc_jats"
                if xml is not None:
                    try:
                        jp = passages_from_jats(xml)
                    except ET.ParseError:
                        jp = []
                    if any(x["section"] in BODY_SECTIONS for x in jp):
                        project_mentions(jp, mentions)
                        passages, source = jp, src
                if source is None and has_body:
                    source = "pubtator3_bioc_latest_version"
            if source is None:
                rec["status"] = "no_fulltext"
                return rec
            rec["status"] = "ok"
            rec["source"] = source
            rec["version_used"] = meta["versions"][0] if source != "pubtator3_bioc_latest_version" else meta["versions"][-1]
            chunks = chunk_passages(passages, p["title"])
            rec["n_passages"] = len(passages)
            rec["passages_by_section"] = {}
            for x in passages:
                rec["passages_by_section"][x["section"]] = rec["passages_by_section"].get(x["section"], 0) + 1
            rec["n_chunks"] = len(chunks)
            rec["n_chars"] = sum(len(c["text"]) for c in chunks)
            with open(self.out_dir / f"{pmid}.json", "w") as f:
                json.dump({"pmid": pmid, "pmcid": pmcid, "meta": rec, "abbr": abbr, "chunks": chunks}, f)
            return rec

        with ThreadPoolExecutor(self.workers) as ex:
            for rec in ex.map(one, papers):
                results[rec["pmid"]] = rec
                st = rec.get("status")
                if st != "ok":
                    stats[st] = stats.get(st, 0) + 1
                else:
                    stats["source"][rec["source"]] = stats["source"].get(rec["source"], 0) + 1
                    if len(rec.get("versions", [])) > 1:
                        stats["multi_version"] += 1
        stats["n_ok"] = sum(1 for r in results.values() if r.get("status") == "ok")
        with open(self.out_dir / "_fulltext_records.jsonl", "w") as f:
            for r in results.values():
                f.write(json.dumps(r) + "\n")
        return {"stats": stats, "records": results}


RELATIONS = ["cause", "induce", "inhibit", "activate", "suppress", "regulate", "mediate", "modulate", "associate",
             "correlate", "co-occur", "co-express", "co-localize", "bind", "interact", "phosphorylate", "transcribe",
             "translate", "encode", "mutate_to", "treat", "prevent", "ameliorate", "diagnose", "biomarker_of",
             "target", "contraindicated_with", "express_in", "localized_in", "progress_to", "manifest_as",
             "result_in", "complicate", "measured_by", "observed_in", "tested_in", "derived_from", "used_in",
             "others"]
RELATION_SYNONYMS = {
    "increase": "activate", "upregulate": "activate", "up-regulate": "activate", "enhance": "activate",
    "promote": "activate", "stimulate": "activate", "elevate": "activate", "decrease": "suppress",
    "downregulate": "suppress", "down-regulate": "suppress", "reduce": "suppress", "attenuate": "ameliorate",
    "alleviate": "ameliorate", "improve": "ameliorate", "rescue": "ameliorate", "protect": "prevent",
    "block": "inhibit", "impair": "inhibit", "associated_with": "associate", "associate_with": "associate",
    "associated": "associate", "linked_to": "associate", "related_to": "associate", "correlated_with": "correlate",
    "correlate_with": "correlate", "binds": "bind", "bind_to": "bind", "interact_with": "interact",
    "interacts_with": "interact", "expressed_in": "express_in", "localize_in": "localized_in",
    "localized_to": "localized_in", "localize_to": "localized_in", "lead_to": "result_in", "leads_to": "result_in",
    "causes": "cause", "induces": "induce", "trigger": "induce", "biomarker": "biomarker_of",
    "marker_of": "biomarker_of", "predict": "biomarker_of", "regulates": "regulate", "control": "regulate",
    "affect": "modulate", "influence": "modulate", "targets": "target", "treats": "treat", "observed": "observed_in",
    "found_in": "observed_in", "present_in": "observed_in", "detected_in": "observed_in", "measured_with": "measured_by",
    "risk_factor_for": "associate", "contribute_to": "cause", "mediates": "mediate", "co_occur": "co-occur",
    "coexpress": "co-express", "co_express": "co-express", "colocalize": "co-localize", "co_localize": "co-localize",
}
ENTITY_TYPES = ["gene/protein", "variant", "chemical/drug", "disease/phenotype", "pathway/process",
                "cell/tissue/anatomy", "organism/microbe", "metabolite", "clinical/procedure", "other"]

PROMPT = """You are a biomedical knowledge extraction assistant. Read the passage below, taken from the {section} section(s) of the research article titled "{title}".

Extract up to {max_triples} of the most important, distinct biomedical relations that the passage itself states as findings, claims, or established facts. Follow these rules:
- Use only information in the passage. Do not use outside knowledge.
- entity1 and entity2 are specific biomedical noun phrases (genes, proteins, variants, drugs, chemicals, diseases, phenotypes, pathways, biological processes, cell types, tissues, organisms, metabolites, clinical measures or procedures). Use the most specific canonical name, singular, without pronouns, determiners, or vague words such as "patients", "levels", "study", "group", "effect".
- Resolve abbreviations to the full name when the passage defines them, e.g. "alpha-synuclein (SNCA)" not "it".
- relation must be exactly one of: {relations}. Map an implied relation to the closest term. Do not use is_a.
- entity1_type and entity2_type must be one of: {types}.
- evidence must be one sentence copied verbatim from the passage that supports the relation.
- negated must be true if the passage says the relation does NOT hold (e.g. "no association").
- Skip relations about study design, statistics, or methods.
{entity_hint}
Return only a JSON object, no markdown: {{"triples": [{{"entity1": "...", "entity1_type": "...", "relation": "...", "entity2": "...", "entity2_type": "...", "negated": false, "evidence": "..."}}]}}. Return {{"triples": []}} if there is nothing to extract.

PASSAGE:
<<<
{text}
>>>"""

PROMPT_SHA = hashlib.sha256(PROMPT.encode()).hexdigest()[:12]


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _loose(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def parse_json_response(content: str) -> Optional[dict]:
    if content is None:
        return None
    s = content.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    if m:
        s = m.group(1).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(s[i:j + 1])
        except json.JSONDecodeError:
            pass
    return salvage_triples(s)


def salvage_triples(s: str) -> Optional[dict]:
    k = s.find("[")
    if k < 0:
        return None
    dec = json.JSONDecoder()
    out, pos = [], k + 1
    while True:
        m = re.compile(r"\s*,?\s*").match(s, pos)
        pos = m.end()
        if pos >= len(s) or s[pos] != "{":
            break
        try:
            obj, pos = dec.raw_decode(s, pos)
        except json.JSONDecodeError:
            break
        out.append(obj)
    return {"triples": out, "_salvaged": True} if out else None


def normalize_relation(r: str) -> Tuple[Optional[str], bool]:
    r0 = (r or "").strip().lower().replace(" ", "_")
    if r0 in RELATIONS:
        return r0, False
    if r0.replace("_", "-") in RELATIONS:
        return r0.replace("_", "-"), True
    if r0 in RELATION_SYNONYMS:
        return RELATION_SYNONYMS[r0], True
    r1 = re.sub(r"(e?s|ed|d)$", "", r0)
    for cand in (r1, r1 + "e"):
        if cand in RELATIONS:
            return cand, True
    return None, False


def normalize_type(t: str) -> str:
    t = (t or "").strip().lower()
    if t in ENTITY_TYPES:
        return t
    for et in ENTITY_TYPES:
        if t and (t in et or et.split("/")[0] in t):
            return et
    return "other"


class LLMClient:
    def __init__(self, model: str, base_url: str, api_key: Optional[str] = None, cache_path: Optional[Path] = None,
                 max_tokens: int = 6000, timeout: int = 300, frozen: bool = False):
        self.model = model
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.frozen = frozen
        self.key = api_key
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.cache = Cache(cache_path) if cache_path else None
        self.lock = threading.Lock()
        self.usage = {"calls": 0, "cache_hits": 0, "prompt_tokens": 0, "completion_tokens": 0, "retries": 0,
                      "http_errors": 0, "failed": 0}
        self.session = requests.Session()

    def chat(self, prompt: str) -> Tuple[Optional[str], dict]:
        key = hashlib.sha256(json.dumps([self.url, self.model, prompt, self.max_tokens]).encode()).hexdigest()
        if self.cache:
            hit = self.cache.get(key)
            if hit is not None:
                with self.lock:
                    self.usage["cache_hits"] += 1
                d = json.loads(hit)
                return d["content"], d["meta"]
        if self.frozen:
            raise RuntimeError(f"Missing frozen extraction response: {key}")
        body = {"model": self.model, "temperature": 0, "max_tokens": self.max_tokens,
                "messages": [{"role": "user", "content": prompt}]}
        delay = 3.0
        for attempt in range(8):
            try:
                headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
                r = self.session.post(self.url, headers=headers, json=body,
                                      timeout=self.timeout)
            except requests.RequestException:
                r = None
            if r is not None and r.status_code == 200:
                j = r.json()
                ch = (j.get("choices") or [{}])[0]
                content = (ch.get("message") or {}).get("content")
                u = j.get("usage") or {}
                meta = {"model_sha256": hashlib.sha256(str(j.get("model")).encode()).hexdigest(),
                        "finish_reason": ch.get("finish_reason"),
                        "prompt_tokens": u.get("prompt_tokens", 0), "completion_tokens": u.get("completion_tokens", 0),
                        "ts": time.time()}
                with self.lock:
                    self.usage["calls"] += 1
                    self.usage["prompt_tokens"] += meta["prompt_tokens"]
                    self.usage["completion_tokens"] += meta["completion_tokens"]
                if self.cache and content is not None:
                    self.cache.put(key, json.dumps({"content": content, "meta": meta}).encode())
                return content, meta
            with self.lock:
                self.usage["retries"] += 1
                if r is not None:
                    self.usage["http_errors"] += 1
            if r is not None and r.status_code in (400, 401, 403, 404):
                break
            time.sleep(delay)
            delay = min(delay * 2, 120)
        with self.lock:
            self.usage["failed"] += 1
        return None, {"error": getattr(r, "status_code", "network")}


class ChunkExtractor:
    def __init__(self, llm: LLMClient, max_triples: int = 8, min_entities: int = 2):
        self.llm = llm
        self.max_triples = max_triples
        self.min_entities = min_entities
        self.lock = threading.Lock()
        self.counts: Dict[str, int] = {}

    def _inc(self, k, n=1):
        with self.lock:
            self.counts[k] = self.counts.get(k, 0) + n

    def eligible(self, chunk: dict, disease_ids: set) -> bool:
        ids = set(chunk.get("entity_ids", []))
        if chunk["section_class"] == "front":
            return True
        if len(ids) >= self.min_entities:
            return True
        return bool(ids & disease_ids) and len(ids) >= 1 and len(chunk["text"]) > 200

    def build_prompt(self, chunk: dict, title: str) -> str:
        names = []
        seen = set()
        for e in chunk.get("entities", []):
            t = (e.get("text") or "").strip()
            if t and t.lower() not in seen:
                seen.add(t.lower())
                names.append(t)
        hint = ""
        if names:
            hint = ("- Entities already recognized in the passage: " + "; ".join(names[:80]) +
                    ". When an entity you extract is one of these, write it exactly as listed (keep gene symbols). "
                    "You may also extract entities that are not listed.\n")
        return PROMPT.format(section=", ".join(chunk.get("sections") or [chunk["section"]]), title=title,
                             max_triples=self.max_triples, relations=", ".join(RELATIONS),
                             types=", ".join(ENTITY_TYPES), entity_hint=hint, text=chunk["text"])

    def _link(self, name: str, chunk: dict, ev_span: Optional[Tuple[int, int]]) -> Optional[dict]:
        base = re.sub(r"\s*\([^()]{1,20}\)\s*$", "", name).strip() or name
        if base != name:
            hit = self._link(base, chunk, ev_span)
            if hit:
                return hit
        ln = _loose(name)
        if not ln:
            return None
        best = None
        for e in chunk.get("entities", []):
            for cand in (e.get("text") or "", e.get("name") or ""):
                lc = _loose(cand)
                if not lc:
                    continue
                if lc == ln:
                    score = 3
                elif len(lc) >= 3 and len(lc) >= 0.6 * len(ln) and re.search(
                        rf"(^|[^a-z0-9]){re.escape(cand.lower())}([^a-z0-9]|$)", name.lower()):
                    score = 2
                else:
                    continue
                if ev_span and ev_span[0] <= e["start"] <= ev_span[1]:
                    score += 0.5
                if best is None or score > best[0]:
                    best = (score, e)
        return {**best[1], "link_score": best[0]} if best else None

    def extract(self, chunk: dict, paper: dict) -> List[dict]:
        prompt = self.build_prompt(chunk, paper["title"])
        content, meta = self.llm.chat(prompt)
        self._inc("llm_calls")
        if content is None:
            self._inc("call_failed")
            return []
        if meta.get("finish_reason") == "length":
            self._inc("truncated")
        if "```" in content:
            self._inc("fenced_json")
        data = parse_json_response(content)
        if not isinstance(data, dict) or not isinstance(data.get("triples"), list):
            self._inc("json_error")
            return []
        if data.get("_salvaged"):
            self._inc("salvaged_partial_json")
        raw = data["triples"]
        self._inc("raw_triples", len(raw))
        if not raw:
            self._inc("empty_output")
        text = chunk["text"]
        ntext = _norm_ws(text).lower()
        out = []
        for t in raw[: self.max_triples + 2]:
            if not isinstance(t, dict) or not all(isinstance(t.get(k), str) and t.get(k).strip() for k in
                                                  ("entity1", "relation", "entity2")):
                self._inc("schema_error")
                continue
            self._inc("schema_valid")
            rel, mapped = normalize_relation(t["relation"])
            if rel is None:
                self._inc("invalid_relation")
                continue
            if mapped:
                self._inc("relation_mapped")
            self._inc("relation_valid")
            e1, e2 = _norm_ws(t["entity1"]), _norm_ws(t["entity2"])
            if _loose(e1) == _loose(e2) or len(_loose(e1)) < 2 or len(_loose(e2)) < 2:
                self._inc("trivial_entity")
                continue
            ev = _norm_ws(str(t.get("evidence") or ""))
            idx = ntext.find(ev.lower()) if ev else -1
            if idx < 0 and ev:
                le = _loose(ev)
                lt = _loose(text)
                if le and le in lt:
                    idx = 0
            if idx < 0:
                self._inc("evidence_mismatch")
                continue
            self._inc("evidence_verified")
            raw_idx = text.lower().find(ev.lower()[:40]) if ev else -1
            ev_span = (raw_idx, raw_idx + len(ev)) if raw_idx >= 0 else None
            sec = chunk["sections"][0] if chunk.get("sections") else chunk["section"]
            if ev_span:
                for s, e_, sname in chunk.get("spans", []):
                    if s <= ev_span[0] < e_:
                        sec = sname
                        break
            l1, l2 = self._link(e1, chunk, ev_span), self._link(e2, chunk, ev_span)
            self._inc("linked_entities", int(bool(l1)) + int(bool(l2)))
            out.append({
                "entity1": e1, "entity1_type": normalize_type(t.get("entity1_type")),
                "entity1_id": l1["id"] if l1 else None, "entity1_id_name": l1["name"] if l1 else None,
                "entity1_id_type": l1["type"] if l1 else None, "entity1_link": l1["link_score"] if l1 else 0,
                "relation": rel, "relation_raw": t["relation"], "negated": bool(t.get("negated", False)),
                "entity2": e2, "entity2_type": normalize_type(t.get("entity2_type")),
                "entity2_id": l2["id"] if l2 else None, "entity2_id_name": l2["name"] if l2 else None,
                "entity2_id_type": l2["type"] if l2 else None, "entity2_link": l2["link_score"] if l2 else 0,
                "evidence": ev, "section": sec, "section_class": chunk["section_class"],
                "chunk_idx": chunk["chunk_idx"], "ev_offset": ev_span[0] if ev_span else None,
                "pmid": paper["pmid"], "pmcid": paper.get("pmcid"), "edat": paper.get("edat"), "dp": paper.get("dp"),
                "journal": paper.get("journal"), "model": meta.get("model"), "prompt_sha": PROMPT_SHA,
                "llm_id": meta.get("id"),
            })
        self._inc("triples_kept", len(out))
        return out

    def run(self, jobs: List[Tuple[dict, dict]], workers: int = 32, out_path: Optional[Path] = None,
            progress_every: int = 500) -> List[dict]:
        results = []
        t0 = time.time()
        fh = open(out_path, "a") if out_path else None
        with ThreadPoolExecutor(workers) as ex:
            futs = [ex.submit(self.extract, c, p) for c, p in jobs]
            for i, f in enumerate(as_completed(futs), 1):
                try:
                    tr = f.result()
                except Exception as e:
                    if getattr(self.llm, "frozen", False):
                        if fh:
                            fh.close()
                        raise
                    self._inc("exception")
                    self._inc(f"exception_{type(e).__name__}")
                    continue
                results.extend(tr)
                if fh:
                    for t in tr:
                        fh.write(json.dumps(t) + "\n")
                if i % progress_every == 0:
                    el = time.time() - t0
                    print(f"[extract] {i}/{len(jobs)} chunks, {len(results)} triples, {el / 60:.1f} min, "
                          f"usage={self.llm.usage}", flush=True)
        if fh:
            fh.close()
        return results
