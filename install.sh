#!/bin/bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

download_assets=true
live_judges=false
for arg in "$@"; do
    case "$arg" in
        --skip-downloads) download_assets=false ;;
        --live-judges) live_judges=true ;;
        *) echo "Usage: bash install.sh [--skip-downloads] [--live-judges]" >&2; exit 2 ;;
    esac
done
command -v uv >/dev/null || { echo "Install uv first: https://docs.astral.sh/uv/" >&2; exit 1; }
if "$live_judges" && [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
    echo "Live MLX judges require Apple Silicon macOS; saved-answer replay is portable." >&2
    exit 1
fi

if [[ -d .venv && ! -x .venv/bin/python ]]; then
    echo "Existing .venv has no working interpreter; repair or move it aside before installing." >&2
    exit 1
fi
if [[ ! -d .venv ]]; then
    uv venv .venv --python 3.12
fi
echo "Installing snp2traitnet, emb2kg, litminer, genetviz and experiment (including tests)"
# Install all modules together into the shared environment.
uv pip install --python .venv/bin/python -e snp2traitnet -e emb2kg -e litminer -e genetviz -e './experiment[test]'
uv pip check --python .venv/bin/python

if "$live_judges"; then
    # Separate environment for MLX judge dependencies.
    if [[ -d .venv-judges && ! -x .venv-judges/bin/python ]]; then
        echo "Existing .venv-judges has no working interpreter; repair or move it aside." >&2
        exit 1
    fi
    if [[ ! -d .venv-judges ]]; then
        uv venv .venv-judges --python 3.12
    fi
    uv pip install --python .venv-judges/bin/python -r experiment/requirements-judges.txt
    uv pip check --python .venv-judges/bin/python
fi

if ! "$download_assets"; then
    exit 0
fi
command -v curl >/dev/null || { echo "curl is required for artifact downloads" >&2; exit 1; }

mkdir -p snp2traitnet/Snp2TraitNet/output/snp2trait/checkpoints
curl -L "https://drive.usercontent.google.com/download?id=1nNcIpgAMjZ5J1bXiU1VOG7-EFSPgdQPs&confirm=xxx" -o snp2traitnet/Snp2TraitNet/output/snp2trait/checkpoints/snp2traitnet-checkpoint.ckpt
mkdir -p snp2traitnet/Snp2TraitNet/datasets
curl -L "https://drive.usercontent.google.com/download?id=1pckU0u7waU7oB9nEilOqB7vEfNxAbPRc&confirm=xxx" -o snp2traitnet/Snp2TraitNet/datasets/snp2trait.csv
mkdir -p genetviz/GENETViz/static/data/amd-analysis
curl -L "https://drive.usercontent.google.com/download?id=1IxG3ja0lTwk_eo4fNpRZbWaWSUS88V7z&confirm=xxx" -o genetviz/GENETViz/static/data/amd-analysis/graph_v4.json
curl -L "https://drive.usercontent.google.com/download?id=1dLsGOq-lmmarmsojD9ctWVaicrYktV5p&confirm=xxx" -o genetviz/GENETViz/static/data/amd-analysis/graph_entities_v4.csv
curl -L "https://drive.usercontent.google.com/download?id=1cmcsG-t2pPlOZIpZZpDgmNJ2DbEEwYsV&confirm=xxx" -o genetviz/GENETViz/static/data/amd-analysis/graph_relations_v4.csv
