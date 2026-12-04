import hashlib
import json
import math
from pathlib import Path

import pandas as pd

from experiment.core.judging import RUBRIC, VERSION, digest, validate_answer, write_json

METHODS = ["GENET-H2", "B1", "B2", "B3"]
NAMES = ["GENET", "Random pairs", "Random paths", "Matched pairs"]


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_data(root):
    originals, rows, counts = {}, [], []
    for disease in ("pd", "ad", "ibd"):
        directory = root / disease / "evaluation"
        memberships = json.loads((directory / "memberships.json").read_text())
        keys = json.loads((directory / "question_key.json").read_text())
        pairs = json.loads((directory / "pair_key.json").read_text())
        items = json.loads((directory / "items_blinded.json").read_text())
        manifest = json.loads((directory / "manifest.json").read_text())
        rubric = json.loads((directory / "rubric.json").read_text())
        if rubric != RUBRIC:
            raise ValueError("Changed rubric")
        input_hash = digest([memberships, keys, pairs, items, rubric])
        if manifest["input_hash"] != input_hash or manifest["version"] != VERSION:
            raise ValueError("Changed evaluation inputs")
        if manifest["disease"] != disease.upper() or manifest["methods"] != METHODS:
            raise ValueError("Changed disease or methods")
        if manifest["n_unique_pairs"] != len(pairs) or manifest["n_questions"] != len(items):
            raise ValueError("Invalid evaluation counts")
        item_ids = {item["item_id"] for item in items}
        if len(memberships) != 400 or len(item_ids) != len(items):
            raise ValueError("Invalid evaluation membership or question count")
        if item_ids != set(keys) or {key["pair_id"] for key in keys.values()} != set(pairs):
            raise ValueError("Question/pair identity mismatch")
        for item in items:
            key = keys[item["item_id"]]
            pair = pairs[key["pair_id"]]
            if key["pair_id"] != digest([disease.upper(), pair["a"], pair["c"]])[:24]:
                raise ValueError("Invalid pair ID")
            expected = digest([VERSION, disease.upper(), key["pair_id"], "pair_plausibility", item["text"], rubric])[:24]
            if item["item_id"] != expected or item["measure"] != "pair_plausibility":
                raise ValueError("Invalid question ID")
        selected = {m: [r for r in memberships if r["method"] == m] for m in METHODS}
        per_arm = {}
        table = pd.read_csv(directory / "selected_pairs.tsv", sep="\t")
        for method, members in selected.items():
            pids = {r["pair_id"] for r in members}
            if len(pids) != 100 or len(members) != 100 or sorted(r["position"] for r in members) != list(range(1, 101)):
                raise ValueError(f"Invalid shortlist: {disease}/{method}")
            g = table[table.method == method]
            if len(g) != 100 or set(g.pair_id) != pids or not (g.rel_pre == 0).all() or not g.in_vocab.eq(True).all():
                raise ValueError(f"Invalid selection labels: {disease}/{method}")
            ranks = {r["pair_id"]: (r["original_rank"], r["position"]) for r in members}
            if not g.redisc_strict.isin([True, False]).all():
                raise ValueError("Invalid rediscovery label")
            for row in g.to_dict("records"):
                pair = pairs[row["pair_id"]]
                a, c = sorted((row["a"], row["c"]))
                if (a, c) != (pair["a"], pair["c"]) or (row["rank"], row["position"]) != ranks[row["pair_id"]]:
                    raise ValueError("Pair identity/rank mismatch")
                if bool(row["redisc_strict"]) != pair["redisc_strict"]:
                    raise ValueError("Rediscovery label mismatch")
                if "rel_post" in row and bool(row["redisc_strict"]) != (row["rel_post"] >= 1):
                    raise ValueError("Rediscovery relation-count mismatch")
            hits = sum(pairs[pid]["redisc_strict"] for pid in pids)
            per_arm[method] = {"redisc_strict": {"hits@100": hits, "n@100": len(pids)}}
            counts.append({"disease": disease, "method": method, "hits": hits,
                           "selected": len(pids), "percentage": 100 * hits / len(pids)})
        originals[disease] = {"M1_M5": {"per_arm": per_arm}}
        for judge in ("autotrust", "pplx"):
            saved = json.loads((directory / f"results_{judge}.json").read_text())
            if saved["meta"]["input_hash"] != input_hash or saved["meta"]["judge"] != judge:
                raise ValueError("Judge answers do not match inputs")
            results = saved["results"]
            if set(results) != set(keys):
                raise ValueError("Missing or extra judge answers")
            lookup = {}
            for iid, answer in results.items():
                validate_answer(answer)
                key = keys[iid]
                if key["measure"] != "pair_plausibility" or key["pair_id"] in lookup:
                    raise ValueError("Unexpected question")
                lookup[key["pair_id"]] = answer
            for method, members in selected.items():
                for pid in sorted(r["pair_id"] for r in members):
                    answer = lookup[pid]
                    rows.append({"disease": disease, "pair_id": pid, "method": method, "judge": judge,
                                 "measure": "pair_plausibility", "score": answer["score5"],
                                 "abstained": answer["score5"] is None})
    return originals, pd.DataFrame(rows), pd.DataFrame(counts)


