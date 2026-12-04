import argparse
import datetime as dt
import hashlib
import importlib.metadata
import json
import platform
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pandas as pd
import yaml

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiment.core.judging import prepare, validate_answer, write_json
from experiment.core.privacy import public_config, public_artifacts, resource_key, fingerprint, replay_config

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
METHODS = ["GENET-H2", "B1", "B2", "B3"]
DISEASES = ["pd", "ad", "ibd"]


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def hashes(paths, base=None):
    files = []
    for p in paths:
        p = Path(p)
        files.extend(sorted(x for x in p.rglob("*") if x.is_file()) if p.is_dir() else [p])
    return {str(p.relative_to(base)) if base else resource_key(p): file_hash(p) for p in files}


def bind(path, identity):
    if path.exists():
        if json.loads(path.read_text())["identity"] != identity:
            raise ValueError(f"Changed inputs; use a new directory: {path.parent}")
    else:
        if path.parent.exists() and any(p.name != path.name + ".tmp" for p in path.parent.iterdir()):
            raise ValueError(f"Unrecognized output directory: {path.parent}")
        write_json(path, {"identity": identity, "created": dt.datetime.now(dt.timezone.utc).isoformat()})


def merge(base, override):
    result = dict(base)
    for key, value in override.items():
        result[key] = merge(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else value
    return result


def read_yaml(path):
    try:
        value = yaml.safe_load(Path(path).read_text()) or {}
    except yaml.YAMLError:
        raise ValueError("Invalid YAML configuration (contents omitted for privacy)") from None
    if not isinstance(value, dict):
        raise ValueError("Expected a YAML mapping")
    return value


def load_config(path, override=None):
    cfg = merge(read_yaml(path), override or {})
    if cfg["methods"] != METHODS or list(cfg["diseases"]) != DISEASES or cfg["headline_k"] != 100:
        raise ValueError("Expected PD, AD, IBD and the four paper methods at k=100")
    if cfg["judges"] != ["autotrust", "pplx"]:
        raise ValueError("Expected AutoTrust then pplx")
    if set(cfg["extractor"]) - {"model", "base_url", "api_key", "max_tokens", "max_triples", "workers"}:
        raise ValueError("Unknown extractor setting; credentials belong in extractor.api_key in the private YAML")
    from urllib.parse import urlsplit
    endpoint = urlsplit(cfg["extractor"]["base_url"])
    if endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
        raise ValueError("Extractor endpoint must be an HTTP(S) URL without embedded credentials, query, or fragment")
    return cfg


def artifacts(path, override=None):
    values = merge(read_yaml(path), override or {})
    paths = ("data_dir", "source_runs", "source_ratings", "s2t_csv", "s2t_checkpoint", "judge_models_dir", "judge_python",
             "autotrust_model_dir", "pplx_model_dir")
    for key in paths:
        if key in values:
            p = Path(values[key])
            if "~" in str(p) or "$" in str(p):
                raise ValueError("Use repository-relative or explicit artifact paths, not shell expansion")
            values[key] = p if p.is_absolute() else ROOT / p
    return values


def disease_config(cfg, disease):
    return {**{k: v for k, v in cfg.items() if k != "diseases"}, **cfg["diseases"][disease]}


def configure(a):
    from experiment.core import settings
    settings.configure(a)


class Names:
    def __init__(self, path):
        nodes = json.loads(path.read_text())["nodes"]
        self.nodes = {n["key"]: n for n in nodes}

    def name(self, key):
        return self.nodes[key]["name"]

    def type(self, key):
        if key.startswith("Gene:"):
            return "gene/protein"
        if key.startswith("rs"):
            return "variant"
        if key.startswith("Taxon:"):
            return "organism/microbe"
        return self.nodes[key]["type"]


def import_answers(destination, source):
    from experiment.core.judging import RUBRIC

    keys = json.loads((destination / "question_key.json").read_text())
    texts = {i["item_id"]: i["text"] for i in json.loads((destination / "items_blinded.json").read_text())}
    original_items = {i["item_id"]: i for i in json.loads((source / "items_blinded.json").read_text())}
    original_keys = json.loads((source / "question_key.json").read_text())
    manifest = json.loads((source / "manifest.json").read_text())
    if manifest["rubrics"]["pair_plausibility"] != RUBRIC:
        raise ValueError("Archived rubric mismatch")
    for iid, key in keys.items():
        if iid not in original_items or original_items[iid]["text"] != texts[iid] or original_keys[iid] != key:
            raise ValueError(f"No matching archived question: {iid}")
    current = json.loads((destination / "manifest.json").read_text())
    for name in ("autotrust", "pplx"):
        path = source / f"results_{name}.json"
        original = json.loads(path.read_text())
        if original["meta"]["input_hash"] != manifest["input_hash"]:
            raise ValueError("Archived answers do not match inputs")
        answers = {iid: original["results"][iid] for iid in keys}
        for answer in answers.values():
            validate_answer(answer)
        meta = {k: original["meta"][k] for k in ("judge", "version")}
        meta["model_sha256"] = fingerprint(original["meta"].get("model_name"))
        meta.update({"input_hash": current["input_hash"], "source_input_hash": manifest["input_hash"],
                     "source_sha256": file_hash(path), "schedule": "archived answers"})
        write_json(destination / f"results_{name}.json", {"results": answers, "meta": meta})


def replay_disease(cfg, a, disease, result):
    run, ratings = a["source_runs"] / disease, a["source_ratings"] / disease
    archived = json.loads((ratings / "manifest.json").read_text())
    tables, sources = {}, {}
    for method in METHODS:
        relative = f"validation/{method}.tsv"
        path = run / relative
        if file_hash(path) != archived["inputs"][relative]:
            raise ValueError(f"Archived input hash mismatch: {path}")
        tables[method] = pd.read_csv(path, sep="\t", low_memory=False)
        sources[relative] = file_hash(path)
    for relative in ("kg/kg_main.json", "report/report.json"):
        path = run / relative
        sources[relative] = file_hash(path)
        if sources[relative] != archived["inputs"][relative]:
            raise ValueError(f"Archived input hash mismatch: {path}")
    destination = result / disease / "evaluation"
    prepare(tables, Names(run / "kg/kg_main.json"), cfg, destination)
    members = json.loads((destination / "memberships.json").read_text())
    original_members = [r for r in json.loads((ratings / "memberships.json").read_text())
                        if r["method"] in METHODS and r["position"] <= 100]
    order = lambda r: (r["method"], r["position"])
    if sorted(members, key=order) != sorted(original_members, key=order):
        raise ValueError(f"Archived shortlist mismatch: {disease}")
    import_answers(destination, ratings)
    report = json.loads((run / "report/report.json").read_text())
    pairs = json.loads((destination / "pair_key.json").read_text())
    for method in METHODS:
        hits = sum(pairs[r["pair_id"]]["redisc_strict"] for r in members if r["method"] == method)
        expected = report["M1_M5"]["per_arm"][method]["redisc_strict"]
        if hits != expected["hits@100"] or expected["n@100"] != 100:
            raise ValueError(f"Archived report mismatch: {disease}/{method}")
    write_json(result / disease / "manifest.json", {"mode": "replay", "sources": sources,
               "source_judging_manifest_sha256": file_hash(ratings / "manifest.json")})


def backup_cache(source, target):
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    with sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True) as src:
        with sqlite3.connect(temporary) as dst:
            src.backup(dst)
    temporary.replace(target)


