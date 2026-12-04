import csv
import gzip
import json
import math
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests
import torch
from experiment.core.settings import data_dir


HUB_CODES = {"MedGen:CN517202", "MedGen:CN169374"}
MODEL_PARAMS = dict(num_a=548627, num_b=16014, embedding_dim=256, hidden_dim=512, num_hidden_layers=2,
                    dropout_rate=0.1, activation="ReLU")


def code_variants(code: str) -> List[str]:
    c = code.strip()
    if c.startswith("MESH:"):
        c = "MeSH:" + c[5:]
    out = [c]
    for a, b in ((":", "_"), ("_", ":")):
        if a in c:
            p, rest = c.split(a, 1)
            out.append(p + b + rest)
    return out


def canonical_code(code: str) -> str:
    return code_variants(code)[0].replace(":", "_", 1)


def normalize_code(code: str) -> str:
    return code_variants(code)[0]


class S2T:
    def __init__(self, csv_path: str, ckpt_path: str, device: Optional[str] = None, seed: int = 101):
        from Snp2TraitNet.models.stttm import Snp2TraitTwoTowerModel
        t_start = time.time()
        df = pd.read_csv(csv_path, usecols=["SNP", "TRAIT"])
        self.snp_vocab = sorted(df["SNP"].unique())
        self.trait_vocab = sorted(df["TRAIT"].unique())
        self.snp2id = {a: i for i, a in enumerate(self.snp_vocab)}
        self.trait2id = {b: i for i, b in enumerate(self.trait_vocab)}
        df = df.drop_duplicates()
        self.codes_by_canon: Dict[str, List[str]] = {}
        for t in self.trait_vocab:
            self.codes_by_canon.setdefault(canonical_code(str(t)), []).append(t)
        self.known_by_trait = df.groupby("TRAIT")["SNP"].apply(set).to_dict()
        self.known_by_snp = df.groupby("SNP")["TRAIT"].apply(set).to_dict()
        self.n_rows_dedup = len(df)
        self.device = device or ("mps" if torch.backends.mps.is_available() else
                                 "cuda" if torch.cuda.is_available() else "cpu")
        self.model = Snp2TraitTwoTowerModel(**MODEL_PARAMS)
        sd = torch.load(ckpt_path, map_location="cpu", weights_only=False)["state_dict"]
        self.model.load_state_dict({k[len("model."):]: v for k, v in sd.items() if k.startswith("model.")})
        self.model.eval().to(self.device)
        g = np.random.default_rng(seed)
        valid_traits = [self.trait2id[t] for t in self.trait_vocab if t not in HUB_CODES]
        self.ref_traits = torch.tensor(sorted(g.choice(valid_traits, 512, replace=False)), device=self.device)
        self.ref_snps = torch.tensor(sorted(g.choice(len(self.snp_vocab), 2048, replace=False)), device=self.device)
        self._trait_base = None
        self.load_s = time.time() - t_start

    @torch.no_grad()
    def _logits(self, a: torch.Tensor, b: torch.Tensor, bs: int = 1 << 18) -> torch.Tensor:
        out = []
        for i in range(0, len(a), bs):
            out.append(self.model(a[i:i + bs], b[i:i + bs]).float())
        return torch.cat(out) if out else torch.empty(0, device=self.device)

    @torch.no_grad()
    def snp_baseline(self, snp_ids: torch.Tensor) -> torch.Tensor:
        n, m = len(snp_ids), len(self.ref_traits)
        a = snp_ids.repeat_interleave(m)
        b = self.ref_traits.repeat(n)
        return self._logits(a, b).view(n, m).mean(1)

    @torch.no_grad()
    def trait_baseline(self) -> torch.Tensor:
        if self._trait_base is None:
            nt, m = len(self.trait_vocab), len(self.ref_snps)
            vals = []
            step = 256
            for s in range(0, nt, step):
                tids = torch.arange(s, min(s + step, nt), device=self.device)
                a = self.ref_snps.repeat(len(tids))
                b = tids.repeat_interleave(m)
                vals.append(self._logits(a, b).view(len(tids), m).mean(1))
            self._trait_base = torch.cat(vals)
        return self._trait_base

    def resolve(self, code: str) -> List[str]:
        return self.codes_by_canon.get(canonical_code(code), [])

    def known_snps(self, codes: Iterable[str]) -> Dict[str, List[str]]:
        out = {}
        for c in codes:
            s = set()
            for v in self.resolve(c):
                s |= self.known_by_trait.get(v, set())
            out[c] = sorted(s)
        return out

    @torch.no_grad()
    def predict_snps(self, code: str, k: int = 200, score: str = "lift", pool: int = 5000,
                     exclude_known: bool = True) -> List[dict]:
        vs = self.resolve(code)
        if not vs:
            raise KeyError(f"trait code not in Snp2TraitNet vocabulary: {code}")
        code = max(vs, key=lambda v: len(self.known_by_trait.get(v, ())))
        tid = self.trait2id[code]
        n = len(self.snp_vocab)
        a = torch.arange(n, device=self.device)
        logit = self._logits(a, torch.full((n,), tid, device=self.device))
        known = {self.snp2id[s] for v in vs for s in self.known_by_trait.get(v, set())}
        top = torch.topk(logit, min(pool + len(known), n)).indices
        cand = torch.tensor([i for i in top.tolist() if not (exclude_known and i in known)][:pool], device=self.device)
        cl = logit[cand]
        base = self.snp_baseline(cand)
        lift = cl - base
        key = lift if score == "lift" else cl
        order = torch.argsort(key, descending=True)[:k]
        out = []
        for r, j in enumerate(order.tolist(), 1):
            i = cand[j].item()
            out.append({"snp": self.snp_vocab[i], "trait": code, "logit": round(cl[j].item(), 4),
                        "prob": round(torch.sigmoid(cl[j]).item(), 5), "lift": round(lift[j].item(), 4),
                        "rank": r, "is_known": i in known})
        return out

    @torch.no_grad()
    def predict_traits(self, snp: str, k: int = 10, exclude: Iterable[str] = (), score: str = "lift") -> List[dict]:
        sid = self.snp2id[snp]
        nt = len(self.trait_vocab)
        b = torch.arange(nt, device=self.device)
        logit = self._logits(torch.full((nt,), sid, device=self.device), b)
        lift = logit - self.trait_baseline()
        key = (lift if score == "lift" else logit).clone()
        excl = set(HUB_CODES) | {v for e in exclude for v in self.resolve(e)}
        for e in excl:
            if e in self.trait2id:
                key[self.trait2id[e]] = -1e9
        known = self.known_by_snp.get(snp, set())
        order = torch.topk(key, k).indices.tolist()
        return [{"snp": snp, "trait": self.trait_vocab[i], "logit": round(logit[i].item(), 4),
                 "prob": round(torch.sigmoid(logit[i]).item(), 5), "lift": round(lift[i].item(), 4), "rank": r,
                 "is_known": self.trait_vocab[i] in known} for r, i in enumerate(order, 1)]

