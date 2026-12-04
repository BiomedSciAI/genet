import json
import math
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
import torch

from experiment.core.results import METHODS, load_data, summarize, summarize_run, verify_paper
from experiment.core.candidates import (KG, Graph, graph_state, load_graph_state, score_h2,
    b1_random_pairs, b2_random_paths, b3_degree_matched)
from experiment.core.genetics import GeneLocator, S2T, readthrough_gene_ids
from experiment.core.judging import ABSTAIN, RUBRIC, Judge, digest, packet, prepare, validate_answer, judge_all
from experiment.core.literature import Cache, ChunkExtractor, HttpClient, LLMClient, parse_json_response
from experiment.core.rediscovery import T0Index, PubTatorIndex, annotate, select
from experiment.run import Run, bind, load_config, HERE


def test_config():
    cfg = load_config(HERE / "config/paper.yaml")
    assert cfg["methods"] == ["GENET-H2", "B1", "B2", "B3"]
    assert cfg["diseases"]["ibd"]["disease_aliases"] == ["MeSH:D003424", "MeSH:D003093"]


def test_h2_and_graph_roundtrip():
    kg = KG()
    for a, b, weight in (("Gene:1", "Gene:2", 2), ("Gene:2", "Gene:3", 3),
                          ("Gene:1", "Gene:4", 1), ("Gene:4", "Gene:3", 4)):
        kg.add_s2t(a, b, "SNP-gene", weight, "", a, b, "gene/protein", "gene/protein")
    graph = Graph.from_kg(kg)
    expected = score_h2(graph, ["Gene:1"], set())
    assert expected[0]["score"] == pytest.approx(10 / math.log(3))
    assert expected[0]["n_paths"] == 2
    restored = load_graph_state(json.loads(json.dumps(graph_state(kg))))
    assert score_h2(Graph.from_kg(restored), ["Gene:1"], set()) == expected
    assert restored.to_json() == kg.to_json()
    assert score_h2(graph, ["Gene:1"], {"Gene:2", "Gene:4"}) == []


def test_baselines():
    adj = {f"Gene:{i}": {} for i in range(30)}
    for i in range(30):
        a, b = f"Gene:{i}", f"Gene:{(i + 1) % 30}"
        adj[a][b] = adj[b][a] = 1
    graph = Graph(adj, {}, {k: "gene/protein" for k in adj})
    anchors = list(adj)[:5]
    ref = score_h2(graph, anchors, set())
    for generate in (lambda: b1_random_pairs(graph, ref, len(ref), 101, set()),
                     lambda: b2_random_paths(graph, anchors, len(ref), 101, set(), ["gene/protein"]),
                     lambda: b3_degree_matched(graph, ref, 101, set())):
        rows = generate()
        assert rows == generate()
        assert len(rows) == len(ref)
        assert all(r["c"] not in graph.adj[r["a"]] for r in rows)
        assert len({tuple(sorted((r["a"], r["c"]))) for r in rows}) == len(rows)


def test_selection_after_filtering():
    df = pd.DataFrame([{"a": "Gene:1", "c": f"Gene:{i + 2}", "rank": i + 1,
                        "rel_pre": int(i < 10), "co_pre": 5, "in_vocab": True, "redisc_strict": False}
                       for i in range(110)])
    out = select(df)
    assert list(out.position) == list(range(1, 101))
    assert out.iloc[0]["rank"] == 11
    assert out.iloc[-1]["rank"] == 110
    with pytest.raises(ValueError):
        select(df.head(100))
    df.loc[109, "c"] = df.loc[108, "c"]
    with pytest.raises(ValueError):
        select(df)


def test_packets_and_dedup(tmp_path):
    kg = KG()
    kg.names.update({"Gene:1": {"A": 1}, "Gene:2": {"C": 1}})
    from collections import Counter
    kg.names = {k: Counter(v) for k, v in kg.names.items()}
    text = packet(kg, "Gene:2", "Gene:1", "Disease")
    assert text.startswith("Entity A: A [Gene:1; gene/protein]")
    assert all(word not in text.lower() for word in ("evidence", "rank", "genet", "pubtator"))
    table = pd.DataFrame([{"a": "Gene:1", "c": "Gene:2", "rank": 1,
                           "rel_pre": 0, "in_vocab": True, "redisc_strict": False}])
    cfg = {"disease": "PD", "disease_label": "Disease", "headline_k": 1, "methods": METHODS}
    prepare({m: table for m in METHODS}, kg, cfg, tmp_path)
    assert len(json.loads((tmp_path / "memberships.json").read_text())) == 4
    assert len(json.loads((tmp_path / "items_blinded.json").read_text())) == 1