def stage(out, name, inputs, outputs, action):
    identity = hashes(inputs)
    status = out / f"stage_{name}.json"
    if status.exists():
        saved = json.loads(status.read_text())
        if saved["inputs"] != identity or saved["outputs"] != hashes(outputs, out):
            raise ValueError(f"Changed stage: {out.name}/{name}")
        return
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    action()
    write_json(status, {"stage": name, "started": started,
               "finished": dt.datetime.now(dt.timezone.utc).isoformat(),
               "inputs": identity, "outputs": hashes(outputs, out)})
    print(f"{out.name}: {name}", flush=True)


class Run:
    def __init__(self, cfg, a, out, mode):
        self.cfg, self.a, self.out, self.mode = cfg, a, out, mode
        code = hashes([HERE / "run.py", *sorted((HERE / "core").glob("*.py"))], HERE)
        bind(out / "manifest.json", {"config": public_config(cfg), "mode": mode, "code": code,
              "artifacts": public_artifacts(a)})
        self.client = None

    def stage(self, name, inputs, outputs, action):
        stage(self.out, name, inputs, outputs, action)

    def http(self):
        from experiment.core.literature import HttpClient

        if self.client is None:
            cache = self.out / "cache/http.sqlite"
            source = self.a["data_dir"] / "cache/http.sqlite"
            if source.exists():
                backup_cache(source, cache)
            self.client = HttpClient(cache, frozen=self.mode == "frozen", **self.a.get("ncbi", {}))
        return self.client

    def close(self):
        if self.client is not None:
            self.client.close()

    def literature(self):
        from experiment.core.literature import retrieve_corpus, FullTextFetcher, ChunkExtractor, LLMClient

        directory = self.out / "inputs"
        source = self.a["source_runs"] / self.cfg["disease"].lower()
        papers, fulltext, triples = directory / "papers.jsonl", directory / "fulltext", directory / "triples.jsonl"
        def corpus():
            directory.mkdir(parents=True, exist_ok=True)
            if self.mode == "frozen":
                shutil.copy2(source / "corpus/papers.jsonl", papers)
            else:
                retrieve_corpus(self.http(), self.cfg["mesh_heading"], self.cfg["years"], directory,
                                self.cfg["t0"], self.cfg["corpus_field"])
        self.stage("corpus", [source / "corpus/papers.jsonl"] if self.mode == "frozen" else [], [papers], corpus)
        def fetch():
            if self.mode == "frozen":
                shutil.copytree(source / "fulltext", fulltext, dirs_exist_ok=True)
            else:
                FullTextFetcher(self.http(), fulltext, workers=8).process(self.papers())
        self.stage("fulltext", [papers, source / "fulltext"] if self.mode == "frozen" else [papers], [fulltext], fetch)
        def extract():
            if self.mode == "frozen":
                shutil.copy2(source / "extract/triples.jsonl", triples)
                return
            x = self.cfg["extractor"]
            cache = self.out / "cache/llm.sqlite"
            llm = LLMClient(x["model"], x["base_url"], x.get("api_key"), cache, x["max_tokens"])
            extractor = ChunkExtractor(llm, x["max_triples"])
            ids = {self.cfg["disease_node"], *self.cfg["disease_aliases"]}
            jobs = [(chunk, paper) for chunk, paper in self.chunks() if extractor.eligible(chunk, ids)]
            temporary = triples.with_suffix(".tmp")
            temporary.write_text("")
            try:
                extractor.run(jobs, workers=x["workers"], out_path=temporary)
                temporary.replace(triples)
                write_json(directory / "extraction.json", {"model_sha256": fingerprint(x["model"]), "usage": llm.usage,
                           "counts": extractor.counts})
            finally:
                llm.session.close()
                llm.cache.close()
        dependencies = [papers, fulltext] + ([source / "extract/triples.jsonl"] if self.mode == "frozen" else [])
        outputs = [triples] + ([directory / "extraction.json"] if self.mode == "fresh" else [])
        self.stage("extract", dependencies, outputs, extract)

    def papers(self):
        return [json.loads(line) for line in (self.out / "inputs/papers.jsonl").read_text().splitlines() if line.strip()]

    def chunks(self):
        for paper in self.papers():
            path = self.out / "inputs/fulltext" / f"{paper['pmid']}.json"
            if path.exists():
                full = json.loads(path.read_text())
                paper = {**paper, "pmcid": full["pmcid"], "license": full["meta"].get("license")}
                for chunk in full["chunks"]:
                    yield chunk, paper

    def genetics(self):
        from experiment.core.genetics import S2T, GeneLocator, build_layers, MODEL_PARAMS, readthrough_gene_ids

        output = self.out / "genetics/layers.json"
        def infer():
            s2t = S2T(str(self.a["s2t_csv"]), str(self.a["s2t_checkpoint"]), seed=self.cfg["seed"])
            genes = self.a["data_dir"] / "ncbi/human_genes_grch38.tsv"
            locator = GeneLocator(str(genes), exclude_ids=readthrough_gene_ids(
                self.a["data_dir"] / "ncbi/Homo_sapiens.gene_info.gz"))
            settings = {**self.cfg["s2t"], **{k: self.cfg[k] for k in
                        ("seeds", "disease_node", "disease_label", "disease_aliases")}}
            write_json(output, build_layers(s2t, self.http(), locator, settings))
            write_json(output.with_name("provenance.json"), {"device": s2t.device, "seed": self.cfg["seed"],
                       "model_params": MODEL_PARAMS, "ref_traits": s2t.ref_traits.tolist(),
                       "ref_snps": s2t.ref_snps.tolist(), "genes_excluded": locator.n_excluded})
        inputs = [self.a["s2t_csv"], self.a["s2t_checkpoint"], self.a["data_dir"] / "ncbi/human_genes_grch38.tsv",
                  self.a["data_dir"] / "ncbi/Homo_sapiens.gene_info.gz", self.a["data_dir"] / "s2t_trait_labels.tsv",
                  ROOT / "snp2traitnet/Snp2TraitNet/models/stttm.py"]
        cache = self.a["data_dir"] / "cache/http.sqlite"
        if cache.exists():
            inputs.append(cache)
        self.stage("s2t", inputs, [output, output.with_name("provenance.json")], infer)

    def graph(self):
        from experiment.core.candidates import EntityResolver, build_kg, graph_state
        from experiment.core.genetics import add_to_kg
        from experiment.core.rediscovery import load_orthologs

        output = self.out / "candidates/graph_state.json"
        def build():
            resolver = EntityResolver(load_orthologs())
            resolver.learn(chunk for chunk, paper in self.chunks())
            resolver.freeze()
            triples = [json.loads(line) for line in (self.out / "inputs/triples.jsonl").read_text().splitlines()]
            remap = {a: self.cfg["disease_node"] for a in self.cfg["disease_aliases"]}
            kg = build_kg(triples, resolver, remap=remap)
            add_to_kg(kg, json.loads((self.out / "genetics/layers.json").read_text()))
            write_json(output, graph_state(kg))
            write_json(self.out / "candidates/graph.json", kg.to_json())
        self.stage("graph", [self.out / "inputs", self.out / "genetics/layers.json",
                   self.a["data_dir"] / "ncbi/gene_orthologs_human.tsv.gz",
                   self.a["data_dir"] / "ncbi/orthologs_alliance_human.tsv"],
                   [output, self.out / "candidates/graph.json"], build)

    def candidates(self):
        from experiment.core.candidates import (load_graph_state, Graph, hub_stoplist, anchors_for, score_h2,
            h2_subtype, b1_random_pairs, b2_random_paths, b3_degree_matched)

        outputs = [self.out / "candidates" / f"{method}.json" for method in METHODS]
        def generate():
            kg = load_graph_state(json.loads((self.out / "candidates/graph_state.json").read_text()))
            layers = json.loads((self.out / "genetics/layers.json").read_text())
            triples = [json.loads(line) for line in (self.out / "inputs/triples.jsonl").read_text().splitlines()]
            h = self.cfg["hypotheses"]
            disease = self.cfg["disease_node"]
            stop = hub_stoplist(kg, len({t["pmid"] for t in triples}) or 1, h["hub_frac"]) - {disease}
            graph = Graph.from_kg(kg)
            anchors = anchors_for(kg, layers, disease, h["n_lit_genes"])
            bridge = {r["node"] for r in layers["related_traits"]} | set(layers["G2"])
            h2 = score_h2(graph, anchors, stop, tuple(h["c_types"]), not_b={disease})
            for candidate in h2:
                candidate.update({"type": h2_subtype(graph, candidate, bridge), "arm": "GENET-H2"})
            ref = h2[:h["top_per_type"]]
            seed = self.cfg["seed"]
            arms = {"GENET-H2": ref, "B1": b1_random_pairs(graph, ref, len(ref), seed, stop),
                    "B2": b2_random_paths(graph, anchors, len(ref), seed, stop, tuple(h["c_types"]), {disease}),
                    "B3": b3_degree_matched(graph, ref, seed, stop)}
            for method, output in zip(METHODS, outputs):
                write_json(output, arms[method])
        self.stage("candidates", [self.out / "candidates/graph_state.json", self.out / "genetics/layers.json",
                   self.out / "inputs/triples.jsonl"], outputs, generate)

    def rediscovery(self):
        from experiment.core.rediscovery import T0Index, PubTatorIndex, annotate

        outputs = [self.out / "candidates" / f"{method}.tsv" for method in METHODS]
        data = self.a["data_dir"]
        cutoff = data / f"t0_index_{self.cfg['t0']}.json"
        def evaluate():
            index = PubTatorIndex(data / "pubtator3", T0Index.load(cutoff), self.out / "cache/duckdb")
            try:
                for method, output in zip(METHODS, outputs):
                    candidates = json.loads((self.out / "candidates" / f"{method}.json").read_text())
                    table = annotate(candidates, index, aliases={self.cfg["disease_node"]: self.cfg["disease_aliases"]})
                    table.to_csv(output, sep="\t", index=False)
            finally:
                index.con.close()
        self.stage("rediscovery", [self.out / "candidates" / f"{m}.json" for m in METHODS] +
                   [cutoff, data / "pubtator3/relations.parquet", data / "pubtator3/concepts.parquet"], outputs, evaluate)

    def judge(self, source):
        output = self.out / "evaluation"
        inputs = [self.out / "candidates" / f"{m}.tsv" for m in METHODS] + [self.out / "candidates/graph.json"]
        preparation = [output / name for name in ("selected_pairs.tsv", "memberships.json", "pair_key.json",
                       "question_key.json", "items_blinded.json", "rubric.json", "manifest.json")]
        self.stage("questions", inputs, preparation, lambda: prepare(
            {m: pd.read_csv(self.out / "candidates" / f"{m}.tsv", sep="\t", low_memory=False) for m in METHODS},
            Names(self.out / "candidates/graph.json"), self.cfg, output))
        if source == "saved":
            directory = self.a["source_ratings"] / self.cfg["disease"].lower()
            self.stage("judge", preparation + [directory / name for name in
                       ("manifest.json", "question_key.json", "items_blinded.json", "results_autotrust.json", "results_pplx.json")],
                       [output / f"results_{j}.json" for j in self.cfg["judges"]],
                       lambda: import_answers(output, directory))
        else:
            return preparation