def readthrough_gene_ids(path: Path) -> set:
    out = set()
    with gzip.open(path, "rt") as f:
        hdr = next(f).lstrip("#").rstrip("\n").split("\t")
        gi, di = hdr.index("GeneID"), hdr.index("description")
        for line in f:
            x = line.rstrip("\n").split("\t")
            if "readthrough" in x[di].lower():
                out.add(x[gi])
    return out


def snp_positions(rsids: List[str], client, batch: int = 200) -> Dict[str, dict]:
    out = {}
    ids = [r[2:] for r in rsids if r.startswith("rs") and r[2:].isdigit()]
    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
    for i in range(0, len(ids), batch):
        j = client.get_json(url, data={"db": "snp", "id": ",".join(ids[i:i + batch]), "retmode": "json"})
        res = (j or {}).get("result", {})
        for u in res.get("uids", []):
            d = res[u]
            cp = (d.get("chrpos") or "").split(":")
            out[f"rs{u}"] = {"chrom": cp[0] if len(cp) == 2 else None,
                             "pos": int(cp[1]) if len(cp) == 2 and cp[1].isdigit() else None,
                             "dbsnp_genes": [(g.get("gene_id"), g.get("name")) for g in d.get("genes", [])],
                             "fxn": d.get("fxn_class")}
    return out


