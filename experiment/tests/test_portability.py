"""Offline configuration, packaging, and portability tests."""
import gzip
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import requests
import yaml

from experiment.core import settings
from experiment.core.genetics import TraitInfo
from experiment.core.literature import HttpClient, LLMClient
from experiment.core.privacy import public_config, replay_config
from experiment.core.rediscovery import human_gene_vocab
from experiment.run import HERE, ROOT, Run, artifacts, load_config, main, read_yaml


def test_public_config_and_paths():
    cfg = load_config(HERE / "config/paper.yaml")
    assert cfg["extractor"]["model"] == "your-model-name"
    assert cfg["extractor"]["base_url"] == "http://localhost:8000/v1"
    assert "api_key_env" not in cfg["extractor"]
    raw = read_yaml(HERE / "config/artifacts.example.yaml")
    for key, value in raw.items():
        if not key.endswith("_sha256"):
            assert not Path(value).is_absolute() and "~" not in value and "$" not in value
    assert raw["s2t_checkpoint"].endswith("snp2traitnet-checkpoint.ckpt")
    assert artifacts(HERE / "config/artifacts.example.yaml")["data_dir"] == ROOT / raw["data_dir"]


def test_local_override_is_explicit_and_merged(tmp_path):
    local = tmp_path / "local.yaml"
    value = {"config": {"extractor": {"model": "private-model", "api_key": "fake-secret"}},
             "artifacts": {"data_dir": "data/custom"}, "ncbi": {"email": "private@example.invalid"}}
    local.write_text(yaml.safe_dump(value))
    before = local.read_bytes()
    cfg = load_config(HERE / "config/paper.yaml", read_yaml(local)["config"])
    assert cfg["extractor"]["max_tokens"] == 6000
    assert cfg["extractor"]["api_key"] == "fake-secret"
    assert load_config(HERE / "config/paper.yaml")["extractor"]["model"] == "your-model-name"
    a = artifacts(HERE / "config/artifacts.example.yaml", value["artifacts"])
    assert a["data_dir"] == ROOT / "data/custom"
    assert "s2t_checkpoint" in a and local.read_bytes() == before


def test_settings_are_call_time_and_environment_independent(tmp_path, monkeypatch):
    monkeypatch.setenv("GENET_DATA_DIR", "unexpected-location")
    monkeypatch.setenv("GENET_JUDGE_MODELS_DIR", "unexpected-models")
    try:
        for number in (1, 2):
            data = tmp_path / str(number)
            ncbi = data / "ncbi"
            ncbi.mkdir(parents=True)
            (data / "s2t_trait_labels.tsv").write_text(f"code\tlabel\nMONDO_1\tLabel {number}\n")
            with gzip.open(ncbi / "Homo_sapiens.gene_info.gz", "wt") as f:
                f.write(f"#GeneID\tSymbol\tdescription\n{number}\tGENE\tgene\n")
            settings.configure({"data_dir": data})
            assert TraitInfo(None).labels["MONDO_1"] == f"Label {number}"
            assert human_gene_vocab()["human"] == {f"Gene:{number}"}
        settings.configure({})
        from experiment.core.judging import _judge_config, judge_python
        assert _judge_config("pplx")["dir"].parent == ROOT / "data/experiment/judge-models"
        assert judge_python() == ROOT / ".venv-judges/bin/python"
    finally:
        settings.configure({})


