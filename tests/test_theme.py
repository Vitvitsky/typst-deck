import json

import pytest

from tests.conftest import ROOT, TEMPLATE_DIR, make_pptx_template
from typst_deck.pptx import MappingError, load_mapping
from typst_deck.theme import Theme, ThemeError, load_theme, resolve_tokens


def make_dir(tmp_path, theme=None, meta=None):
    d = tmp_path / "tpl"
    d.mkdir()
    (d / "deck.typ").write_text("// stub")
    cfg = {"name": "Т"}
    if theme is not None:
        (d / "theme.json").write_text(json.dumps(theme))
        cfg["theme"] = "theme.json"
    if meta:
        cfg.update(meta)
    (d / "template.json").write_text(json.dumps(cfg, ensure_ascii=False))
    return d


def test_theme_is_optional(tmp_path):
    d = make_dir(tmp_path)
    assert load_theme(d, json.loads((d / "template.json").read_text())) is None


def test_theme_loads_colors_and_palette(tmp_path):
    d = make_dir(tmp_path, {"colors": {"accent": "#FFDE00", "palette": ["#FFDE00", "#1E1E1E"]}})
    theme = load_theme(d, {"theme": "theme.json"})
    assert theme.colors["accent"] == "#FFDE00"
    assert theme.colors["palette"] == ["#FFDE00", "#1E1E1E"]


@pytest.mark.parametrize("color", ["FFDE00", "#FFDE0", "#GGGGGG", ["#FFDE00", "red"], []])
def test_theme_rejects_bad_colors(tmp_path, color):
    d = make_dir(tmp_path, {"colors": {"accent": color}})
    with pytest.raises(ThemeError) as e:
        load_theme(d, {"theme": "theme.json"})
    assert "accent" in str(e.value)


def test_theme_path_stays_inside_template(tmp_path):
    with pytest.raises(ThemeError) as e:
        load_theme(tmp_path, {"theme": "../theme.json"})
    assert "theme" in str(e.value)


def test_theme_missing_file(tmp_path):
    d = make_dir(tmp_path, meta={"theme": "theme.json"})
    with pytest.raises(ThemeError) as e:
        load_theme(d, {"theme": "theme.json"})
    assert "нет файла" in str(e.value)


def test_resolve_tokens_keeps_plain_values_and_resolves_palette():
    theme = Theme.model_validate({"colors": {"accent": "#FFDE00", "palette": ["#FFDE00", "#1E1E1E"]}})
    raw = {"text": {"size": 24, "bullet": "$accent"}, "chart": {"palette": "$palette"}}
    assert resolve_tokens(raw, theme) == {
        "text": {"size": 24, "bullet": "FFDE00"},
        "chart": {"palette": ["FFDE00", "1E1E1E"]},
    }


def test_resolve_tokens_requires_theme():
    with pytest.raises(ThemeError) as e:
        resolve_tokens("$accent", None)
    assert "файл оформления" in str(e.value)


def add_theme(d, colors):
    meta = json.loads((d / "template.json").read_text())
    meta["theme"] = "theme.json"
    (d / "template.json").write_text(json.dumps(meta, ensure_ascii=False))
    (d / "theme.json").write_text(json.dumps({"colors": colors}))


def test_pptx_mapping_resolves_color_tokens(tmp_path):
    def edit(m):
        m["text"]["bullet"] = "$accent"
        m["chart"]["palette"] = "$palette"

    d = make_pptx_template(tmp_path, "tokens", mapping_edit=edit)
    add_theme(d, {"accent": "#FFDE00", "palette": ["#FFDE00", "#1E1E1E"]})
    m = load_mapping(d, "pptx.json")
    assert m.text.bullet == "FFDE00"
    assert m.chart.palette == ["FFDE00", "1E1E1E"]


def test_pptx_mapping_reports_unknown_color_token(tmp_path):
    d = make_pptx_template(tmp_path, "unknown", mapping_edit=lambda m: m["text"].update({"bullet": "$nope"}))
    add_theme(d, {"accent": "#FFDE00"})
    with pytest.raises(MappingError) as e:
        load_mapping(d, "pptx.json")
    assert "nope" in str(e.value)


def test_pptx_mapping_token_without_theme_file_is_an_error(tmp_path):
    d = make_pptx_template(tmp_path, "notheme", mapping_edit=lambda m: m["text"].update({"bullet": "$accent"}))
    with pytest.raises(MappingError) as e:
        load_mapping(d, "pptx.json")
    assert "файл оформления" in str(e.value)


@pytest.mark.parametrize("tdir", [TEMPLATE_DIR, ROOT / "templates" / "dark"], ids=["default", "dark"])
def test_reference_templates_declare_theme(tdir):
    meta = json.loads((tdir / "template.json").read_text())
    theme = load_theme(tdir, meta)
    assert {"paper", "ink", "accent", "muted", "negative", "palette"} <= set(theme.colors)