class GeneLocator:

    def __init__(self, path: str, biotypes=("protein_coding",), exclude_ids: Iterable[str] = (),
                 exclude_symbol_regex: Optional[str] = r"^LOC\d+$"):
        df = pd.read_csv(path, sep="\t", dtype={"chrom": str, "gene_id": str})
        df = df[df.biotype.isin(biotypes)]
        n0 = len(df)
        ex = {str(x) for x in exclude_ids}
        df = df[~df.gene_id.isin(ex)]
        if exclude_symbol_regex:
            df = df[~df.symbol.str.match(exclude_symbol_regex)]
        self.n_excluded = n0 - len(df)
        self.by_chrom = {c: g.sort_values("start").reset_index(drop=True) for c, g in df.groupby("chrom")}

    def locate(self, chrom: str, pos: int, window: int = 50_000) -> dict:
        g = self.by_chrom.get(str(chrom))
        if g is None or pos is None:
            return {"overlap": [], "nearest": None}
        ov = g[(g.start <= pos) & (g.end >= pos)]
        if len(ov):
            return {"overlap": [(f"Gene:{r.gene_id}", r.symbol) for r in ov.itertuples()], "nearest": None}
        near = g[(g.end >= pos - window) & (g.start <= pos + window)]
        if not len(near):
            return {"overlap": [], "nearest": None}
        d = np.minimum((near.start - pos).abs(), (near.end - pos).abs())
        r = near.loc[d.idxmin()]
        return {"overlap": [], "nearest": (f"Gene:{r.gene_id}", r.symbol, int(d.min()))}


def map_snps_to_genes(rsids: List[str], client, locator: GeneLocator, window: int = 50_000) -> Dict[str, dict]:
    pos = snp_positions(rsids, client)
    out = {}
    for rs in rsids:
        p = pos.get(rs)
        if not p or p["pos"] is None:
            out[rs] = {"genes": [], "method": "no_position"}
            continue
        loc = locator.locate(p["chrom"], p["pos"], window)
        if loc["overlap"]:
            out[rs] = {"genes": loc["overlap"], "method": "overlap"}
        elif loc["nearest"]:
            out[rs] = {"genes": [loc["nearest"][:2]], "method": "nearest", "distance": loc["nearest"][2]}
        else:
            out[rs] = {"genes": [], "method": "none_within_window"}
        out[rs].update({"chrom": p["chrom"], "pos": p["pos"]})
    return out


def trait_mesh(code: str, label: Optional[str], client) -> Tuple[Optional[str], str]:
    code = normalize_code(code)
    if code.startswith(("MeSH:", "MeSH_")):
        return code.split(code[4], 1)[1], "given"
    pref = code.split("_", 1)[0].split(":", 1)[0].lower()
    if pref in ("mondo", "efo", "hp", "orphanet", "go", "doid"):
        obo = code.replace("_", ":", 1)
        j = client.get_json(f"https://www.ebi.ac.uk/ols4/api/ontologies/{'ordo' if pref == 'orphanet' else pref}/terms",
                            {"obo_id": obo}, allow_404=True)
        terms = ((j or {}).get("_embedded") or {}).get("terms") or []
        for t in terms:
            refs = [x.get("id") for x in (t.get("obo_xref") or []) if (x.get("database") or "").upper() in ("MESH", "MSH")]
            refs += [r.split(":", 1)[1] for r in (t.get("annotation") or {}).get("database_cross_reference", [])
                     if r.upper().startswith(("MESH:", "MSH:"))]
            refs = [r for r in refs if r and re.match(r"^[CD]\d+$", r)]
            if refs:
                return sorted(refs, key=lambda r: (not r.startswith("D"), r))[0], "ols_xref"
    if label:
        j = client.get_json("https://id.nlm.nih.gov/mesh/lookup/descriptor", {"label": label, "match": "exact"})
        if j:
            return j[0]["resource"].rsplit("/", 1)[1], "mesh_exact_label"
    return None, "none"