def outcomes(originals, method, gold="redisc_strict", k=100):
    rows = [r["M1_M5"]["per_arm"][method][gold] for r in originals.values()]
    return sum(r[f"hits@{k}"] for r in rows), sum(r[f"n@{k}"] for r in rows)


def summarize(data):
    rows = []
    for disease in ("pd", "ad", "ibd", "pooled"):
        df = data if disease == "pooled" else data[data.disease == disease]
        for method in METHODS:
            for judge in ("autotrust", "pplx"):
                g = df[(df.method == method) & (df.judge == judge)]
                scores = g.score.dropna()
                rows.append({"disease": disease, "method": method, "judge": judge,
                             "selected": len(g), "scored": len(scores), "abstentions": int(g.abstained.sum()),
                             "mean": float(scores.mean()) if len(scores) else None,
                             "sd": float(scores.std(ddof=1)) if len(scores) > 1 else None,
                             "median": float(scores.median()) if len(scores) else None})
    return pd.DataFrame(rows, dtype=object)


def verify_paper(root, counts, summary, data):
    expected = {"pd": [15, 1, 3, 14], "ad": [26, 1, 10, 12], "ibd": [8, 2, 9, 5]}
    means = [[3.354677979340912, 3.493067237381402], [2.5258934435047307, 2.728159839084272],
             [2.9755842615489483, 3.132730491871705], [3.04240882806497, 3.2044885161181518]]
    scored = [[295, 296], [295, 298], [298, 297], [295, 294]]
    contexts = {"pd": 369, "ad": 373, "ibd": 369}
    for disease in expected:
        for method, hits in zip(METHODS, expected[disease]):
            g = counts[(counts.disease == disease) & (counts.method == method)].iloc[0]
            if int(g.hits) != hits or int(g.selected) != 100:
                raise ValueError(f"Paper rediscovery mismatch: {disease}/{method}")
        if data[data.disease == disease].pair_id.nunique() != contexts[disease]:
            raise ValueError(f"Paper pair count mismatch: {disease}")
    for i, method in enumerate(METHODS):
        for j, judge in enumerate(("autotrust", "pplx")):
            g = summary[(summary.disease == "pooled") & (summary.method == method) & (summary.judge == judge)].iloc[0]
            if int(g.scored) != scored[i][j] or not math.isclose(g["mean"], means[i][j], abs_tol=1e-12):
                raise ValueError(f"Paper rating mismatch: {method}/{judge}")
    return {"paper_match": True, "membership_rows": len(data), "unique_contexts": 1111,
            "unique_initial_answers": 2222}


def summarize_run(root, verify=False):
    root = Path(root)
    originals, data, counts = load_data(root)
    summary = summarize(data)
    checks = verify_paper(root, counts, summary, data) if verify else {"paper_match": None}
    out = root / "summary"
    out.mkdir(parents=True, exist_ok=True)
    for method in METHODS:
        hits, n = outcomes(originals, method)
        counts.loc[len(counts)] = ["pooled", method, hits, n, 100 * hits / n]
    counts.to_csv(out / "rediscovery_counts.csv", index=False)
    summary.to_csv(out / "rating_summary.csv", index=False)
    data.to_csv(out / "ratings.csv", index=False)
    for disease in originals:
        write_json(root / disease / "results.json", {
            "rediscovery": counts[counts.disease == disease].to_dict("records"),
            "ratings": summary[summary.disease == disease].to_dict("records")})
    write_json(out / "summary.json", {"rediscovery": counts.to_dict("records"), "ratings": summary.to_dict("records")})
    lines = ["# Experiment results", "", "## Exact rediscovery", "", "| Disease | GENET | B1 | B2 | B3 |",
             "|---|---:|---:|---:|---:|"]
    for disease in ("pd", "ad", "ibd", "pooled"):
        g = counts[counts.disease == disease].set_index("method")
        lines.append("| " + disease.upper() + " | " + " | ".join(
            f"{int(g.loc[m, 'hits'])}/{int(g.loc[m, 'selected'])}" for m in METHODS) + " |")
    lines += ["", "## Pair plausibility (pooled)", "", "| Method | AutoTrust mean (scored) | pplx mean (scored) |",
              "|---|---:|---:|"]
    pooled = summary[summary.disease == "pooled"].set_index(["method", "judge"])
    for method, name in zip(METHODS, NAMES):
        cells = [pooled.loc[method, judge] for judge in ("autotrust", "pplx")]
        lines.append("| " + name + " | " + " | ".join(
            (f"{g['mean']:.2f}" if g["mean"] is not None else "---") +
            f" ({int(g.scored)}/{int(g.selected)})" for g in cells) + " |")
    lines += ["", "Descriptive model judgments; abstentions are unscored. Rediscovery is not biological validation."]
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    sources = {str(p.relative_to(root)): file_hash(p) for disease in originals
               for p in sorted((root / disease / "evaluation").glob("*.json"))}
    sources.update({f"{d}/evaluation/selected_pairs.tsv": file_hash(root / d / "evaluation/selected_pairs.tsv")
                    for d in originals})
    write_json(out / "source_sha256.json", sources)
    write_json(out / "verification.json", {**checks, "membership_rows": len(data),
               "unique_contexts": len(data[["disease", "pair_id"]].drop_duplicates()),
               "unique_initial_answers": len(data[["disease", "pair_id", "judge"]].drop_duplicates()),
               "sources_verified": len(sources)})
