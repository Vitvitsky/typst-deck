"""Файл оформления шаблона: именованные цвета и подстановка их в pptx.json.

Первый срез подпроекта 2 (ADR 0025): цвета шаблона объявляются один раз в
theme.json, Typst читает их сам, а сопоставление PowerPoint ссылается на них
как "$имя". Файл необязателен: без него шаблон работает как раньше.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .render import inside_template

HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
TOKEN = re.compile(r"^\$([A-Za-z0-9_-]+)$")
NAME = re.compile(r"^[A-Za-z0-9_-]+$")


class ThemeError(ValueError):
    """Файл оформления отсутствует или не годится; текст — для человека."""


class Theme(BaseModel):
    # Будущие разделы (шрифты, кегли, графика) добавляются сюда; неизвестные
    # ключи верхнего уровня не ломают шаблон, сервис их просто не читает.
    model_config = ConfigDict(extra="allow")
    colors: dict[str, str | list[str]] = Field(default_factory=dict)

    @field_validator("colors")
    @classmethod
    def _valid_colors(cls, value: dict[str, str | list[str]]) -> dict[str, str | list[str]]:
        for name, color in value.items():
            if not NAME.fullmatch(name):
                raise ValueError(f"цвет «{name}»: имя только из латиницы, цифр, «_» и «-»")
            if isinstance(color, list):
                if not color:
                    raise ValueError(f"цвет «{name}»: пустой список")
                bad = [c for c in color if not isinstance(c, str) or not HEX.fullmatch(c)]
            else:
                bad = [] if isinstance(color, str) and HEX.fullmatch(color) else [color]
            if bad:
                raise ValueError(f"цвет «{name}»: нужен #RRGGBB, а не {bad[0]!r}")
        return value


def load_theme(template_dir: Path, meta: dict) -> Theme | None:
    """Файл оформления из template.json (поле theme); None — поле не задано."""
    rel = meta.get("theme")
    if rel is None:
        return None
    try:
        path = inside_template(template_dir, rel, "theme")
    except ValueError as e:
        raise ThemeError(str(e)) from None
    if not path.is_file():
        raise ThemeError(f"theme: нет файла {rel}")
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ThemeError(f"{rel} не читается: {e}") from None
    if not isinstance(raw, dict):
        raise ThemeError(f"{rel}: ожидается JSON-объект")
    try:
        return Theme.model_validate(raw)
    except ValidationError as e:
        raise ThemeError(f"{rel}: " + "; ".join(
            f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())) from None


def load_template_theme(template_dir: Path) -> tuple[Theme | None, str | None]:
    """Тема шаблона для pptx.py: (тема, причина), если файл не задан или плох."""
    try:
        meta = json.loads((Path(template_dir) / "template.json").read_text())
    except (OSError, ValueError):
        meta = {}
    if not isinstance(meta, dict) or "theme" not in meta:
        return None, None
    try:
        return load_theme(template_dir, meta), None
    except ThemeError as e:
        return None, str(e)


def resolve_tokens(value, theme: Theme | None, where: str = "pptx"):
    """Подставляет "$имя" цветом из theme.json; остальные значения не трогает.

    Цвет в pptx.json — hex без «#», поэтому решётка снимается. Список цветов
    (палитра) можно сослаться как на одно имя: "$palette" → список hex.
    """
    if isinstance(value, str):
        m = TOKEN.fullmatch(value)
        if not m:
            return value
        name = m.group(1)
        if theme is None:
            raise ThemeError(f"{where}: ссылка «{value}» на цвет, но файл оформления не задан в template.json")
        if name not in theme.colors:
            raise ThemeError(f"{where}: цвет «{name}» не объявлен в файле оформления")
        color = theme.colors[name]
        if isinstance(color, list):
            return [c.lstrip("#") for c in color]
        return color.lstrip("#")
    if isinstance(value, list):
        return [resolve_tokens(x, theme, where) for x in value]
    if isinstance(value, dict):
        return {k: resolve_tokens(v, theme, where) for k, v in value.items()}
    return value
