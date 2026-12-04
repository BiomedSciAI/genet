import gzip
import json
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import duckdb
import pandas as pd

import numpy as np
from experiment.core.settings import data_dir


class T0Index:
    def __init__(self, t0, p0, late, early):
        self.t0, self.p0 = t0, p0
        self.late = np.array(sorted(late), dtype=np.int64)
        self.early = np.array(sorted(early), dtype=np.int64)

    @classmethod
    def load(cls, path):
        d = json.loads(Path(path).read_text())
        return cls(d["t0"], d["p0"], d["late"], d["early"])

def _alliance_ids(paths: Iterable[Path]) -> Dict[str, int]:
    m: Dict[str, int] = {}
    for p in paths:
        with gzip.open(p, "rt") as f:
            hdr = next(f).lstrip("#").rstrip("\n").split("\t")
            gi, xi = hdr.index("GeneID"), hdr.index("dbXrefs")
            for line in f:
                x = line.rstrip("\n").split("\t")
                for ref in x[xi].split("|"):
                    if ref.startswith("AllianceGenome:"):
                        m.setdefault(ref[len("AllianceGenome:"):], int(x[gi]))
    return m


def build_alliance_map(out: Path = None) -> Path:
    data = data_dir() / "ncbi"
    out = Path(out) if out is not None else data / "orthologs_alliance_human.tsv"
    ids = _alliance_ids([data / "Homo_sapiens.gene_info.gz", *sorted((data / "gene_info_species").glob("*.gene_info.gz"))])
    out.parent.mkdir(parents=True, exist_ok=True)
    best: Dict[int, tuple] = {}
    n_cand: Dict[int, set] = {}
    with gzip.open(data / "ORTHOLOGY-ALLIANCE_COMBINED.tsv.gz", "rt") as f:
        hdr = None
        for line in f:
            if line.startswith("#"):
                continue
            x = line.rstrip("\n").split("\t")
            if hdr is None:
                hdr = {k: i for i, k in enumerate(x)}
                continue
            if x[hdr["Gene2SpeciesTaxonID"]] != "NCBITaxon:9606" or x[hdr["Gene1SpeciesTaxonID"]] == "NCBITaxon:9606":
                continue
            o, h = ids.get(x[hdr["Gene1ID"]]), ids.get(x[hdr["Gene2ID"]])
            if o is None or h is None:
                continue
            key = (x[hdr["IsBestScore"]] == "Yes", x[hdr["IsBestRevScore"]] == "Yes", int(x[hdr["AlgorithmsMatch"]]), -h)
            n_cand.setdefault(o, set()).add(h)
            if o not in best or key > best[o][0]:
                best[o] = (key, h, x[hdr["Gene1Symbol"]], x[hdr["Gene2Symbol"]], x[hdr["Gene1SpeciesTaxonID"]])
    rows = [{"other_geneid": o, "human_geneid": h, "other_symbol": s1, "human_symbol": s2, "taxon": t.split(":")[-1],
             "is_best": k[0], "is_best_rev": k[1], "algorithms_match": k[2], "n_human_candidates": len(n_cand[o])}
            for o, (k, h, s1, s2, t) in sorted(best.items())]
    pd.DataFrame(rows).to_csv(out, sep="\t", index=False)
    return out


@lru_cache(maxsize=2)
def load_orthologs(path: Path = None, alliance: bool = True) -> Dict[int, int]:
    path = Path(path) if path is not None else data_dir() / "ncbi/gene_orthologs_human.tsv.gz"
    m: Dict[int, int] = {}
    with gzip.open(path, "rt") as f:
        next(f)
        for line in f:
            tax, gid, _, otax, ogid = line.rstrip("\n").split("\t")[:5]
            if tax == "9606":
                m.setdefault(int(ogid), int(gid))
            elif otax == "9606":
                m.setdefault(int(gid), int(ogid))
    if alliance:
        alliance_map = data_dir() / "ncbi/orthologs_alliance_human.tsv"
        if not alliance_map.exists():
            build_alliance_map()
        a = pd.read_csv(alliance_map, sep="\t", usecols=["other_geneid", "human_geneid"])
        for o, h in zip(a.other_geneid, a.human_geneid):
            m.setdefault(int(o), int(h))
    return m