def test_judge_normalization_and_abstention(tmp_path):
    judge = Judge("autotrust", tmp_path / "judge.sqlite")
    try:
        raw = {"options": list(RUBRIC["criteria"]), "probabilities": [1, 2, 3, 4, 5, 2]}
        with patch("experiment.core.judging._post", return_value=raw) as post:
            answer = judge.ask_choice("pair")
            validate_answer(answer)
            assert answer["score5"] == pytest.approx(55 / 15)
            assert judge.ask_choice("pair") == answer
            assert post.call_count == 1
        raw["probabilities"] = [1, 1, 1, 1, 1, 10]
        with patch("experiment.core.judging._post", return_value=raw):
            answer = judge.ask_choice("unresolved")
            validate_answer(answer)
            assert answer["choice"] == ABSTAIN and answer["score5"] is None
    finally:
        judge.db.close()


def test_frozen_clients_do_not_call_services(tmp_path):
    cache = tmp_path / "http.sqlite"
    client = HttpClient(cache, frozen=True)
    key = __import__("hashlib").sha256(json.dumps(["https://example.org", {}, None], sort_keys=True).encode()).hexdigest()
    client.cache.put(key, b"cached")
    with patch("requests.Session.get", side_effect=AssertionError("network")):
        assert client.get("https://example.org") == b"cached"
        with pytest.raises(RuntimeError, match="Missing frozen"):
            client.get("https://example.org/missing")
    llm = LLMClient("model", "https://example.org", cache_path=tmp_path / "llm.sqlite", frozen=True)
    with patch("requests.Session.post", side_effect=AssertionError("network")):
        with pytest.raises(RuntimeError, match="Missing frozen"):
            llm.chat("missing")
    assert parse_json_response('{"triples": [{"entity1": "A"}, {') == {"triples": [{"entity1": "A"}], "_salvaged": True}


def test_gene_mapping(tmp_path):
    path = tmp_path / "genes.tsv"
    pd.DataFrame([{"chrom": "1", "gene_id": "1", "symbol": "A", "biotype": "protein_coding", "start": 100, "end": 200},
                  {"chrom": "1", "gene_id": "2", "symbol": "LOC12", "biotype": "protein_coding", "start": 210, "end": 220}]).to_csv(path, sep="\t", index=False)
    locator = GeneLocator(str(path))
    assert locator.locate("1", 150)["overlap"] == [("Gene:1", "A")]
    assert locator.locate("1", 300)["nearest"] == ("Gene:1", "A", 100)
    assert locator.locate("1", 100000)["nearest"] is None


def test_gene_exclusions(tmp_path):
    import gzip
    info = tmp_path / "gene_info.gz"
    with gzip.open(info, "wt") as f:
        f.write("#GeneID\tSymbol\tdescription\n1\tA\tprotein\n2\tLOC12\tprotein\n"
                "3\tLOC12_1\tprotein\n4\tA-B\tA-B Readthrough\n")
    genes = tmp_path / "genes.tsv"
    pd.DataFrame([{"chrom": "1", "gene_id": str(i), "symbol": symbol,
                   "biotype": "protein_coding", "start": i * 100, "end": i * 100 + 50}
                  for i, symbol in enumerate(("A", "LOC12", "LOC12_1", "A-B"), 1)]).to_csv(genes, sep="\t", index=False)
    exclusions = readthrough_gene_ids(info)
    assert exclusions == {"4"}
    locator = GeneLocator(str(genes), exclude_ids=exclusions)
    assert locator.n_excluded == 2
    assert locator.locate("1", 320)["overlap"] == [("Gene:3", "LOC12_1")]


