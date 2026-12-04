import json
import math
import re
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

TRIVIAL_MODIFIERS = {"gene", "genes", "protein", "proteins", "expression", "level", "levels", "mrna", "mutation",
                     "mutations", "variant", "variants", "deficiency", "activity", "signaling", "signalling",
                     "pathway", "receptor", "polymorphism", "polymorphisms", "allele", "concentration",
                     "concentrations", "treatment", "therapy", "administration", "patients", "patient", "human",
                     "serum", "plasma", "total", "the", "of", "in", "a", "an"}
MODEL_ORGANISMS = {"Taxon:9606", "Taxon:10090", "Taxon:10116", "Taxon:7227", "Taxon:6239", "Taxon:7955",
                   "Taxon:4932", "Taxon:559292", "Taxon:9544", "Taxon:9541", "Taxon:9823", "Taxon:9615"}
EVALUABLE_PREFIXES = ("Gene:", "MeSH:", "rs", "Taxon:")


def is_evaluable(key: str) -> bool:
    return key.startswith(EVALUABLE_PREFIXES) and key not in MODEL_ORGANISMS


def norm_string(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r"\s*\([^()]{1,20}\)\s*$", "", s) or s
    s = re.sub(r"[\"'`“”‘’()\[\]{}]", "", s)
    s = re.sub(r"\s+", " ", s)
    words = s.split(" ")
    last = words[-1]
    if len(last) > 4 and last.endswith("s") and not last.endswith(("ss", "us", "is", "ics", "sis")):
        words[-1] = last[:-1]
    return " ".join(words)


def human_gene(key: str, orth: Dict[int, int]) -> str:
    if key.startswith("Gene:"):
        try:
            g = int(key.split(":", 1)[1])
        except ValueError:
            return key
        return f"Gene:{orth.get(g, g)}"
    return key


@dataclass
class Edge:
    pmids: Set[int] = field(default_factory=set)
    front_pmids: Set[int] = field(default_factory=set)
    body_pmids: Set[int] = field(default_factory=set)
    relations: Counter = field(default_factory=Counter)
    evidence: List[dict] = field(default_factory=list)
    layer: str = "LIT"
    s2t_weight: float = 0.0
    first_edat: Optional[str] = None

    @property
    def support(self) -> int:
        return len(self.pmids)


class KG:
    def __init__(self):
        self.edges: Dict[Tuple[str, str], Edge] = {}
        self.adj: Dict[str, Set[str]] = defaultdict(set)
        self.names: Dict[str, Counter] = defaultdict(Counter)
        self.types: Dict[str, Counter] = defaultdict(Counter)
        self.node_pmids: Dict[str, Set[int]] = defaultdict(set)
        self.stats = Counter()

    def _edge(self, a: str, b: str) -> Edge:
        k = (a, b) if a < b else (b, a)
        e = self.edges.get(k)
        if e is None:
            e = self.edges[k] = Edge()
            self.adj[a].add(b)
            self.adj[b].add(a)
        return e

    def add_triple(self, t: dict, k1: str, k2: str):
        if k1 == k2:
            self.stats["self_loop"] += 1
            return
        if t.get("negated"):
            self.stats["negated_skipped"] += 1
            return
        e = self._edge(k1, k2)
        pmid = t["pmid"]
        e.pmids.add(pmid)
        (e.front_pmids if t["section_class"] == "front" else e.body_pmids).add(pmid)
        e.relations[t["relation"]] += 1
        if len(e.evidence) < 6 and not any(x["pmid"] == pmid for x in e.evidence):
            e.evidence.append({"pmid": pmid, "section": t["section"], "text": t["evidence"],
                               "e1": t["entity1"], "rel": t["relation"], "e2": t["entity2"], "edat": t.get("edat")})
        if t.get("edat") and (e.first_edat is None or t["edat"] < e.first_edat):
            e.first_edat = t["edat"]
        for k, n, ty in ((k1, t["entity1"], t["entity1_type"]), (k2, t["entity2"], t["entity2_type"])):
            self.names[k][n] += 1
            self.types[k][ty] += 1
            self.node_pmids[k].add(pmid)
        self.stats["triples_added"] += 1

    def add_s2t(self, a: str, b: str, layer: str, weight: float, note: str, a_name=None, b_name=None,
                a_type=None, b_type=None):
        e = self._edge(a, b)
        if e.layer == "LIT" and e.support:
            e.layer = "LIT+" + layer
        elif not e.support:
            e.layer = layer
        e.s2t_weight = max(e.s2t_weight, weight)
        if len(e.evidence) < 6:
            e.evidence.append({"pmid": None, "section": "S2T", "text": note})
        for k, n, ty in ((a, a_name, a_type), (b, b_name, b_type)):
            if n:
                self.names[k][n] += 1
            if ty:
                self.types[k][ty] += 1
        self.stats[f"s2t_edges_{layer}"] += 1

    def name(self, k: str) -> str:
        c = self.names.get(k)
        return c.most_common(1)[0][0] if c else k

    def type(self, k: str) -> str:
        if k.startswith("Gene:"):
            return "gene/protein"
        if k.startswith("rs"):
            return "variant"
        if k.startswith("Taxon:"):
            return "organism/microbe"
        c = self.types.get(k)
        return c.most_common(1)[0][0] if c else "other"

    def weight(self, a: str, b: str) -> float:
        e = self.edges[(a, b) if a < b else (b, a)]
        return max(math.log1p(e.support), e.s2t_weight)

    def has_edge(self, a: str, b: str) -> bool:
        return ((a, b) if a < b else (b, a)) in self.edges

    def edge(self, a: str, b: str) -> Edge:
        return self.edges[(a, b) if a < b else (b, a)]

    def degree(self, k: str) -> int:
        return len(self.adj.get(k, ()))

    def to_json(self) -> dict:
        return {"nodes": [{"key": k, "name": self.name(k), "type": self.type(k), "degree": self.degree(k),
                           "n_pmids": len(self.node_pmids.get(k, ()))} for k in self.adj],
                "edges": [{"a": a, "b": b, "layer": e.layer, "support": e.support, "front": len(e.front_pmids),
                           "body": len(e.body_pmids), "relations": dict(e.relations), "s2t_weight": e.s2t_weight,
                           "first_edat": e.first_edat, "pmids": sorted(e.pmids), "evidence": e.evidence}
                          for (a, b), e in self.edges.items()]}


