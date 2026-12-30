import os
from pathlib import Path

import pytest

from typst_deck.config import Settings, get_settings


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Локальный .env не должен влиять на тесты или попадать в отчёт pytest."""
    monkeypatch.chdir(tmp_path)


def test_defaults(monkeypatch):
    for k in list(os.environ):
        if k.startswith("TYPST_DECK_") or k.startswith("DEEPSEEK_"):
            monkeypatch.delenv(k)
    s = get_settings()
    assert s.typst_bin == "typst"
    assert s.llm_tool_mode == "tools"
    assert s.llm_api_key == ""


def test_deepseek_synonyms(monkeypatch):
    monkeypatch.delenv("TYPST_DECK_LLM_API_KEY", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-x")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-chat")
    s = get_settings()
    assert s.llm_api_key == "sk-x"
    assert s.llm_model == "deepseek-chat"
    assert s.llm_api_base == "https://api.deepseek.com"


def test_prefix_wins(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-x")
    monkeypatch.setenv("TYPST_DECK_LLM_API_KEY", "sk-y")
    assert get_settings().llm_api_key == "sk-y"


def test_templates_dirs_is_path_like(monkeypatch):
    monkeypatch.setenv("TYPST_DECK_TEMPLATES_DIR", "/app/templates:/private")
    assert [str(p) for p in get_settings().templates_dirs] == ["/app/templates", "/private"]
    monkeypatch.delenv("TYPST_DECK_TEMPLATES_DIR")
    assert [str(p) for p in get_settings().templates_dirs] == ["templates"]


def test_logging_defaults(monkeypatch):
    monkeypatch.delenv("TYPST_DECK_LOG_LEVEL", raising=False)
    monkeypatch.delenv("TYPST_DECK_LOG_FORMAT", raising=False)
    s = get_settings()
    assert s.log_level == "INFO"
    assert s.log_format == "text"


def test_logging_from_env(monkeypatch):
    monkeypatch.setenv("TYPST_DECK_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("TYPST_DECK_LOG_FORMAT", "json")
    s = get_settings()
    assert s.log_level == "DEBUG"
    assert s.log_format == "json"


def test_template_aliases_parse():
    s = Settings(_env_file=None, template_aliases=" lmru-hr:lemana-tech , a:b ,")
    assert s.template_alias_map == {"lmru-hr": "lemana-tech", "a": "b"}
    assert Settings(_env_file=None).template_alias_map == {}


def test_template_aliases_refuse_a_malformed_pair():
    with pytest.raises(ValueError, match="старый:новый"):
        Settings(_env_file=None, template_aliases="lmru-hr").template_alias_map