def test_extraction_failure_policy(tmp_path):
    from types import SimpleNamespace
    chunk = {"section_class": "front", "section": "title", "text": "A relates to B", "chunk_idx": 0}
    paper = {"title": "Title", "pmid": "1"}
    for content, counter in ((None, "call_failed"), ("invalid JSON", "json_error")):
        llm = SimpleNamespace(frozen=False, usage={}, chat=lambda prompt: (content, {}))
        extractor = ChunkExtractor(llm)
        assert extractor.run([(chunk, paper)], workers=1) == []
        assert extractor.counts[counter] == 1
    extractor = ChunkExtractor(SimpleNamespace(frozen=False, usage={}))
    def extract(chunk, paper):
        if chunk["chunk_idx"] == 0:
            raise ValueError("bad chunk")
        return [{"pmid": paper["pmid"]}]
    path = tmp_path / "triples.jsonl"
    with patch.object(extractor, "extract", side_effect=extract):
        assert extractor.run([(chunk, paper), ({**chunk, "chunk_idx": 1}, paper)], workers=1, out_path=path) == [{"pmid": "1"}]
    assert extractor.counts == {"exception": 1, "exception_ValueError": 1}
    assert json.loads(path.read_text()) == {"pmid": "1"}


def test_frozen_extractor_propagates_cache_miss(tmp_path):
    llm = LLMClient("model", "https://example.org", cache_path=tmp_path / "llm.sqlite", frozen=True)
    try:
        extractor = ChunkExtractor(llm)
        chunk = {"section_class": "front", "section": "title", "text": "A relates to B", "chunk_idx": 0}
        with patch("requests.Session.post", side_effect=AssertionError("network")):
            with pytest.raises(RuntimeError, match="Missing frozen"):
                extractor.run([(chunk, {"title": "Title"})], workers=1, out_path=tmp_path / "triples.jsonl")
    finally:
        llm.session.close()
        llm.cache.close()


def test_cross_disease_judging_schedule(tmp_path):
    import random
    from types import SimpleNamespace
    from experiment.core.judging import write_json
    calls, launches, jobs, destinations = [], [], [], []
    answer = {"probabilities": {str(i): .2 for i in range(1, 6)} | {ABSTAIN: 0},
              "choice": "1", "p_insufficient": 0, "score5": 3}
    for disease in ("pd", "ad", "ibd"):
        directory = tmp_path / disease / "evaluation"
        destinations.append(directory)
        items = [{"item_id": f"{disease}-{i}", "text": f"{disease}-{i}"} for i in range(3)]
        write_json(directory / "items_blinded.json", items)
        write_json(directory / "manifest.json", {"input_hash": disease})
        jobs.extend(item["text"] for item in items)
    random.Random(101).shuffle(jobs)
    class MockJudge:
        def __init__(self, name, path):
            assert path.parent == tmp_path
            self.name, self.cfg = name, {"dir": Path(name)}
            self.usage, self.db = {}, SimpleNamespace(close=lambda: None)
        def ask_choice(self, text):
            calls.append((self.name, text))
            return answer
    class MockServer:
        def __init__(self, name, path):
            launches.append(name)
            self.info = {"model": "local/path"}
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            pass
    with patch("experiment.core.judging.Judge", MockJudge), patch("experiment.core.judging.JudgeServer", MockServer), \
            patch("experiment.core.judging._judge_config", return_value={"workers": 1}):
        judge_all(destinations, ["autotrust", "pplx"])
        assert launches == ["autotrust", "pplx"]
        assert calls == [(name, text) for name in launches for text in jobs]
        judge_all(destinations, ["autotrust", "pplx"])
        assert len(launches) == 2
    for directory in destinations:
        for name in ("autotrust", "pplx"):
            state = json.loads((directory / f"results_{name}.json").read_text())
            assert len(state["results"]) == 3
            assert state["meta"]["server_info"]["model"] == name
    write_json(destinations[0] / "manifest.json", {"input_hash": "changed"})
    with pytest.raises(ValueError, match="Changed judging inputs"):
        judge_all(destinations, ["autotrust"])