def trait_label(code: str, client=None) -> Optional[str]:
    code = normalize_code(code)
    if code.startswith("MedGen_") or code.startswith("MeSH_") or code.startswith("OMIM_"):
        code = code.replace("_", ":", 1)
    if code.startswith("MedGen:"):
        url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
        p = {"db": "medgen", "term": code.split(":")[1] + "[CUI]", "retmode": "json"}
        j = client.get_json(url, p) if client else requests.get(url, params=p, timeout=60).json()
        ids = j.get("esearchresult", {}).get("idlist", [])
        if not ids:
            return None
        u = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
        p2 = {"db": "medgen", "id": ids[0], "retmode": "json"}
        j2 = client.get_json(u, p2) if client else requests.get(u, params=p2, timeout=60).json()
        return j2.get("result", {}).get(ids[0], {}).get("title")
    if code.startswith("MeSH:"):
        u = f"https://id.nlm.nih.gov/mesh/lookup/label?resource={code.split(':')[1]}"
        j = client.get_json(u) if client else requests.get(u, timeout=60).json()
        return j[0] if j else None
    if code.startswith(("HP_", "HP:")):
        u = f"https://ontology.jax.org/api/hp/terms/{code.replace('_', ':', 1)}"
        j = client.get_json(u, allow_404=True) if client else requests.get(u, timeout=60).json()
        if j and j.get("name"):
            return j["name"]
    sf = code.replace(":", "_")
    url = "https://www.ebi.ac.uk/ols4/api/search"
    p = {"q": sf, "queryFields": "short_form", "exact": "true", "fieldList": "label,short_form"}
    j = client.get_json(url, p) if client else requests.get(url, params=p, timeout=60).json()
    docs = j.get("response", {}).get("docs", [])
    if docs:
        return docs[0]["label"]
    u = "https://www.ebi.ac.uk/ols4/api/terms"
    p = {"obo_id": sf.replace("_", ":", 1)}
    j = client.get_json(u, p, allow_404=True) if client else requests.get(u, params=p, timeout=60).json()
    terms = ((j or {}).get("_embedded") or {}).get("terms") or []
    return re.sub(r"^obsolete[_ ]", "", terms[0]["label"]) if terms else None


def is_measurement_trait(label: Optional[str]) -> bool:
    if not label:
        return False
    l = label.lower()
    return any(w in l for w in ("measurement", "level", "amount", "concentration", "quantification", "count",
                                "ratio", "volume", "thickness"))


class TraitInfo:

    def __init__(self, client, path: Path = None):
        path = Path(path) if path is not None else data_dir() / "s2t_trait_labels.tsv"
        self.client = client
        self.labels: Dict[str, str] = {}
        if path.exists():
            with open(path) as f:
                for r in csv.DictReader(f, delimiter="\t"):
                    if r["label"]:
                        self.labels[r["code"]] = r["label"]
        self.mesh_cache: Dict[str, tuple] = {}

    def label(self, code: str) -> Optional[str]:
        if code not in self.labels:
            self.labels[code] = trait_label(code, self.client) or ""
        if not self.labels[code]:
            m = re.match(r"^([A-Za-z]+):(\1_\w+)$", code)
            if m:
                self.labels[code] = self.label(m.group(2)) or ""
        return self.labels[code] or None

    def mesh(self, code: str) -> tuple:
        if code not in self.mesh_cache:
            self.mesh_cache[code] = trait_mesh(code, self.label(code), self.client)
        return self.mesh_cache[code]

    def node(self, code: str, overrides: Dict[str, str], remap: Optional[Dict[str, str]] = None) -> str:
        if code in overrides:
            return overrides[code]
        m, _ = self.mesh(code)
        k = f"MeSH:{m}" if m and m.startswith("D") else f"S2T:{code}"
        return (remap or {}).get(k, k)


