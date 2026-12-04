"""Runtime artifact path configuration loaded from YAML."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_values = {}


def configure(values):
    global _values
    _values = dict(values)
    # Clear path-dependent caches when settings change.
    from experiment.core import rediscovery
    rediscovery.load_orthologs.cache_clear()
    rediscovery.human_gene_vocab.cache_clear()


def get(key, default=None):
    return _values.get(key, default)


def path(key, default):
    value = Path(get(key, default))
    return value if value.is_absolute() else ROOT / value


def data_dir():
    return path("data_dir", "data/experiment")