def test_openai_compatible_request_without_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("NCBI_API_KEY", "fake-secret-from-env")
    response = SimpleNamespace(status_code=200, json=lambda: {
        "model": "private-service-model", "id": "private-request-id",
        "choices": [{"message": {"content": '{"triples": []}'}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    client = LLMClient("your-model-name", "http://localhost:8000/v1", cache_path=tmp_path / "llm.sqlite")
    try:
        with patch.object(client.session, "post", return_value=response) as post:
            assert client.chat("passage")[0] == '{"triples": []}'
            args, kw = post.call_args
            assert args[0] == "http://localhost:8000/v1/chat/completions"
            assert kw["headers"] == {}
            assert kw["json"]["model"] == "your-model-name" and kw["json"]["temperature"] == 0
            client.chat("passage")
            assert post.call_count == 1
        rows = client.cache._conn().execute("select k,v from kv").fetchall()
        stored = str(rows)
        assert all(s not in stored for s in ("private-service-model", "private-request-id", "fake-secret-from-env", "localhost"))
    finally:
        client.session.close()
        client.cache.close()


def test_explicit_auth_not_persisted(tmp_path):
    client = LLMClient("model", "https://example.invalid/v1", "fake-secret", tmp_path / "llm.sqlite")
    response = SimpleNamespace(status_code=200, json=lambda: {"choices": [{"message": {"content": "{}"}}]})
    try:
        with patch.object(client.session, "post", return_value=response) as post:
            client.chat("prompt")
            assert post.call_args.kwargs["headers"] == {"Authorization": "Bearer fake-secret"}
        assert "fake-secret" not in str(client.cache._conn().execute("select k,v from kv").fetchall())
    finally:
        client.session.close()
        client.cache.close()


def test_extractor_cache_is_provider_specific(tmp_path):
    response = SimpleNamespace(status_code=200, json=lambda: {"choices": [{"message": {"content": "{}"}}]})
    for host in ("http://localhost:11434/v1", "https://example.invalid/v1"):
        client = LLMClient("same-model", host, cache_path=tmp_path / "shared.sqlite")
        try:
            with patch.object(client.session, "post", return_value=response) as post:
                client.chat("same-prompt")
                assert post.call_count == 1  # Cache keys include endpoint URL.
        finally:
            client.session.close()
            client.cache.close()


def test_portable_configuration_rejects_expansion_and_url_auth(tmp_path):
    with pytest.raises(ValueError, match="embedded credentials"):
        load_config(HERE / "config/paper.yaml", {"extractor": {"base_url": "https://user:fake-secret@example.invalid/v1"}})
    with pytest.raises(ValueError, match="shell expansion"):
        artifacts(HERE / "config/artifacts.example.yaml", {"data_dir": "$DATA/experiment"})
    local = tmp_path / "local.yaml"
    local.write_text("config: []\n")
    with patch("sys.argv", ["run", "--local", str(local), "--check"]):
        with pytest.raises(ValueError, match="must be a mapping"):
            main()


def test_http_error_omits_request_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("NCBI_API_KEY", "ignored-env-secret")
    client = HttpClient(tmp_path / "http.sqlite", api_key="fake-secret", email="private@example.invalid")
    response = SimpleNamespace(status_code=401, raise_for_status=lambda: pytest.fail("unsafe requests exception"))
    try:
        with patch.object(client.session, "get", return_value=response) as get:
            with pytest.raises(RuntimeError) as error:
                client.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", retries=1)
            assert get.call_args.kwargs["params"]["api_key"] == "fake-secret"
            assert all(s not in str(error.value) for s in ("fake-secret", "private@", "http"))
        assert client.cache._conn().execute("select count(*) from kv").fetchone()[0] == 0
    finally:
        client.close()


def test_new_manifests_hide_local_settings_and_bind_runtime(tmp_path):
    cfg = {"disease": "PD", "extractor": {"model": "private-model", "base_url": "https://example.invalid/private",
            "api_key": "fake-secret", "max_tokens": 6000}}
    a = {"data_dir": tmp_path / "private-data", "ncbi": {"api_key": "fake-ncbi-secret", "email": "private@example.invalid"}}
    run = Run(cfg, a, tmp_path / "pd", "fresh")
    source, output = tmp_path / "private-source.txt", run.out / "result.txt"
    source.write_text("input")
    run.stage("test", [source], [output], lambda: output.write_text("output"))
    stored = "".join(p.read_text() for p in run.out.glob("*.json"))
    assert all(s not in stored for s in (str(tmp_path), "private-model", "example.invalid", "fake-secret", "fake-ncbi-secret", "private@"))
    cfg["extractor"]["api_key"] = "rotated-secret"
    Run(cfg, a, run.out, "fresh")  # API key changes do not alter run identity.
    cfg["extractor"]["model"] = "changed-model"
    with pytest.raises(ValueError, match="Changed inputs"):
        Run(cfg, a, run.out, "fresh")


def test_replay_ignores_only_extractor_and_checks_saved_hashes(tmp_path):
    output = HERE / "output"
    bundles = [p for p in sorted(output.iterdir()) if (p / "manifest.json").exists()] if output.exists() else []
    if not bundles:
        pytest.skip("Saved bundle supplied separately")
    bundle = bundles[0]
    cfg = load_config(HERE / "config/paper.yaml")
    saved = json.loads((bundle / "manifest.json").read_text())["identity"]["config"]
    assert replay_config(cfg) == replay_config(saved)
    changed = {**cfg, "seed": 102}
    assert replay_config(changed) != replay_config(saved)
    argv = ["run", "--check", "--verify-paper", "--run-id", bundle.name, "--config", str(HERE / "config/paper.yaml")]
    with patch("sys.argv", argv), patch("experiment.run.preflight", side_effect=AssertionError("scientific stage")), \
            patch("requests.Session.post", side_effect=AssertionError("network")), \
            patch("requests.Session.get", side_effect=AssertionError("network")):
        main()
    # Reject changed settings during replay.
    config = tmp_path / "paper.yaml"
    config.write_text(yaml.safe_dump(changed, sort_keys=False))
    with patch("sys.argv", argv[:-1] + [str(config)]):
        with pytest.raises(ValueError, match="does not match configuration"):
            main()


def test_invalid_private_yaml_has_no_content_in_error(tmp_path):
    path = tmp_path / "local.yaml"
    path.write_text("api_key: [fake-secret")
    with pytest.raises(ValueError) as error:
        read_yaml(path)
    assert "fake-secret" not in str(error.value)


def test_shared_pins_and_experiment_dependencies():
    pins = {}
    for module in ("snp2traitnet", "emb2kg", "litminer", "genetviz"):
        metadata = tomllib.loads((ROOT / module / "pyproject.toml").read_text())["project"]
        for dependency in metadata["dependencies"]:
            if "==" in dependency:
                name, version = dependency.split("==", 1)
                if name in pins:
                    assert pins[name] == version, name
                pins[name] = version
    meta = tomllib.loads((HERE / "pyproject.toml").read_text())
    assert meta["project"]["requires-python"] == ">=3.12"
    assert "Snp2TraitNet==0.1.0" in meta["project"]["dependencies"]
    assert "pytest" in meta["project"]["optional-dependencies"]["test"]
    assert "config/local.yaml" in (HERE / ".gitignore").read_text().splitlines()
    assert "experiment/config/local.yaml" in (ROOT / ".gitignore").read_text().splitlines()


def test_installer_joint_resolution_and_optional_judges(tmp_path):
    repository = tmp_path / "checkout"
    repository.mkdir()
    shutil.copy2(ROOT / "install.sh", repository / "install.sh")
    (repository / ".venv/bin").mkdir(parents=True)
    (repository / ".venv/bin/python").symlink_to(sys.executable)
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.jsonl"
    fake = bin_dir / "uv"
    fake.write_text(f"#!{sys.executable}\nimport json,os,sys\nfrom pathlib import Path\n"
        "with open(os.environ['CALL_LOG'],'a') as f: f.write(json.dumps({'args':sys.argv[1:],'cwd':os.getcwd()})+'\\n')\n"
        "if sys.argv[1]=='venv':\n p=Path(sys.argv[2])/'bin';p.mkdir(parents=True);(p/'python').symlink_to(sys.executable)\n")
    fake.chmod(0o755)
    uname = bin_dir / "uname"
    uname.write_text("#!/bin/bash\nif [[ $1 == -s ]]; then echo Darwin; else echo arm64; fi\n")
    uname.chmod(0o755)
    curl = bin_dir / "curl"
    curl.write_text("#!/bin/bash\nexit 99\n")
    curl.chmod(0o755)
    env = {**os.environ, "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"], "CALL_LOG": str(log)}
    subprocess.run(["bash", str(repository / "install.sh"), "--skip-downloads", "--live-judges"],
                   cwd=tmp_path, env=env, check=True, capture_output=True)
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert all(call["cwd"] == str(repository) for call in calls)
    joint = calls[0]["args"]
    assert joint[:4] == ["pip", "install", "--python", ".venv/bin/python"]
    assert joint.count("-e") == 5 and "./experiment[test]" in joint
    assert calls[1]["args"] == ["pip", "check", "--python", ".venv/bin/python"]
    assert calls[2]["args"][:2] == ["venv", ".venv-judges"]
    assert calls[3]["args"][-2:] == ["-r", "experiment/requirements-judges.txt"]
    assert not (repository / "snp2traitnet").exists()  # No demo downloads.
    # Preserve broken existing .venv.
    (repository / ".venv/bin/python").unlink()
    failed = subprocess.run(["bash", str(repository / "install.sh"), "--skip-downloads"],
                            cwd=tmp_path, env=env, capture_output=True, text=True)
    assert failed.returncode == 1 and "repair or move it aside" in failed.stderr
    assert len(log.read_text().splitlines()) == len(calls)


def test_built_distributions_exclude_local_yaml(tmp_path):
    # Test distribution packaging with synthetic local configs.
    source = tmp_path / "source"
    source.mkdir()
    for name in ("pyproject.toml", "MANIFEST.in", "__init__.py", "run.py", "README.md"):
        shutil.copy2(HERE / name, source / name)
    shutil.copytree(HERE / "core", source / "core", ignore=shutil.ignore_patterns("__pycache__"))
    config = source / "config"
    config.mkdir()
    for name in ("paper.yaml", "artifacts.example.yaml"):
        shutil.copy2(HERE / "config" / name, config / name)
    (config / "local.yaml").write_text("api_key: fake-package-secret\n")
    (config / "artifacts.local.yaml").write_text("api_key: another-fake-secret\n")
    output = tmp_path / "dist"
    script = ("from setuptools.build_meta import build_sdist, build_wheel; "
              f"build_sdist({str(output)!r}); build_wheel({str(output)!r})")
    subprocess.run([sys.executable, "-c", script], cwd=source, check=True, capture_output=True)
    with tarfile.open(next(output.glob("*.tar.gz"))) as archive:
        members = archive.getnames()
        assert not any(name.endswith(("/local.yaml", "/artifacts.local.yaml")) for name in members)
        assert any(name.endswith("/paper.yaml") for name in members)
    with zipfile.ZipFile(next(output.glob("*.whl"))) as archive:
        members = archive.namelist()
        assert "experiment/config/paper.yaml" in members
        assert not any(name.endswith(("/local.yaml", "/artifacts.local.yaml")) for name in members)
        assert all(b"fake-package-secret" not in archive.read(name) for name in members)