@lru_cache(maxsize=1)
def human_gene_vocab(path: Path = None) -> Dict[str, set]:
    path = Path(path) if path is not None else data_dir() / "ncbi/Homo_sapiens.gene_info.gz"
    import re
    human, ph = set(), set()
    with gzip.open(path, "rt") as f:
        hdr = next(f).lstrip("#").rstrip("\n").split("\t")
        gi, si, di = hdr.index("GeneID"), hdr.index("Symbol"), hdr.index("description")
        for line in f:
            x = line.rstrip("\n").split("\t")
            k = f"Gene:{x[gi]}"
            human.add(k)
            if re.fullmatch(r"LOC\d+", x[si]) or "readthrough" in x[di].lower():
                ph.add(k)
    return {"human": human, "placeholder": ph}


def _ckey_sql(typ: str, cid: str) -> str:
    return f"""
    CASE
      WHEN {typ} = 'Gene' THEN 'Gene:' || split_part({cid}, ';', 1)
      WHEN {typ} IN ('Disease', 'Chemical') AND {cid} LIKE 'MESH:%' THEN 'MeSH:' || split_part(substr({cid}, 6), ';', 1)
      WHEN {typ} = 'Species' THEN 'Taxon:' || split_part({cid}, ';', 1)
      WHEN {typ} = 'CellLine' THEN 'CellLine:' || split_part({cid}, ';', 1)
      WHEN {cid} LIKE '%RS#:%' THEN 'rs' || regexp_extract({cid}, 'RS#:(\\d+)', 1)
      WHEN {cid} ~ '^rs\\d+$' THEN {cid}
      ELSE NULL END"""


