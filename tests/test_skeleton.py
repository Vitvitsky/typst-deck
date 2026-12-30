import json
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from tests.conftest import ROOT, TEMPLATE_DIR, requires_typst
from typst_deck.llm.client import Completion, ToolCall
from typst_deck.llm.tools import tool_specs
from typst_deck.model import Deck, SlideAdapter, slide_schema
from typst_deck.render import compile_deck, render_typ


SKELETON_SLIDES = [
    {"type": "title", "title": "Идея", "subtitle": "Коротко"},
    {"type": "agenda", "title": "Повестка", "items": [], "placeholder": True},
    {"type": "section", "title": "Раздел"},
    {"type": "text", "title": "Тезис", "bullets": [], "placeholder": True},
    {"type": "image", "title": "Картинка", "bullets": ["одна мысль"], "image": "", "placeholder": True},
    {"type": "columns", "title": "Колонки",
     "blocks": [{"heading": "А", "text": ""}, {"heading": "Б", "text": ""}], "placeholder": True},
    {"type": "comparison", "title": "Сравнение",
     "left": {"heading": "А", "bullets": []}, "right": {"heading": "Б", "bullets": []}, "placeholder": True},
    {"type": "quote", "text": "", "placeholder": True},
    {"type": "chart", "title": "График", "labels": [], "series": [], "placeholder": True},
    {"type": "dual-chart", "title": "Два графика",
     "left": {"labels": [], "series": []}, "right": {"labels": [], "series": []}, "placeholder": True},
    {"type": "metrics", "title": "Метрики", "items": [], "placeholder": True},
    {"type": "table", "title": "Таблица", "header": [], "rows": [], "placeholder": True},
    {"type": "gallery", "title": "Галерея", "images": [], "placeholder": True},
    {"type": "video", "title": "Видео", "url": "", "placeholder": True},
    {"type": "final", "title": "Спасибо"},
]


def test_placeholder_slides_accept_empty_data():
    deck = Deck(title="Каркас", slides=SKELETON_SLIDES)
    assert len(deck.slides) == 15
    assert sum(s.placeholder for s in deck.slides) == 12
    assert not any(s.placeholder for s in deck.slides if s.type in ("title", "section", "final"))


def test_filling_clears_placeholder():
    chart = SlideAdapter.validate_python(
        {"type": "chart", "title": "x", "labels": [], "series": [], "placeholder": True})
    assert chart.placeholder
    filled = SlideAdapter.validate_python(
        chart.model_dump() | {"labels": ["A"], "series": [{"name": "s", "values": [1]}], "kind": "bar"})
    assert filled.placeholder is False

    text = SlideAdapter.validate_python(
        {"type": "text", "title": "x", "bullets": [], "placeholder": True})
    assert text.placeholder
    text = SlideAdapter.validate_python(text.model_dump() | {"bullets": ["одна мысль"]})
    assert text.placeholder is False


def test_placeholder_still_requires_required_fields():
    with pytest.raises(ValidationError):
        SlideAdapter.validate_python({"type": "chart", "title": "x", "placeholder": True})


def test_partial_placeholder_keeps_flag():
    chart = SlideAdapter.validate_python(
        {"type": "chart", "title": "x", "labels": ["A"], "series": [], "placeholder": True})
    assert chart.placeholder
    table = SlideAdapter.validate_python(
        {"type": "table", "title": "x", "header": ["A", "B"], "rows": [], "placeholder": True})
    assert table.placeholder


def test_schema_minima_are_in_full_and_removed_for_skeleton():
    full = json.dumps(slide_schema(), ensure_ascii=False)
    skel = json.dumps(slide_schema(skeleton=True), ensure_ascii=False)
    assert '"minItems": 3' in full and '"minItems": 1' in full
    assert "minItems" not in skel and "minLength" not in skel
    assert "minItems" not in json.dumps(tool_specs(skeleton=True), ensure_ascii=False)


def test_render_typ_gallery_placeholder_has_no_dummy_image():
    deck = Deck(title="Каркас", slides=[
        {"type": "gallery", "title": "Галерея", "images": [], "placeholder": True}])
    typ, warnings = render_typ(deck, set())
    assert "images: ()" in typ and not warnings


@requires_typst
@pytest.mark.parametrize("tdir", [TEMPLATE_DIR, ROOT / "templates" / "dark"], ids=["default", "dark"])
def test_placeholder_deck_compiles_into_one_page_per_slide(deck_dir, tdir):
    deck = Deck(title="Каркас", slides=SKELETON_SLIDES)
    result = compile_deck(deck, deck_dir, tdir)
    assert len(result.svgs) == len(deck.slides)