def test_live_pipeline_prepares_all_diseases_before_judging(tmp_path):
    from experiment.run import main
    calls = []
    class MockRun:
        def __init__(self, cfg, artifacts, out, mode):
            self.cfg, self.out = cfg, out
        def __getattr__(self, name):
            return lambda: calls.append((self.cfg["disease"], name))
        def judge(self, source):
            assert source == "live"
            path = self.out / "evaluation/items_blinded.json"
            path.parent.mkdir(parents=True)
            path.write_text("[]")
            calls.append((self.cfg["disease"], "questions"))
            return [path]
    def judge(destinations, judges, seed):
        assert [(d, stage) for d, stage in calls if stage == "questions"] == [
            (d, "questions") for d in ("PD", "AD", "IBD")]
        assert [d.parent.name for d in destinations] == ["pd", "ad", "ibd"]
        assert seed == 101
        for directory in destinations:
            for name in judges:
                (directory / f"results_{name}.json").write_text("{}")
        calls.append(("all", "judge"))
    argv = ["run", "--mode", "fresh", "--judge-source", "live", "--run-id", "test",
            "--config", str(HERE / "config/paper.yaml"), "--artifacts", str(HERE / "config/artifacts.example.yaml")]
    with patch("sys.argv", argv), patch("experiment.run.HERE", tmp_path), patch("experiment.run.Run", MockRun), \
            patch("experiment.run.configure"), patch("experiment.run.preflight", return_value={}), \
            patch("experiment.core.judging.judge_all", side_effect=judge), patch("experiment.core.results.summarize_run"), \
            patch("experiment.run.finish"):
        main()
    assert calls[-1] == ("all", "judge")
    assert (tmp_path / "output/test/stage_judge.json").exists()


def test_snp_pool_is_screened_before_lift():
    model = S2T.__new__(S2T)
    model.device = "cpu"
    model.snp_vocab = [f"rs{i}" for i in range(6000)]
    model.snp2id = {s: i for i, s in enumerate(model.snp_vocab)}
    model.trait_vocab, model.trait2id = ["MONDO_1"], {"MONDO_1": 0}
    model.codes_by_canon = {"MONDO_1": ["MONDO_1"]}
    model.known_by_trait = {"MONDO_1": {"rs5999"}}
    model._logits = lambda a, b: a.float()
    seen = []
    def baseline(ids):
        seen.extend(ids.tolist())
        return ids.float() - (ids == 1000).float() * 100
    model.snp_baseline = baseline
    assert model.predict_snps("MONDO_1", k=1)[0]["snp"] == "rs1000"
    assert len(seen) == 5000 and 5999 not in seen and 0 not in seen


def test_cutoff_sql(tmp_path):
    index = PubTatorIndex(tmp_path, T0Index("2022-12-31", 100, [90], [110]))
    try:
        import numpy as np
        index.con.register("late", pd.DataFrame({"pmid": np.array([90], dtype="int64")}))
        index.con.register("early", pd.DataFrame({"pmid": np.array([110], dtype="int64")}))
        result = index.con.execute(f"SELECT pmid, {index._pre_sql()} FROM (VALUES (80), (90), (105), (110)) x(pmid)").fetchall()
        assert result == [(80, 0), (90, 1), (105, 2), (110, 0)]
    finally:
        index.con.close()


def test_rediscovery_and_aliases(tmp_path):
    pd.DataFrame([{"a": "Gene:1", "b": "MeSH:D1", "rtype": "associate", "pmid": 90, "period": 1},
                  {"a": "Gene:2", "b": "MeSH:D2", "rtype": "treat", "pmid": 105, "period": 2}]).to_parquet(tmp_path / "relations.parquet")
    pd.DataFrame([{"ckey": node, "pmid": pmid, "period": period}
                  for node in ("Gene:1", "Gene:2", "Gene:3", "MeSH:D1", "MeSH:D2")
                  for pmid, period in ((80, 0), (105, 2))]).to_parquet(tmp_path / "concepts.parquet")
    index = PubTatorIndex(tmp_path, T0Index("2022-12-31", 100, [90], []))
    candidates = [{"a": f"Gene:{i}", "c": "MeSH:D1", "score": 4 - i} for i in range(1, 4)]
    try:
        with patch("experiment.core.rediscovery.human_gene_vocab",
                   return_value={"human": {"Gene:1", "Gene:2", "Gene:3"}, "placeholder": set()}):
            table = annotate(candidates, index, aliases={"MeSH:D1": ["MeSH:D2"]})
        assert table.rel_pre.tolist() == [1, 0, 0]
        assert table.rel_post.tolist() == [0, 1, 0]
        assert table.eligible.tolist() == [False, True, True]
        assert table.redisc_strict.tolist() == [False, True, False]
        assert table.co_post.tolist() == [2, 2, 2]
        assert select(table, 2)["rank"].tolist() == [2, 3]
    finally:
        index.con.close()