class PubTatorIndex:
    def __init__(self, root: Path = None, t0: T0Index = None, temp: Path = None):
        root = Path(root) if root is not None else data_dir() / "pubtator3"
        self.root = root
        self.t0 = t0
        if t0 is None:
            raise ValueError("A T0Index is required to classify pre- and post-cutoff records.")
        self.root.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect()
        self.con.execute("PRAGMA threads=12")
        self.con.execute("SET memory_limit='24GB'")
        temp = Path(temp) if temp is not None else root / "duckdb_tmp"
        temp.mkdir(parents=True, exist_ok=True)
        self.con.execute("SET temp_directory = ?", [str(temp)])

    def _prep(self):
        orth = load_orthologs()
        odf = pd.DataFrame({"other": [f"Gene:{k}" for k in orth], "human": [f"Gene:{v}" for v in orth.values()]})
        self.con.register("orth_df", odf)
        self.con.execute("CREATE OR REPLACE TEMP TABLE orth AS SELECT * FROM orth_df")
        self.con.register("late_df", pd.DataFrame({"pmid": self.t0.late}))
        self.con.register("early_df", pd.DataFrame({"pmid": self.t0.early}))
        self.con.execute("CREATE OR REPLACE TEMP TABLE late AS SELECT pmid::BIGINT pmid FROM late_df")
        self.con.execute("CREATE OR REPLACE TEMP TABLE early AS SELECT pmid::BIGINT pmid FROM early_df")

    def ensure_built(self):
        if not (self.root / "relations.parquet").exists():
            self.build_relations()
        if not (self.root / "concepts.parquet").exists():
            self.build_concepts()

    def _pre_sql(self, col: str = "pmid") -> str:
        return (f"(CASE WHEN {col} IN (SELECT pmid FROM early) THEN 0 WHEN {col} > {self.t0.p0} THEN 2 "
                f"WHEN {col} IN (SELECT pmid FROM late) THEN 1 ELSE 0 END)::TINYINT")

    def build_relations(self, src: Path = None):
        src = src or self.root / "relation2pubtator3.gz"
        out = self.root / "relations.parquet"
        self._prep()
        self.con.execute(f"""
        COPY (
          WITH raw AS (
            SELECT column0::BIGINT pmid, column1 rtype,
                   {_ckey_sql("split_part(column2,'|',1)", "substr(column2, strpos(column2,'|')+1)")} k1,
                   {_ckey_sql("split_part(column3,'|',1)", "substr(column3, strpos(column3,'|')+1)")} k2
            FROM read_csv('{src}', delim='\t', header=false, quote='', escape='', ignore_errors=true,
                          columns={{'column0':'VARCHAR','column1':'VARCHAR','column2':'VARCHAR','column3':'VARCHAR'}})),
          m AS (
            SELECT pmid, rtype, coalesce(o1.human, k1) k1, coalesce(o2.human, k2) k2
            FROM raw LEFT JOIN orth o1 ON raw.k1 = o1.other LEFT JOIN orth o2 ON raw.k2 = o2.other
            WHERE k1 IS NOT NULL AND k2 IS NOT NULL)
          SELECT DISTINCT least(k1,k2) a, greatest(k1,k2) b, rtype, pmid, {self._pre_sql()} period
          FROM m WHERE k1 <> k2 ORDER BY a, b
        ) TO '{out}' (FORMAT parquet, ROW_GROUP_SIZE 200000)""")
        return out

    def build_concepts(self, src: Path = None):
        src = src or self.root / "bioconcepts2pubtator3.gz"
        out = self.root / "concepts.parquet"
        self._prep()
        self.con.execute(f"""
        COPY (
          WITH raw AS (
            SELECT column0::BIGINT pmid, {_ckey_sql('column1', 'column2')} k
            FROM read_csv('{src}', delim='\t', header=false, quote='', escape='', ignore_errors=true,
                          columns={{'column0':'VARCHAR','column1':'VARCHAR','column2':'VARCHAR',
                                    'column3':'VARCHAR','column4':'VARCHAR'}}))
          SELECT DISTINCT coalesce(o.human, raw.k) ckey, pmid, {self._pre_sql()} period
          FROM raw LEFT JOIN orth o ON raw.k = o.other
          WHERE raw.k IS NOT NULL AND raw.k NOT IN ('Gene:', 'MeSH:', 'rs', 'Taxon:', 'CellLine:')
          ORDER BY ckey
        ) TO '{out}' (FORMAT parquet, ROW_GROUP_SIZE 500000)""")
        return out

    @property
    def rel(self):
        return f"'{self.root / 'relations.parquet'}'"

    @property
    def conc(self):
        return f"'{self.root / 'concepts.parquet'}'"

    def pair_stats(self, pairs: List[Tuple[str, str]], cooc: bool = True, max_docs: int = 400_000) -> pd.DataFrame:
        self.ensure_built()
        p = pd.DataFrame([(min(a, b), max(a, b)) for a, b in pairs], columns=["a", "b"]).drop_duplicates()
        self.con.register("qp", p)
        rel = self.con.execute(f"""
            SELECT r.a, r.b,
                   count(DISTINCT pmid) FILTER (WHERE period < 2) rel_pre,
                   count(DISTINCT pmid) FILTER (WHERE period = 2) rel_post,
                   min(pmid) FILTER (WHERE period = 2) rel_first_post_pmid,
                   string_agg(DISTINCT rtype, ',') rel_types
            FROM {self.rel} r JOIN qp ON r.a = qp.a AND r.b = qp.b GROUP BY 1, 2""").df()
        out = p.merge(rel, on=["a", "b"], how="left")
        for c in ("rel_pre", "rel_post"):
            out[c] = out[c].fillna(0).astype(int)
        if cooc:
            keys = pd.DataFrame({"ckey": sorted(set(p.a) | set(p.b))})
            self.con.register("qk", keys)
            self.con.execute(f"""CREATE OR REPLACE TEMP TABLE qc AS
                SELECT c.ckey, c.pmid, c.period FROM {self.conc} c JOIN qk USING (ckey)""")
            big = set(self.con.execute(
                f"SELECT ckey FROM qc GROUP BY 1 HAVING count(*) > {max_docs}").df().ckey)
            co = self.con.execute("""
                SELECT qp.a, qp.b,
                       count(*) FILTER (WHERE x.period < 2) co_pre,
                       count(*) FILTER (WHERE x.period = 2) co_post,
                       min(x.pmid) FILTER (WHERE x.period = 2) co_first_post_pmid
                FROM qp JOIN qc x ON x.ckey = qp.a JOIN qc y ON y.ckey = qp.b AND y.pmid = x.pmid
                GROUP BY 1, 2""").df()
            out = out.merge(co, on=["a", "b"], how="left")
            for c in ("co_pre", "co_post"):
                out[c] = out[c].fillna(0).astype(int)
            out["cooc_checked"] = ~(out.a.isin(big) | out.b.isin(big))
            docs = self.con.execute("SELECT ckey, count(*) FILTER (WHERE period < 2) n_pre FROM qc GROUP BY 1").df()
            dmap = dict(zip(docs.ckey, docs.n_pre))
            out["a_docs_pre"] = out.a.map(dmap).fillna(0).astype(int)
            out["b_docs_pre"] = out.b.map(dmap).fillna(0).astype(int)
        return out

