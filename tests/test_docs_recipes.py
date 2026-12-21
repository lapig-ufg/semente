"""Doc snippets that must keep running as written (EN and PT): the pin recipe and the custom provider app."""

import re
import shutil
import sys
from pathlib import Path

import pytest
import yaml

import semente.configs.prompts as prompts_module
from semente.property_sources import registry

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
FEATURE_CRUD = ROOT / "examples" / "feature-crud"
DOC_FILES = ["guide", "pt/guide"]


def python_blocks(path):
    return [b for lang, b in re.findall(r"```(\w+)\n(.*?)```", path.read_text(encoding="utf-8"), re.S) if lang == "python"]


def block_with(path, needle):
    return next(b for b in python_blocks(path) if needle in b)


@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setattr(registry, "_factories", dict(registry._factories))
    monkeypatch.setattr(registry, "_instances", {})
    monkeypatch.setattr(prompts_module, "_prompts_dir_override", prompts_module._prompts_dir_override)
    monkeypatch.setattr(sys, "path", list(sys.path))
    before = set(sys.modules)
    prompts_module._load_yaml.cache_clear()
    yield
    for name in set(sys.modules) - before:
        if name == "domain" or name.startswith("domain."):
            del sys.modules[name]
    prompts_module._load_yaml.cache_clear()
    from semente.features import geo_files, manager

    geo_files._geo_files.clear()
    manager._manager = None


def run_recipe(md, capsys):
    exec(block_with(DOCS / md / "channels.md", "extract_message_content(message, pin)"), {})
    return capsys.readouterr().out


@pytest.mark.parametrize("md", DOC_FILES)
def test_pin_recipe_runs_in_the_feature_crud_example(md, monkeypatch, capsys, clean):
    monkeypatch.chdir(FEATURE_CRUD)
    out = run_recipe(md, capsys)
    assert 'feature_type="farm"' in out and 'source="plots"' in out and "latitude=-16.6" in out
    assert out.startswith("I sent a location pin")


@pytest.mark.parametrize("md", DOC_FILES)
def test_pin_recipe_uses_the_language_of_a_pt_app(md, tmp_path, monkeypatch, capsys, clean):
    app = tmp_path / "app"
    shutil.copytree(FEATURE_CRUD, app, ignore=shutil.ignore_patterns("logs", "tmp", "__pycache__"))
    manifest = yaml.safe_load((app / "semente.yaml").read_text())
    manifest["language"] = "pt"
    (app / "semente.yaml").write_text(yaml.safe_dump(manifest))
    (app / "prompts" / "pt").mkdir(parents=True)
    (app / "prompts" / "pt" / "hooks.yml").write_text(yaml.safe_dump({"whatsapp": {
        "location_pin_default": "Quero cadastrar em Lat: {latitude} Long: {longitude}.",
        "location_pin_feature": "Cadastre \"{feature_type}\" em {latitude:.1f},{longitude:.1f} via {source}.",
    }}), encoding="utf-8")
    monkeypatch.chdir(app)
    out = run_recipe(md, capsys)
    assert out.strip() == 'Cadastre "farm" em -16.6,-49.2 via plots.'


@pytest.mark.parametrize("md", DOC_FILES)
def test_custom_provider_docs_make_a_runnable_app(md, tmp_path, monkeypatch, clean):
    import semente.core.harness as harness_module
    from semente.backends.base import AgentInput
    from semente.models import registry as model_registry

    path = DOCS / md / "models.md"
    (tmp_path / "domain").mkdir()
    (tmp_path / "domain" / "upper.py").write_text(block_with(path, "# domain/upper.py"), encoding="utf-8")
    (tmp_path / "domain" / "__init__.py").write_text(block_with(path, "# domain/__init__.py"), encoding="utf-8")
    manifest_yaml = next(
        b for lang, b in re.findall(r"```(\w+)\n(.*?)```", path.read_text(encoding="utf-8"), re.S)
        if lang == "yaml" and b.startswith("engine: bare")
    )
    (tmp_path / "semente.yaml").write_text("name: shout\n" + manifest_yaml, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(model_registry, "_registered", dict(model_registry._registered))
    harness = harness_module.build_harness(str(tmp_path / "semente.yaml"))
    assert harness.agent.run(AgentInput(text="ola mundo")).content == "[shout-1] OLA MUNDO"


@pytest.mark.parametrize("md", DOC_FILES)
def test_by_user_evaluator_docs_example(md):
    import asyncio

    from semente.backends.base import AgentInput
    from semente.models import RoutingContext, get_evaluator, routing

    path = DOCS / md / "models.md"
    saved = dict(routing._evaluators)
    try:
        exec(block_with(path, "@complexity_evaluator(\"by_user\")"), {})
        options = next(
            yaml.safe_load(b)["models"]["router"]["options"]
            for lang, b in re.findall(r"```(\w+)\n(.*?)```", path.read_text(encoding="utf-8"), re.S)
            if lang == "yaml" and "by_user" in b
        )
        ev = get_evaluator("by_user", **options)
        ctx = lambda uid: RoutingContext.from_input(AgentInput(text="x", user_id=uid))
        assert (ev.evaluate(ctx("ana")), ev.evaluate(ctx("zed"))) == ("heavy", "primary")
        with pytest.raises(ValueError, match=r"models\.router\.options.*list of strings"):
            get_evaluator("by_user", vip_users="ana")
    finally:
        routing._evaluators.clear()
        routing._evaluators.update(saved)