def _sig(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def build_layers(s2t: S2T, client, locator: GeneLocator, cfg: dict) -> dict:
    seeds: List[str] = cfg["seeds"]
    dnode: str = cfg["disease_node"]
    overrides = {c: dnode for c in seeds}
    remap = {a: dnode for a in cfg.get("disease_aliases", [])}
    info = TraitInfo(client)
    stats = Counter()

    known = set()
    for c in seeds:
        ks = s2t.known_snps([c])[c]
        stats[f"known_snps_{c}"] = len(ks)
        known |= set(ks)
    pred: Dict[str, dict] = {}
    for c in seeds:
        for p in s2t.predict_snps(c, k=cfg.get("k_pred", 200)):
            if p["snp"] in known:
                continue
            if p["snp"] not in pred or p["lift"] > pred[p["snp"]]["lift"]:
                pred[p["snp"]] = p
    stats["known_snps"] = len(known)
    stats["pred_snps"] = len(pred)
    lifts = np.array([p["lift"] for p in pred.values()]) if pred else np.zeros(1)
    mu, sd = float(lifts.mean()), float(lifts.std() or 1.0)

    snp_map = map_snps_to_genes(sorted(known | set(pred)), client, locator)
    stats.update({f"snp_gene_{k}": v for k, v in Counter(m["method"] for m in snp_map.values()).items()})

    edges = []
    dlabel = cfg.get("disease_label", dnode)
    for rs in sorted(known):
        edges.append((rs, dnode, "S2T-known", 1.0, f"{rs} is a known Snp2TraitNet SNP for {dlabel}", rs, dlabel,
                      "variant", "disease/phenotype"))
    for rs, p in sorted(pred.items()):
        w = _sig((p["lift"] - mu) / sd)
        edges.append((rs, dnode, "S2T-pred", w, f"Snp2TraitNet predicts {rs} for {dlabel} "
                      f"(lift {p['lift']:.2f}, p {p['prob']:.3f}, rank {p['rank']})", rs, dlabel, "variant",
                      "disease/phenotype"))

    gene_known: Dict[str, set] = defaultdict(set)
    gene_pred: Dict[str, list] = defaultdict(list)
    gene_sym: Dict[str, str] = {}

    def add_snp_gene(rs):
        m = snp_map.get(rs, {})
        for gk, sym in m.get("genes", []):
            gene_sym[gk] = sym
            w = 1.0 if m["method"] == "overlap" else 0.7
            note = f"{rs} lies in {sym}" if m["method"] == "overlap" else f"{rs} is {m.get('distance')} bp from {sym}"
            edges.append((rs, gk, "SNP-gene", w, note, rs, sym, "variant", "gene/protein"))
            yield gk

    for rs in sorted(known):
        for gk in add_snp_gene(rs):
            gene_known[gk].add(rs)
    for rs in sorted(pred):
        for gk in add_snp_gene(rs):
            gene_pred[gk].append(pred[rs]["lift"])

    genes = set(gene_known) | set(gene_pred)
    score = {g: len(gene_known.get(g, ())) + sum(max(0.0, (l - mu) / sd) for l in gene_pred.get(g, [])) for g in genes}
    ranked = sorted(genes, key=lambda g: (-score[g], g))
    g1 = ranked[: cfg.get("g1_size", 30)]
    stats["genes_known"] = len(gene_known)
    stats["genes_pred"] = len(gene_pred)
    stats["genes_pred_only"] = len(set(gene_pred) - set(gene_known))

    exp_genes = g1[: cfg.get("expand_genes", 20)]
    exp_snps = sorted({rs for g in exp_genes for rs in gene_known.get(g, set())} |
                      {rs for rs, p in pred.items() if any(gk in exp_genes for gk, _ in snp_map.get(rs, {}).get("genes", []))})
    stats["expansion_snps"] = len(exp_snps)
    excl = set(seeds) | HUB_CODES
    agg: Dict[str, float] = defaultdict(float)
    hits: Dict[str, int] = Counter()
    excluded_measure = set()
    per_snp = cfg.get("traits_per_snp", 10)
    for rs in exp_snps:
        if rs not in s2t.snp2id:
            continue
        n = 0
        for t in s2t.predict_traits(rs, k=per_snp + 10, exclude=excl):
            code = t["trait"]
            if is_measurement_trait(info.label(code)):
                excluded_measure.add(code)
                continue
            if info.node(code, overrides, remap) == dnode:
                continue
            agg[code] += t["lift"]
            hits[code] += 1
            n += 1
            if n >= per_snp:
                break
    stats["related_candidates"] = len(agg)
    stats["excluded_measurement_traits"] = len(excluded_measure)
    groups: Dict[object, List[str]] = defaultdict(list)
    for code in agg:
        ks = frozenset(s2t.known_snps([code])[code])
        groups[ks or (info.label(code) or code).lower()].append(code)
    by_label: Dict[str, object] = {}
    for key in list(groups):
        lab = (info.label(groups[key][0]) or groups[key][0]).lower()
        if lab in by_label and by_label[lab] in groups and by_label[lab] != key:
            groups[by_label[lab]] += groups.pop(key)
        else:
            by_label[lab] = key
    stats["related_candidates_distinct"] = len(groups)
    ranked_groups = sorted(groups.values(), key=lambda cs: (-sum(hits[c] for c in cs), -sum(agg[c] for c in cs),
                                                            min(cs)))[: cfg.get("n_related", 5)]
    related, merged_agg, merged_hits, members = [], {}, {}, {}
    for codes in ranked_groups:
        rep = max(codes, key=lambda c: (str(info.mesh(c)[0] or "").startswith("D"), len(s2t.known_snps([c])[c]),
                                        bool(info.label(c)), c))
        related.append(rep)
        merged_agg[rep] = sum(agg[c] for c in codes)
        merged_hits[rep] = sum(hits[c] for c in codes)
        members[rep] = sorted(codes)
    agg, hits = merged_agg, merged_hits
    related_info = []
    g2 = set()
    for code in related:
        tnode = info.node(code, overrides, remap)
        lab = info.label(code) or code
        ks = sorted(s2t.known_snps([code])[code])
        pr = [p for p in s2t.predict_snps(code, k=cfg.get("k_pred_related", 50)) if p["snp"] not in ks]
        m = map_snps_to_genes(sorted(set(ks) | {p["snp"] for p in pr}), client, locator)
        snp_map.update(m)
        for rs in ks:
            edges.append((rs, tnode, "S2T-known", 1.0, f"{rs} is a known Snp2TraitNet SNP for {lab}", rs, lab,
                          "variant", "disease/phenotype"))
        tl = np.array([p["lift"] for p in pr]) if pr else np.zeros(1)
        tmu, tsd = float(tl.mean()), float(tl.std() or 1.0)
        for p in pr:
            edges.append((p["snp"], tnode, "S2T-pred", _sig((p["lift"] - tmu) / tsd),
                          f"Snp2TraitNet predicts {p['snp']} for {lab} (lift {p['lift']:.2f}, rank {p['rank']})",
                          p["snp"], lab, "variant", "disease/phenotype"))
        tg = set()
        for rs in set(ks) | {p["snp"] for p in pr}:
            tg |= set(add_snp_gene(rs))
        g2 |= tg
        related_info.append({"code": code, "label": lab, "node": tnode, "mesh_method": info.mesh(code)[1],
                             "merged_codes": members[code],
                             "n_hits": hits[code], "sum_lift": round(agg[code], 3), "known_snps": len(ks),
                             "pred_snps": len(pr), "genes": len(tg)})

    best = {}
    for e in edges:
        k = (e[0], e[1], e[2])
        if k not in best or e[3] > best[k][3]:
            best[k] = e
    edges = list(best.values())
    stats.update({f"edges_{k}": v for k, v in Counter(e[2] for e in edges).items()})
    return {
        "known_snps": sorted(known),
        "pred_snps": [pred[s] for s in sorted(pred, key=lambda s: pred[s]["rank"])],
        "snp_genes": snp_map,
        "genes": [{"key": g, "symbol": gene_sym.get(g), "score": round(score[g], 3),
                   "n_known_snps": len(gene_known.get(g, ())), "n_pred_snps": len(gene_pred.get(g, [])),
                   "pred_only": g not in gene_known} for g in ranked],
        "G1": g1, "G2": sorted(g2), "related_traits": related_info, "edges": edges, "stats": dict(stats),
        "lift_norm": {"mu": mu, "sd": sd},
    }


def add_to_kg(kg, layers: dict, include=("S2T-known", "S2T-pred", "SNP-gene")):
    for a, b, layer, w, note, an, bn, at, bt in layers["edges"]:
        if layer in include:
            kg.add_s2t(a, b, layer, w, note, an, bn, at, bt)