def in_vocab(keys: pd.Series, docs_pre: pd.Series) -> pd.Series:
    v = human_gene_vocab()
    g = keys.str.startswith("Gene:")
    human = keys.isin(v["human"]) & ~keys.isin(v["placeholder"])
    return (docs_pre.fillna(0) > 0) & (~g | human)



def pair_stats_aliased(pt: PubTatorIndex, pairs: List[tuple], aliases: Optional[Dict[str, List[str]]] = None,
                       ) -> pd.DataFrame:
    aliases = aliases or {}
    rows = []
    for a, b in pairs:
        for x in [a] + aliases.get(a, []):
            for y in [b] + aliases.get(b, []):
                if x != y:
                    rows.append((min(a, b), max(a, b), min(x, y), max(x, y)))
    m = pd.DataFrame(rows, columns=["pa", "pb", "a", "b"]).drop_duplicates()
    st = pt.pair_stats(list(zip(m.a, m.b)), cooc=True)
    docs = dict(zip(st.a, st.a_docs_pre)) | dict(zip(st.b, st.b_docs_pre))
    m = m.merge(st, on=["a", "b"], how="left")
    g = m.groupby(["pa", "pb"])
    out = g.agg(rel_pre=("rel_pre", "sum"), rel_post=("rel_post", "sum"), co_pre=("co_pre", "sum"),
                co_post=("co_post", "sum"), rel_first_post_pmid=("rel_first_post_pmid", "min"),
                co_first_post_pmid=("co_first_post_pmid", "min"), cooc_checked=("cooc_checked", "all"),
                rel_types=("rel_types", lambda s: ",".join(sorted({t for v in s.dropna() for t in v.split(",")}))))
    out = out.reset_index()
    nd = lambda k: max(docs.get(x, 0) for x in [k] + aliases.get(k, []))
    out["a_docs_pre"] = [nd(k) for k in out.pa]
    out["b_docs_pre"] = [nd(k) for k in out.pb]
    return out


def annotate(cands: List[dict], pt: PubTatorIndex,
             aliases: Optional[Dict[str, List[str]]] = None) -> pd.DataFrame:
    if not cands:
        return pd.DataFrame()
    df = pd.DataFrame(cands).reset_index(drop=True)
    df["rank"] = np.arange(1, len(df) + 1)
    df["pa"] = [min(a, c) for a, c in zip(df.a, df.c)]
    df["pb"] = [max(a, c) for a, c in zip(df.a, df.c)]
    st = pair_stats_aliased(pt, list(zip(df.pa, df.pb)), aliases)
    df = df.merge(st, on=["pa", "pb"], how="left")
    for c in ("rel_pre", "rel_post", "co_pre", "co_post", "a_docs_pre", "b_docs_pre"):
        df[c] = df[c].fillna(0).astype(int)
    df["cooc_checked"] = df.cooc_checked.astype("boolean").fillna(False).astype(bool)
    df["in_vocab"] = (in_vocab(df.pa, df.a_docs_pre) & in_vocab(df.pb, df.b_docs_pre)).to_numpy()
    df["eligible"] = df.in_vocab & (df.rel_pre == 0)
    df["redisc_strict"] = df.eligible & (df.rel_post >= 1)
    return df.drop(columns=["pa", "pb"]).sort_values("rank").reset_index(drop=True)


def select(df, k=100):
    required = {"a", "c", "rank", "rel_pre", "in_vocab", "redisc_strict"}
    if not required <= set(df):
        raise ValueError(f"Missing columns: {sorted(required - set(df))}")
    for column in ("in_vocab", "redisc_strict"):
        if not df[column].isin([True, False]).all():
            raise ValueError(f"Invalid boolean column: {column}")
    mask = (df.rel_pre == 0) & df.in_vocab.eq(True)
    if "novelty" in df:
        mask &= df.novelty.eq("untested")
    out = df[mask].sort_values("rank").head(k).copy()
    if len(out) != k:
        raise ValueError(f"Only {len(out)} eligible pairs; expected {k}")
    pairs = [tuple(sorted((a, c))) for a, c in zip(out.a, out.c)]
    if len(set(pairs)) != len(pairs):
        raise ValueError("Duplicate shortlisted pair")
    out["position"] = np.arange(1, len(out) + 1)
    columns = [c for c in ("a", "c", "rank", "position", "score", "rel_pre", "rel_post", "co_pre",
                           "cooc_checked", "in_vocab", "redisc_strict", "rel_first_post_pmid") if c in out]
    return out[columns]