def preflight(cfg, a, mode, judge_source):
    paths = []
    if mode != "replay":
        data = a["data_dir"]
        paths += [a["s2t_csv"], a["s2t_checkpoint"], data / "s2t_trait_labels.tsv",
                  ROOT / "snp2traitnet/Snp2TraitNet/models/stttm.py",
                  data / "ncbi/human_genes_grch38.tsv", data / "ncbi/Homo_sapiens.gene_info.gz",
                  data / "ncbi/gene_orthologs_human.tsv.gz", data / "ncbi/orthologs_alliance_human.tsv",
                  data / f"t0_index_{cfg['t0']}.json", data / "pubtator3/relations.parquet",
                  data / "pubtator3/concepts.parquet", data / "pubtator3/LAST_MODIFIED.txt"]
        if mode == "frozen" or (data / "cache/http.sqlite").exists():
            paths.append(data / "cache/http.sqlite")
    for disease in DISEASES:
        run = a["source_runs"] / disease
        if mode == "frozen":
            paths += [run / "corpus/papers.jsonl", run / "fulltext", run / "extract/triples.jsonl"]
        if mode == "replay":
            paths += [run / "validation" / f"{method}.tsv" for method in METHODS]
            paths += [run / "kg/kg_main.json", run / "report/report.json"]
        if judge_source == "saved":
            directory = a["source_ratings"] / disease
            paths += [directory / name for name in ("manifest.json", "memberships.json", "question_key.json", "items_blinded.json",
                      "results_autotrust.json", "results_pplx.json")]
    if judge_source == "live":
        from experiment.core.judging import _judge_config, judge_python
        if platform.system() != "Darwin" or platform.machine() != "arm64":
            raise RuntimeError("Live MLX judging requires Apple Silicon macOS; use saved answers on other platforms")
        python = a.get("judge_python", judge_python())
        paths += [python, _judge_config("pplx")["dir"] / "server.py"]
        paths.append(_judge_config("pplx")["dir"] / "decider_mlx.py")
        for judge in cfg["judges"]:
            directory = _judge_config(judge)["dir"]
            weights = sorted(directory.glob("*.safetensors"))
            if not weights:
                raise FileNotFoundError(f"Missing judge weights: {judge}")
            paths += weights + sorted(directory.glob("*.json")) + sorted(directory.glob("*.py"))
        sites = sorted((python.parent.parent / "lib").glob("python*/site-packages"))
        for site in sites:
            paths += sorted(site.glob("*.dist-info/METADATA"))
            for package in ("jev27b_mlx", "mlx_lm"):
                paths += sorted((site / package).rglob("*.py"))
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise FileNotFoundError(f"Missing {len(missing)} artifacts; check paths in the local YAML")
    if judge_source == "live":
        # Verify judge runtime imports.
        check = subprocess.run([str(python), "-c",
            "import jev27b_mlx, mlx.core, mlx_vlm, transformers, fastapi, uvicorn; "
            "from mlx_vlm.models.qwen3_5 import Model, ModelConfig"], capture_output=True)
        if check.returncode:
            raise RuntimeError("Missing/incompatible live judge runtime; run install.sh --live-judges")
    if mode != "replay":
        for key in ("s2t_csv", "s2t_checkpoint"):
            if file_hash(a[key]) != a[key + "_sha256"]:
                raise ValueError(f"Artifact hash mismatch: {key}")
        cutoff = json.loads((a["data_dir"] / f"t0_index_{cfg['t0']}.json").read_text())
        if cutoff["t0"] != cfg["t0"] or cutoff["p0"] != 36587235:
            raise ValueError("Cutoff artifact mismatch")
        if "06 Oct 2026" not in (a["data_dir"] / "pubtator3/LAST_MODIFIED.txt").read_text():
            raise ValueError("PubTator snapshot mismatch")
    return hashes([p for p in paths if p.is_file()])


