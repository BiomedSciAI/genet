# Experiment

Reproduces the three-disease (PD, AD, IBD) candidate generation, ranking, exact rediscovery, and pair-plausibility scoring workflow.

## Setup

From the repository root:

```sh
bash install.sh
.venv/bin/python -m pytest experiment/tests
```

Use `bash install.sh --skip-downloads` for Python dependencies only. On Apple Silicon macOS, use `bash install.sh --live-judges` to create `.venv-judges` for local MLX judge servers.

## Usage

```sh
# Verify a saved result bundle (defaults to --run-id paper-replay)
.venv/bin/python -m experiment.run --check --verify-paper --run-id your-run-id

# Validate external artifacts without running
.venv/bin/python -m experiment.run --check --mode frozen --local experiment/config/local.yaml

# Run using archived literature extraction and saved judge answers
.venv/bin/python -m experiment.run --mode frozen --local experiment/config/local.yaml

# Run end-to-end with a configured extractor and live MLX judges
.venv/bin/python -m experiment.run --mode fresh --judge-source live --local experiment/config/local.yaml
```

- `replay`: verifies saved shortlists and judge answers in `experiment/output/<run-id>/` and writes summary files to `summary/`.
- `frozen`: reuses archived full-text extractions while running SNP2TraitNet inference, graph construction, candidate ranking, and PubTator3 rediscovery.
- `fresh`: runs full-text retrieval and OpenAI-compatible triplet extraction from scratch before ranking and scoring.

Use `--run-id <id>` to select or resume a run under `experiment/output/<id>/{pd,ad,ibd,summary}/` (defaults to `paper-replay` in `replay` mode, or a UTC timestamp otherwise).

## Local Configuration

Create `experiment/config/local.yaml` (gitignored) and pass `--local experiment/config/local.yaml` to override `config/paper.yaml` and `config/artifacts.example.yaml`:

```yaml
config:
  extractor:
    model: your-model-name
    base_url: http://localhost:8000/v1
    # api_key: your-api-key
    workers: 1
artifacts:
  data_dir: data/experiment
  source_runs: data/experiment/source-runs/your-run-id  # Replace with your run ID.
  source_ratings: data/experiment/source-ratings
  judge_models_dir: data/experiment/judge-models
  judge_python: .venv-judges/bin/python
# ncbi:
#   email: you@example.org
#   api_key: your-ncbi-key
```

Relative artifact paths resolve from the repository root. Fresh extraction calls `<base_url>/chat/completions` with temperature `0` and optional Bearer authentication (`config.extractor.api_key`). For live judging (`--judge-source live`), place `AutoTrust-JEV-27B-v1.1-mlx-8bit` and `pplx-decider-v1.1-27b-4bit` (with `server.py` and `decider_mlx.py`) under `judge_models_dir`, or set `artifacts.autotrust_model_dir` and `artifacts.pplx_model_dir`.

## Pipeline Summary

1. **Literature (`core/literature.py`)**: retrieves PubMed/PMC/EuropePMC full texts (`2020–2022`, `t0 = 2022-12-31`) and extracts chunk-level triplets via an OpenAI-compatible endpoint.
2. **Genetics (`core/genetics.py`)**: runs fixed-weight `Snp2TraitTwoTowerModel` inference, maps SNPs to human genes, and performs one round of related-trait expansion.
3. **Candidates (`core/candidates.py`)**: merges genetic and literature networks, ranks two-hop candidates (`GENET-H2`), and samples three baselines (`B1` random pairs, `B2` random paths, `B3` matched pairs).
4. **Rediscovery (`core/rediscovery.py`)**: filters pre-cutoff PubTator3 eligibility (`2026-10-06` snapshot) and annotates exact post-cutoff rediscovery.
5. **Judging & Summary (`core/judging.py`, `core/results.py`)**: scores blinded pairs with AutoTrust and pplx (or imports saved answers) and writes CSV/JSON/Markdown summaries.