def test_changed_inputs_rejected(tmp_path):
    bind(tmp_path / "manifest.json", {"seed": 101})
    bind(tmp_path / "manifest.json", {"seed": 101})
    with pytest.raises(ValueError):
        bind(tmp_path / "manifest.json", {"seed": 102})


def _saved_bundle():
    output = HERE / "output"
    if output.exists():
        for path in sorted(output.iterdir()):
            if (path / "manifest.json").exists() and (path / "pd/evaluation/results_pplx.json").exists():
                return path
    return None


def test_summarize_run_omits_table_and_figure_artifacts(tmp_path):
    root = _saved_bundle()
    if root is None:
        pytest.skip("Saved results unavailable")
    import shutil
    for disease in ("pd", "ad", "ibd"):
        shutil.copytree(root / disease / "evaluation", tmp_path / disease / "evaluation")
    summarize_run(tmp_path, verify=True)
    summary_dir = tmp_path / "summary"
    assert (summary_dir / "rediscovery_counts.csv").exists()
    assert (summary_dir / "rating_summary.csv").exists()
    assert (summary_dir / "summary.json").exists()
    assert (summary_dir / "summary.md").exists()
    assert not any(p.suffix in {".tex", ".pdf", ".png"} or p.name.endswith(".vl.json") for p in summary_dir.iterdir())


def test_saved_paper_bundle():
    root = _saved_bundle()
    if root is None:
        pytest.skip("Saved results unavailable")
    originals, data, counts = load_data(root)
    assert verify_paper(root, counts, summarize(data), data)["paper_match"]
    assert len(data) == 2400
    checksums = json.loads((root / "sha256.json").read_text())
    from experiment.run import file_hash
    assert all(file_hash(root / name) == expected for name, expected in checksums.items())


def test_stage_restart(tmp_path):
    run = Run({"disease": "PD"}, {}, tmp_path / "pd", "frozen")
    source = tmp_path / "source.txt"
    source.write_text("input")
    output = run.out / "result.txt"
    action = lambda: output.write_text("result")
    run.stage("test", [source], [output], action)
    run.stage("test", [source], [output], lambda: pytest.fail("Stage reran"))
    source.write_text("changed")
    with pytest.raises(ValueError, match="Changed stage"):
        run.stage("test", [source], [output], action)
    source.write_text("input")
    output.write_text("changed")
    with pytest.raises(ValueError, match="Changed stage"):
        run.stage("test", [source], [output], action)


def test_pubmed_metadata_and_frozen_cache(tmp_path):
    from experiment.core.literature import parse_pubmed_xml
    xml = b'<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article><ArticleTitle>Title</ArticleTitle></Article></MedlineCitation><PubmedData><History><PubMedPubDate PubStatus="entrez"><Year>2022</Year><Month>12</Month><Day>1</Day></PubMedPubDate></History></PubmedData></PubmedArticle></PubmedArticleSet>'
    assert parse_pubmed_xml(xml)[0]["edat"] == "2022-12-01"
    client = HttpClient(tmp_path / "http.sqlite", frozen=True)
    with patch("requests.Session.post", side_effect=AssertionError("network")):
        with pytest.raises(RuntimeError, match="Missing frozen"):
            client.get("https://example.org", data={"id": 1})
    client.close()


def test_evaluation_input_integrity(tmp_path):
    import shutil
    root = _saved_bundle()
    if root is None:
        pytest.skip("Saved results unavailable")
    for disease in ("pd", "ad", "ibd"):
        shutil.copytree(root / disease / "evaluation", tmp_path / disease / "evaluation")
    path = tmp_path / "pd/evaluation/items_blinded.json"
    items = json.loads(path.read_text())
    items[0]["text"] += " changed"
    path.write_text(json.dumps(items))
    with pytest.raises(ValueError, match="Changed evaluation inputs"):
        load_data(tmp_path)


def test_all_abstentions_have_no_summary_score():
    data = pd.DataFrame([{"disease": d, "method": m, "judge": j, "score": None, "abstained": True}
                         for d in ("pd", "ad", "ibd") for m in METHODS for j in ("autotrust", "pplx")])
    summary = summarize(data)
    assert all(row["mean"] is None and row["sd"] is None and row["median"] is None
               for row in summary.to_dict("records"))
    assert all(summary.scored == 0)
    json.dumps(summary.to_dict("records"), allow_nan=False)