def finish(result, resources=None):
    manifest = json.loads((result / "manifest.json").read_text())
    manifest.update({"python": sys.version, "platform": platform.platform(),
                     "code": hashes([HERE / "run.py", HERE / "pyproject.toml", *sorted((HERE / "core").glob("*.py"))], HERE),
                     "packages": {name: importlib.metadata.version(name) for name in
                         ("numpy", "pandas", "requests", "pyyaml", "duckdb", "pyarrow", "torch")}})
    if resources is not None:
        manifest["resources"] = resources
    write_json(result / "manifest.json", manifest)
    checksums = hashes([p for p in sorted(result.iterdir()) if p.name != "sha256.json"], result)
    write_json(result / "sha256.json", checksums)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=HERE / "config/paper.yaml")
    parser.add_argument("--artifacts", type=Path, default=HERE / "config/artifacts.example.yaml")
    parser.add_argument("--local", type=Path, help="Local YAML overriding config, artifacts, and optional ncbi settings")
    parser.add_argument("--mode", choices=["replay", "frozen", "fresh"], default="replay")
    parser.add_argument("--judge-source", choices=["saved", "live"], default="saved")
    parser.add_argument("--run-id")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--verify-paper", action="store_true")
    args = parser.parse_args()
    local = read_yaml(args.local) if args.local is not None else {}
    if set(local) - {"config", "artifacts", "ncbi"}:
        raise ValueError("Local YAML accepts only config, artifacts and ncbi sections")
    if any(not isinstance(value, dict) for value in local.values()):
        raise ValueError("Each local YAML section must be a mapping")
    cfg = load_config(args.config, local.get("config"))
    a = artifacts(args.artifacts, local.get("artifacts"))
    if local.get("ncbi"):
        if set(local["ncbi"]) - {"api_key", "email"}:
            raise ValueError("NCBI settings accept only api_key and email")
        a["ncbi"] = local["ncbi"]
    configure(a)
    run_id = args.run_id or ("paper-replay" if args.mode == "replay" else
                            dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    if Path(run_id).name != run_id or run_id in (".", ".."):
        raise ValueError("Invalid run ID")
    result = HERE / "output" / run_id
    if args.mode == "replay" and args.judge_source == "live":
        raise ValueError("Replay uses saved answers")
    from experiment.core.results import summarize_run
    if args.mode == "replay" and (result / "manifest.json").exists():
        manifest = json.loads((result / "manifest.json").read_text())
        saved = manifest["identity"]
        if saved.get("mode") != "replay" or replay_config(saved["config"]) != replay_config(cfg):
            raise ValueError("Result bundle does not match configuration")
        complete = all((result / d / "evaluation/results_pplx.json").exists() and
                       (result / d / "manifest.json").exists() for d in DISEASES)
        if complete:
            checksum_path = result / "sha256.json"
            if checksum_path.exists():
                for name, expected in json.loads(checksum_path.read_text()).items():
                    if file_hash(result / name) != expected:
                        raise ValueError(f"Changed result file: {name}")
            if not args.check:
                summarize_run(result, args.verify_paper)
                finish(result)
            else:
                from experiment.core.results import load_data, summarize, verify_paper
                originals, data, counts = load_data(result)
                if args.verify_paper:
                    verify_paper(result, counts, summarize(data), data)
            print(f"Results: {result}")
            return
    resources = preflight(cfg, a, args.mode, args.judge_source)
    if args.check:
        print(f"Artifacts verified: {len(resources)}")
        return
    if args.mode == "replay":
        bind(result / "manifest.json", {"mode": "replay", "config": replay_config(cfg)})
        for disease in DISEASES:
            replay_disease(disease_config(cfg, disease), a, disease, result)
            print(f"{disease.upper()}: replayed", flush=True)
    else:
        identity = {"mode": args.mode, "config": public_config(cfg), "judge_source": args.judge_source,
                    "resources": resources, "run_id": run_id}
        bind(result / "manifest.json", identity)
        judging_inputs = []
        for disease in DISEASES:
            run = Run(disease_config(cfg, disease), a, result / disease, args.mode)
            try:
                run.literature()
                run.genetics()
                run.graph()
                run.candidates()
                run.rediscovery()
                preparation = run.judge(args.judge_source)
                if preparation is not None:
                    judging_inputs.extend(preparation)
            finally:
                run.close()
        if args.judge_source == "live":
            from experiment.core.judging import judge_all
            destinations = [result / d / "evaluation" for d in DISEASES]
            outputs = [d / f"results_{j}.json" for d in destinations for j in cfg["judges"]]
            stage(result, "judge", judging_inputs, outputs,
                  lambda: judge_all(destinations, cfg["judges"], cfg["seed"]))
    summarize_run(result, args.verify_paper)
    finish(result, resources)
    print(f"Results: {result}")


if __name__ == "__main__":
    main()