class EntityResolver:

    def __init__(self, orth: Dict[int, int]):
        self.orth = orth
        self.mention_votes: Dict[str, Counter] = defaultdict(Counter)
        self.mention_map: Dict[str, str] = {}
        self.stats = Counter()

    def learn(self, chunks: Iterable[dict]):
        for c in chunks:
            for e in c.get("entities", []):
                t = (e.get("text") or "").strip().lower()
                if len(t) >= 3:
                    self.mention_votes[norm_string(t)][human_gene(e["id"], self.orth)] += 1
            for e in c.get("entities", []):
                n = (e.get("name") or "").strip().lower()
                if len(n) >= 3:
                    self.mention_votes[norm_string(n)][human_gene(e["id"], self.orth)] += 1

    def freeze(self, min_share: float = 0.6):
        for m, votes in self.mention_votes.items():
            k, n = votes.most_common(1)[0]
            if n / sum(votes.values()) >= min_share:
                self.mention_map[m] = k

    def resolve(self, name: str, linked_id: Optional[str], link_score: float) -> str:
        if linked_id and link_score >= 3:
            self.stats["id_exact"] += 1
            return human_gene(linked_id, self.orth)
        ns = norm_string(name)
        if ns in self.mention_map:
            self.stats["id_corpus_dictionary"] += 1
            return self.mention_map[ns]
        if linked_id and link_score >= 2:
            rest = set(re.findall(r"[a-z0-9]+", ns))
            mention_words = set()
            for m, k in ((m, k) for m, k in self.mention_map.items() if k == linked_id):
                mention_words |= set(re.findall(r"[a-z0-9]+", m))
            extra = rest - mention_words - TRIVIAL_MODIFIERS
            if not extra or len(extra) <= 1 and len(" ".join(extra)) <= 3:
                self.stats["id_partial_trivial"] += 1
                return human_gene(linked_id, self.orth)
        self.stats["string"] += 1
        return "T:" + ns


def build_kg(triples: List[dict], resolver: EntityResolver, sections: Optional[Set[str]] = None,
             remap: Optional[Dict[str, str]] = None) -> KG:
    kg = KG()
    remap = remap or {}
    for t in triples:
        if sections and t["section_class"] not in sections:
            continue
        k1 = resolver.resolve(t["entity1"], t.get("entity1_id"), t.get("entity1_link", 0))
        k2 = resolver.resolve(t["entity2"], t.get("entity2_id"), t.get("entity2_link", 0))
        kg.add_triple(t, remap.get(k1, k1), remap.get(k2, k2))
    return kg


C_TYPES_DEFAULT = ("gene/protein", "chemical/drug", "disease/phenotype", "organism/microbe", "metabolite")


