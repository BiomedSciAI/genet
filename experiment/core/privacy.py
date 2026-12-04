"""Fingerprint private configuration and paths for run manifests."""
import hashlib
import json
from pathlib import Path


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def public_config(cfg):
    result = {k: v for k, v in cfg.items() if k != "extractor"}
    if "extractor" in cfg:
        extractor = cfg["extractor"]
        # Hash extractor settings without storing credentials or endpoints.
        result["extractor"] = {k: v for k, v in extractor.items()
                               if k in ("max_tokens", "max_triples", "workers")}
        result["extractor"]["runtime_sha256"] = fingerprint({k: v for k, v in extractor.items()
                                                          if k not in ("api_key", "api_key_env")})
    return result


def public_artifacts(values):
    return {k: str(v) if k.endswith("_sha256") else {"location_sha256": fingerprint(str(v))}
            for k, v in values.items() if k != "ncbi"}


def resource_key(path):
    # Hash resolved paths instead of storing local paths.
    return "artifact:" + fingerprint(str(Path(path).resolve()))


def replay_config(cfg):
    # Exclude extractor settings when comparing replay configurations.
    return {k: v for k, v in cfg.items() if k != "extractor"}
