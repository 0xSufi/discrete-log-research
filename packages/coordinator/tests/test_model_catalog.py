from dlog_research.model_catalog import ModelCatalog, build


def entry(slug, created, open_weight=False, name=None, hf=None):
    return {"id": slug, "name": name or f"Lab: {slug.split('/')[1]}", "created": created, "is_open_weight": open_weight, "hugging_face_id": hf}


def test_build_flags_newest_lab_models_and_reads_sizes():
    models = build([
        entry("anthropic/claude-opus-5.5", 300, name="Anthropic: Claude Opus 5.5"),
        entry("anthropic/claude-opus-5.5:batch", 300),
        entry("~anthropic/claude-opus-latest", 301),
        entry("deepseek/deepseek-v4-pro-0813", 250, True),
        entry("qwen/qwen3.8-2.4t-a95b", 200, True),
        entry("amazon/ergo-1.0", 290, True),
        entry("someone/tiny-model", 100, True),
    ])
    by_id = {m["id"]: m for m in models}
    assert set(by_id) == {"claude-opus-5.5", "deepseek-v4-pro-0813", "qwen3.8-2.4t-a95b", "ergo-1.0", "tiny-model"}
    assert by_id["claude-opus-5.5"]["name"] == "Claude Opus 5.5" and by_id["claude-opus-5.5"]["popular"]
    assert by_id["claude-opus-5.5"]["size"] is None  # closed models have no published size
    assert by_id["qwen3.8-2.4t-a95b"]["size"] == "2.4T-A95B"
    assert by_id["ergo-1.0"]["size"] == "1.1T-A55B"
    assert not by_id["deepseek-v4-pro-0813"].get("popular")  # dated snapshot: searchable, not featured
    assert not by_id["tiny-model"].get("popular")  # not one of the major labs
    assert models[0]["vendor"] == "Anthropic"


def test_catalog_without_directory_serves_builtin_list(monkeypatch, tmp_path):
    monkeypatch.setenv("DLOG_MODEL_DIRECTORY", "")
    result = ModelCatalog(tmp_path / "m.json").get()
    assert result["source"] == "built-in list" and any(m["id"] == "claude-opus-5.5" for m in result["models"])


def test_models_endpoint(app_client):
    assert app_client.get("/api/models").json()["models"]