@dataclass
class Graph:
    adj: Dict[str, Dict[str, float]]
    layer: Dict[Tuple[str, str], str]
    ntype: Dict[str, str]
    name: Dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_kg(cls, kg: KG) -> "Graph":
        adj: Dict[str, Dict[str, float]] = defaultdict(dict)
        lay = {}
        for (a, b), e in kg.edges.items():
            w = kg.weight(a, b)
            if w <= 0:
                continue
            adj[a][b] = w
            adj[b][a] = w
            lay[(a, b)] = e.layer
        nodes = list(adj)
        return cls(dict(adj), lay, {k: kg.type(k) for k in nodes}, {k: kg.name(k) for k in nodes})

    def edge_layer(self, a: str, b: str) -> str:
        return self.layer.get((a, b) if a < b else (b, a), "")

    def deg(self, k: str) -> int:
        return len(self.adj.get(k, ()))

def node_class(key: str, ntype: str) -> str:
    if key.startswith("Gene:"):
        return "gene/protein"
    if key.startswith("rs"):
        return "variant"
    if key.startswith("Taxon:"):
        return "organism/microbe"
    if key.startswith("MeSH:"):
        if ntype in ("disease/phenotype",):
            return "disease/phenotype"
        if ntype in ("chemical/drug", "metabolite"):
            return ntype
        return "chemical/drug" if key[5:6] == "C" else ntype
    return ntype


def hub_stoplist(kg: KG, n_papers: int, frac: float = 0.05, curated: Iterable[str] = ()) -> Set[str]:
    hubs = {k for k, p in kg.node_pmids.items() if len(p) > frac * n_papers}
    return hubs | set(curated) | MODEL_ORGANISMS


def score_h2(g: Graph, anchors: List[str], stop: Set[str], c_types=C_TYPES_DEFAULT, keep_paths: int = 3,
             exclude_pairs: Optional[Set[Tuple[str, str]]] = None, not_b: Iterable[str] = ()) -> List[dict]:
    stop_b = set(stop) | set(not_b)
    out = []
    seen_pairs = set()
    for a in anchors:
        if a not in g.adj:
            continue
        acc: Dict[str, float] = defaultdict(float)
        paths: Dict[str, List[Tuple[float, str]]] = defaultdict(list)
        na = g.adj[a]
        for b, wab in na.items():
            if b in stop_b:
                continue
            db = g.deg(b)
            if db < 2:
                continue
            norm = math.log(1 + db)
            for c, wbc in g.adj[b].items():
                if c == a or c in na or c in stop or not is_evaluable(c):
                    continue
                s = wab * wbc / norm
                acc[c] += s
                paths[c].append((s, b))
        for c, s in acc.items():
            cc = node_class(c, g.ntype.get(c, "other"))
            if c_types and cc not in c_types:
                continue
            pair = (min(a, c), max(a, c))
            if pair in seen_pairs or (exclude_pairs and pair in exclude_pairs):
                continue
            seen_pairs.add(pair)
            top = sorted(paths[c], reverse=True)[:keep_paths]
            out.append({"a": a, "c": c, "score": s, "n_paths": len(paths[c]),
                        "via": [b for _, b in top], "via_scores": [round(x, 4) for x, _ in top],
                        "a_class": node_class(a, g.ntype.get(a, "other")), "c_class": cc,
                        "a_deg": g.deg(a), "c_deg": g.deg(c)})
    out.sort(key=lambda r: (-r["score"], r["a"], r["c"]))
    return out


def h2_subtype(g: Graph, cand: dict, bridge_nodes: Set[str]) -> str:
    b = cand["via"][0]
    l1, l2 = g.edge_layer(cand["a"], b), g.edge_layer(b, cand["c"])
    if b in bridge_nodes or cand["c"] in bridge_nodes:
        return "H2-bridge"
    lit1, lit2 = "LIT" in l1.split("+"), "LIT" in l2.split("+")
    if lit1 and lit2:
        return "H2-lit"
    return "H2-mixed"


def anchors_for(kg: KG, layers: Optional[dict], dnode: str, n_lit_genes: int = 30) -> List[str]:
    anchors = [dnode]
    if layers:
        anchors += [g for g in layers["G1"] if g not in anchors]
    lit = [(kg.edge(dnode, n).support, n) for n in kg.adj.get(dnode, ()) if n.startswith("Gene:")]
    for _, n in sorted(lit, reverse=True)[:n_lit_genes]:
        if n not in anchors:
            anchors.append(n)
    return anchors



def _pairkey(a, c):
    return (a, c) if a < c else (c, a)


def type_mix(cands: List[dict]) -> Counter:
    return Counter((c["a_class"], c["c_class"]) for c in cands)