async def test_agent_create_skeleton_and_fill(client, fake_llm):
    fake_llm._queue.extend([
        Completion(tool_calls=[ToolCall("c1", "set_deck", {"title": "Каркас", "slides": [
            {"type": "chart", "title": "Выручка", "labels": [], "series": [], "placeholder": True},
            {"type": "text", "title": "Вывод", "bullets": ["Короткая мысль"]},
        ]})]),
        Completion(tool_calls=[ToolCall("c2", "finish", {"summary": "Каркас готов"})]),
    ])
    r = await client.post("/api/agent/create_deck", json={
        "brief": "Сделай каркас", "skeleton": True, "wait_seconds": 30})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["skeleton"] is True and j["placeholder_count"] == 1
    assert "Режим каркаса" in fake_llm.calls[0][0]["content"]
    did = j["deck_id"]
    deck = client.app.state.store.load(did)
    chart = deck.slides[0]
    assert chart.placeholder is True

    fake_llm._queue.extend([
        Completion(tool_calls=[ToolCall("f1", "update_slide", {
            "slide_id": chart.id,
            "patch": {"labels": ["Центр", "Север"],
                      "series": [{"name": "млн", "values": [42, 17]}], "kind": "bar"}})]),
        Completion(tool_calls=[ToolCall("f2", "finish", {"summary": "Наполнено"})]),
    ])
    r = await client.post("/api/agent/fill_deck", json={"deck_id": did, "wait_seconds": 30})
    assert r.status_code == 200, r.text
    assert r.json()["skeleton"] is False and r.json()["placeholder_count"] == 0
    deck = client.app.state.store.load(did)
    assert deck.slides[0].placeholder is False
    assert deck.slides[0].labels == ["Центр", "Север"]
    assert any("Наполни презентацию" in m.get("content", "")
               for m in client.app.state.store.read_chat(did) if m["role"] == "user")


async def test_pptx_is_refused_until_skeleton_is_filled(pptx_client):
    store = pptx_client.app.state.store
    deck = store.create(Deck(title="Каркас", template="withpptx", slides=[
        {"type": "chart", "title": "График", "labels": [], "series": [], "placeholder": True}]))
    j = (await pptx_client.get(f"/api/decks/{deck.id}")).json()
    assert j["skeleton"] is True and j["placeholder_count"] == 1 and j["pptx_url"] is None
    r = await pptx_client.get(f"/api/decks/{deck.id}/deck.pptx")
    assert r.status_code == 409 and "каркас" in r.json()["error"]["message"]


async def test_skeleton_controls_are_wired(client):
    assert 'id="skeleton"' in (await client.get("/")).text
    assert 'id="skeleton-bar"' in (await client.get("/d/x")).text
    js = (await client.get("/static/deck.js")).text
    assert "/fill" in js and "Наполнить по контексту" in js


@pytest.mark.parametrize("operation", ["set_deck", "add_slide", "remove_slide", "move_slide", "set_template"])
async def test_fill_rejects_structural_calls_atomically(client: Any, fake_llm: Any, operation: str) -> None:
    store = client.app.state.store
    deck = store.create(Deck(slides=SKELETON_SLIDES))
    original = store.load(deck.id)
    fake_llm.complete = AsyncMock(wraps=fake_llm.complete)
    fake_llm._queue.append(Completion(tool_calls=[
        ToolCall("1", "update_slide", {"slide_id": deck.slides[0].id, "patch": {"title": "Изменено"}}),
        ToolCall("2", operation, {"title": "Новая", "slides": [{"type": "final"}]}),
    ]))
    response = await client.post("/api/agent/fill_deck", json={"deck_id": deck.id})
    assert response.json()["status"] == "failed"
    assert "update_slide" in response.json()["last_error"]
    assert {t["function"]["name"] for t in fake_llm.complete.call_args.args[1]} == {"update_slide", "finish"}
    assert store.load(deck.id) == original


async def test_fill_checks_structure_before_saving(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from typst_deck.llm.agent import Outcome

    async def reorder(llm: Any, deck: Deck, *args: Any, **kwargs: Any) -> Outcome:
        deck.slides.reverse()
        return Outcome("Готово", True, [], deck)

    monkeypatch.setattr("typst_deck.service.run_agent", reorder)
    store = client.app.state.store
    deck = store.create(Deck(slides=SKELETON_SLIDES))
    original = store.load(deck.id)
    response = await client.post("/api/agent/fill_deck", json={"deck_id": deck.id})
    assert response.json()["status"] == "failed"
    assert "структуру" in response.json()["last_error"]
    assert store.load(deck.id) == original