def b1_random_pairs(g: Graph, ref: List[dict], n: int, seed: int, stop: Set[str]) -> List[dict]:
    rng = random.Random(seed)
    by_class: Dict[str, List[str]] = defaultdict(list)
    for k in sorted(g.adj):
        if is_evaluable(k) and k not in stop:
            by_class[node_class(k, g.ntype.get(k, "other"))].append(k)
    mix = type_mix(ref)
    total = sum(mix.values()) or 1
    out, seen = [], set()
    for (ca, cc), m in sorted(mix.items()):
        want = round(n * m / total)
        A, C = by_class.get(ca, []), by_class.get(cc, [])
        tries = 0
        while want > 0 and A and C and tries < want * 200:
            tries += 1
            a, c = rng.choice(A), rng.choice(C)
            pk = _pairkey(a, c)
            if a == c or pk in seen or c in g.adj[a]:
                continue
            seen.add(pk)
            out.append({"a": a, "c": c, "score": 0.0, "a_class": ca, "c_class": cc, "arm": "B1"})
            want -= 1
    rng.shuffle(out)
    return out[:n]


def b2_random_paths(g: Graph, anchors: List[str], n: int, seed: int, stop: Set[str], c_types,
                    not_b: Iterable[str] = ()) -> List[dict]:
    rng = random.Random(seed)
    anchors = [a for a in anchors if a in g.adj]
    out, seen = [], set()
    tries = 0
    while len(out) < n and tries < n * 500 and anchors:
        tries += 1
        a = rng.choice(anchors)
        bs = [b for b in g.adj[a] if b not in stop and b not in not_b]
        if not bs:
            continue
        b = rng.choice(sorted(bs))
        cs = [c for c in g.adj[b] if c != a and c not in g.adj[a] and c not in stop and is_evaluable(c)]
        if not cs:
            continue
        c = rng.choice(sorted(cs))
        cc = node_class(c, g.ntype.get(c, "other"))
        if c_types and cc not in c_types:
            continue
        pk = _pairkey(a, c)
        if pk in seen:
            continue
        seen.add(pk)
        out.append({"a": a, "c": c, "score": 0.0, "via": [b], "a_class": node_class(a, g.ntype.get(a, "other")),
                    "c_class": cc, "arm": "B2"})
    return out


def b3_degree_matched(g: Graph, ref: List[dict], seed: int, stop: Set[str]) -> List[dict]:
    rng = random.Random(seed)
    bins: Dict[Tuple[str, int], List[str]] = defaultdict(list)
    for k in sorted(g.adj):
        if is_evaluable(k) and k not in stop:
            bins[(node_class(k, g.ntype.get(k, "other")), int(math.log2(1 + g.deg(k))))].append(k)
    out, seen = [], set()
    for r in ref:
        ka = (r["a_class"], int(math.log2(1 + g.deg(r["a"]))))
        kc = (r["c_class"], int(math.log2(1 + g.deg(r["c"]))))
        A, C = bins.get(ka, []), bins.get(kc, [])
        for _ in range(200):
            if not A or not C:
                break
            a, c = rng.choice(A), rng.choice(C)
            pk = _pairkey(a, c)
            if a != c and pk not in seen and c not in g.adj[a]:
                seen.add(pk)
                out.append({"a": a, "c": c, "score": 0.0, "a_class": r["a_class"], "c_class": r["c_class"],
                            "arm": "B3", "matched_to": [r["a"], r["c"]]})
                break
    return out


def graph_state(kg: KG) -> dict:
    return {"names": dict(kg.names), "types": dict(kg.types), "stats": dict(kg.stats),
            "adj": {k: list(v) for k, v in kg.adj.items()},
            "node_pmids": {k: sorted(v) for k, v in kg.node_pmids.items()},
            "edges": [{"a": a, "b": b, **{k: sorted(v) if isinstance(v, set) else v
                        for k, v in vars(e).items()}} for (a, b), e in kg.edges.items()]}


def load_graph_state(data: dict) -> KG:
    kg = KG()
    kg.names.update({k: Counter(v) for k, v in data["names"].items()})
    kg.types.update({k: Counter(v) for k, v in data["types"].items()})
    kg.stats.update(data["stats"])
    kg.adj.update({k: set(v) for k, v in data["adj"].items()})
    kg.node_pmids.update({k: set(v) for k, v in data["node_pmids"].items()})
    for row in data["edges"]:
        fields = {k: v for k, v in row.items() if k not in ("a", "b")}
        for k in ("pmids", "front_pmids", "body_pmids"):
            fields[k] = set(fields[k])
        fields["relations"] = Counter(fields["relations"])
        kg.edges[row["a"], row["b"]] = Edge(**fields)
    return kg
