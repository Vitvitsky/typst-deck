"""Модель колоды — источник истины для рендера, LLM и правок."""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
TITLE_MAX = 120
BULLET_MAX = 200
# Пределы, снятые замером вёрстки (2026-09-14, оба эталонных шаблона сошлись
# до сотой доли пункта): до них объявленная ёмкость обещала объём, который не
# помещается на страницу ни при каком читаемом кегле — правило потолка в
# tests/test_compile.py ловило переполнение у chart, table и image с крупной
# картинкой. Числа — не на глаз: рядом указано, где начинается обрез.
CHART_BULLET_MAX = 120   # колонка выводов 124×76.7 пт: 4×150 знаков вылезают на 3.80 пт
# Ячейка таблицы: запас меряется во входных данных, а не в ступенях кегля.
# Обрыв — 44 знака (8 строк × 6 ячеек): 43 ещё влезают (−4.05 пт), 44 вылезают
# (+15.52). 38 стоит примерно на 14 % ниже обрыва.
# Прежние 23 были платой за правило «пережить поднятие пола лестницы»: оно
# отменено, потому что стоило 42 % ёмкости («Выручка за IV квартал» — 21 знак),
# а вопрос «что если у шаблона шире гарнитура» честно решается сужением ячейки
# через slots и обмером корпоративного шаблона (план D), а не урезанием модели.
CELL_MAX = 38
LARGE_IMAGE_BULLETS = 900  # при image_size large: 6×200 знаков вылезают на 18.38 пт
# Единица измерения печатается в легенде графика. Предела у неё не было вовсе —
# проходила строка в 5000 знаков. Узкое место не сам график, а сторона
# dual-chart, где легенда вдвое уже: замер 2026-09-14 — 120 знаков влезают
# (−10.15 пт), 200 вылезают (+14.03); у одиночного графика запас больше
# (200 — −7.81, ломается на 500: +12.95). Берём меньшее из двух.
UNIT_MAX = 120
# Размен, о котором надо знать, ставя сюда большие числа: легенда графика живёт
# в коробке постоянной высоты (0.75 см у chart, 0.5 см у стороны dual-chart) —
# иначе её высота управляла бы бюджетом соседней колонки, и ёмкость шла бы
# зубцами. Что не уместилось в коробку, обрезается. Замер: у chart четыре имени
# по 120 знаков с единицей в 120 дают натуральные 36.49 пт при коробке 21.26 —
# видно два имени из четырёх, единицы нет вовсе; у стороны dual-chart три имени
# по 120 дают 67.06 пт при коробке 14.17 — не видно ни одного, включая первое.
# На правдоподобном содержимом (имена по 16 знаков) видно всё. То есть предел
# в 120 знаков модель пропустит, а легенда столько не покажет.
# Подпись категории под графиком. Была Title, то есть 120 знаков: одиночный
# график столько держит (24 подписи — −37.18 пт), но у стороны dual-chart
# колонка вдвое уже, и там замер 2026-09-14 даёт 60 знаков → +43.83,
# 40 → +28.23, 30 → −5.61. Предел общий на оба типа: подпись переносят из
# графика в двойной, не переписывая, и она обязана влезать там же.
CHART_LABEL_MAX = 30
# Подпись стороны dual-chart. Нельзя сузить общий Short (80) — он же у пункта
# повестки и подписи галереи. Замер 2026-09-14: обрыв на 78 знаках (78 даёт
# +9.63, 75 влезает с −1.65), и плато тянется от 40 до 75, так что 68 стоит
# примерно на 13 % ниже обрыва и далеко от его края.
# Число подписей и рядов не связывает НИ НА ОДНОМ КРАЮ, и это проверено с двух
# сторон. Сверху: 12 подписей и 3 ряда влезают, если подпись короче обрыва,
# а при подписи в 80 знаков не спасают и 2 подписи (+2.04). Снизу: одна подпись
# при двух рядах с ненулевыми значениями идёт с запасом −20.51. Поэтому резать
# их незачем — и они не урезаны.
#
# Переполнение, которое одно время приписывали «ровно одной подписи», давали
# не количества, а ВЫРОЖДЕННЫЕ ДАННЫЕ — все значения нулевые. Замер на коммите
# до правки (заголовок 120, подпись стороны 40): нули при 1, 2 и 3 подписях
# дают +3.30, при 12 подписях +14.58 — то есть с ростом числа подписей хуже,
# а не лучше. Причина в bars(): в hi и lo всегда подмешан 0, при нулях
# hi == lo, размах схлопывается, и коробка столбцов становится 2*lab
# независимо от запрошенной высоты. Починено там же, в bars() (волна 6).
SIDE_CAPTION_MAX = 68
TEMPLATE_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,40}$"
URL_MAX = 500
ASSET_NAME_MAX = 120
POSTER_EXT = (".png", ".jpg", ".jpeg", ".svg")
# схема, затем хотя бы один знак адреса; пробелы и управляющие символы запрещены
VIDEO_URL = re.compile(r"^https?://[^\s\x00-\x1f\x7f/?#][^\s\x00-\x1f\x7f]*$", re.IGNORECASE)


def new_id(prefix: str = "", n: int = 6) -> str:
    return prefix + "".join(secrets.choice(ALPHABET) for _ in range(n))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


Title = Annotated[str, Field(max_length=TITLE_MAX)]
Bullet = Annotated[str, Field(min_length=1, max_length=BULLET_MAX)]
# вывод у графика живёт в колонке шириной в треть полосы, а не во всю ширину тела
ChartBullet = Annotated[str, Field(min_length=1, max_length=CHART_BULLET_MAX)]
Short = Annotated[str, Field(max_length=80)]        # пункт повестки, подпись галереи, подпись графика
Heading = Annotated[str, Field(max_length=60)]      # заголовок блока, колонки, метрики
Cell = Annotated[str, Field(max_length=CELL_MAX)]   # ячейка таблицы
Unit = Annotated[str, Field(max_length=UNIT_MAX)]   # единица измерения в легенде
ChartLabel = Annotated[str, Field(max_length=CHART_LABEL_MAX)]  # подпись категории
SideCaption = Annotated[str, Field(max_length=SIDE_CAPTION_MAX)]  # подпись стороны dual-chart
ImageSize = Literal["small", "medium", "large"]
ChartKind = Literal["bar", "line"]

SLIDE_TYPES = ("title", "agenda", "section", "text", "image", "columns", "comparison",
               "quote", "chart", "dual-chart", "metrics", "table", "gallery", "video", "final")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SlideBase(_Strict):
    id: str = Field(default_factory=lambda: new_id("s"))
    notes: str = ""
    # Каркас: слайд сохраняет задуманный тип, но обязательные данные ещё пусты.
    # Флаг снимается сам, как только данных хватает; без флага пустой слайд — ошибка.
    placeholder: bool = False

    def _settle(self, complete: bool, message: str) -> None:
        if self.placeholder and complete:
            self.placeholder = False
        if not self.placeholder and not complete:
            raise ValueError(f"{message} (или placeholder: true, если это каркас)")


class Series(_Strict):
    name: Title
    values: list[float]


def _same_length(labels: list, series: list[Series]) -> None:
    """Общая проверка графика: значений столько же, сколько подписей.

    Минимум точек проверяет тип слайда: каркас может быть пустым, а полный
    слайд без данных — ошибка.
    """
    for s in series:
        if len(s.values) != len(labels):
            raise ValueError(f"серия «{s.name}»: {len(s.values)} значений при {len(labels)} подписях")


class Block(_Strict):
    heading: Heading = ""
    text: Annotated[str, Field(max_length=300, json_schema_extra={"minLength": 1})]


class Side(_Strict):
    heading: Heading = ""
    bullets: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(
        max_length=5, json_schema_extra={"minItems": 1})


class Metric(_Strict):
    value: Annotated[str, Field(max_length=16, json_schema_extra={"minLength": 1})]
    label: Heading = ""
    delta: Annotated[str, Field(max_length=12)] = ""


class Picture(_Strict):
    image: Annotated[str, Field(max_length=ASSET_NAME_MAX, json_schema_extra={"minLength": 1})]
    caption: Short = ""


class ChartSide(_Strict):
    caption: SideCaption = ""
    kind: ChartKind = "line"
    labels: list[ChartLabel] = Field(max_length=12, json_schema_extra={"minItems": 1})
    series: list[Series] = Field(max_length=3, json_schema_extra={"minItems": 1})
    unit: Unit = ""

    @model_validator(mode="after")
    def _lengths(self):
        _same_length(self.labels, self.series)
        return self


class TitleSlide(SlideBase):
    type: Literal["title"]
    title: Title
    subtitle: Title = ""
    # отдельные блоки, а не строки внутри подзаголовка: шаблоны размещают их сами
    author: Title = ""
    department: Title = ""

    @model_validator(mode="after")
    def _finalize(self):
        self.placeholder = False
        return self


class AgendaSlide(SlideBase):
    type: Literal["agenda"]
    title: Title = "Повестка"
    items: list[Short] = Field(max_length=7, json_schema_extra={"minItems": 3})

    @model_validator(mode="after")
    def _complete(self):
        self._settle(len(self.items) >= 3, "items: нужно минимум 3 пункта")
        return self


class SectionSlide(SlideBase):
    type: Literal["section"]
    title: Title
    subtitle: Title = ""

    @model_validator(mode="after")
    def _finalize(self):
        self.placeholder = False
        return self


class TextSlide(SlideBase):
    type: Literal["text"]
    title: Title
    bullets: list[Bullet] = Field(max_length=6, json_schema_extra={"minItems": 1})

    @model_validator(mode="after")
    def _complete(self):
        self._settle(bool(self.bullets), "bullets: нужен хотя бы один тезис")
        return self


class ImageSlide(SlideBase):
    type: Literal["image"]
    title: Title
    bullets: list[Bullet] = Field(default_factory=list, max_length=6)
    image: Annotated[str, Field(max_length=ASSET_NAME_MAX,
                                json_schema_extra={"minLength": 1})]  # без картинки бывает text, а не image
    image_size: ImageSize = "medium"
    caption: Title = ""

    @model_validator(mode="after")
    def _bullets_fit_beside_the_picture(self):
        """Крупная картинка забирает 55 % ширины, и колонке тезисов остаётся 159 пт
        вместо 209: тот же текст, что при medium помещается, при large уходит под
        обрез (замер: 6×200 знаков — на 18.38 пт ниже границы страницы, 6×150 —
        влезает). Предел здесь перекрёстный, а не в самом поле: резать bullets у
        всех размеров значило бы наказать medium и small, где всё помещается.
        """
        if self.image_size == "large":
            total = sum(len(b) for b in self.bullets)
            if total > LARGE_IMAGE_BULLETS:
                raise ValueError(
                    f"при крупной картинке (image_size «large») тезисам остаётся меньше места: "
                    f"суммарно не больше {LARGE_IMAGE_BULLETS} знаков, а их {total}. "
                    "Сократите тезисы или возьмите image_size «medium»")
        return self

    @model_validator(mode="after")
    def _complete(self):
        self._settle(bool(self.image), "image: нужна картинка")
        return self


class ColumnsSlide(SlideBase):
    type: Literal["columns"]
    title: Title
    blocks: list[Block] = Field(max_length=3, json_schema_extra={"minItems": 2})

    @model_validator(mode="after")
    def _complete(self):
        self._settle(2 <= len(self.blocks) <= 3 and all(b.text for b in self.blocks),
                     "blocks: нужно 2–3 блока с текстом")
        return self


class ComparisonSlide(SlideBase):
    type: Literal["comparison"]
    title: Title
    left: Side
    right: Side

    @model_validator(mode="after")
    def _complete(self):
        self._settle(bool(self.left.bullets) and bool(self.right.bullets),
                     "left/right: в каждой колонке нужен хотя бы один пункт")
        return self


class QuoteSlide(SlideBase):
    type: Literal["quote"]
    text: Annotated[str, Field(max_length=300, json_schema_extra={"minLength": 1})]
    author: Annotated[str, Field(max_length=120)] = ""

    @model_validator(mode="after")
    def _complete(self):
        self._settle(bool(self.text), "text: нужен текст цитаты")
        return self


class ChartSlide(SlideBase):
    type: Literal["chart"]
    title: Title
    kind: ChartKind = "line"
    labels: list[ChartLabel] = Field(max_length=24, json_schema_extra={"minItems": 1})
    series: list[Series] = Field(max_length=4, json_schema_extra={"minItems": 1})
    unit: Unit = ""
    bullets: list[ChartBullet] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def _lengths(self):
        _same_length(self.labels, self.series)
        complete = (bool(self.labels) and bool(self.series)
                    and (self.kind != "line" or len(self.labels) >= 2))
        self._settle(complete, "chart: нужны подписи и хотя бы один ряд, для линии — минимум две точки")
        return self


class DualChartSlide(SlideBase):
    type: Literal["dual-chart"]
    title: Title
    left: ChartSide
    right: ChartSide

    @model_validator(mode="after")
    def _complete(self):
        def ready(side):
            return (bool(side.labels) and bool(side.series)
                    and (side.kind != "line" or len(side.labels) >= 2))
        self._settle(ready(self.left) and ready(self.right),
                     "dual-chart: нужны подписи и хотя бы один ряд в каждой стороне, для линии — минимум две точки")
        return self


class MetricsSlide(SlideBase):
    type: Literal["metrics"]
    title: Title
    items: list[Metric] = Field(max_length=4, json_schema_extra={"minItems": 2})

    @model_validator(mode="after")
    def _complete(self):
        self._settle(len(self.items) >= 2 and all(m.value for m in self.items),
                     "items: нужно 2–4 показателя со значением")
        return self


class TableSlide(SlideBase):
    type: Literal["table"]
    title: Title
    header: list[Annotated[str, Field(max_length=40)]] = Field(
        max_length=6, json_schema_extra={"minItems": 2})
    rows: list[list[Cell]] = Field(max_length=8, json_schema_extra={"minItems": 1})

    @model_validator(mode="after")
    def _rows(self):
        for i, row in enumerate(self.rows, 1):
            if len(row) != len(self.header):
                raise ValueError(f"строка {i}: {len(row)} ячеек при {len(self.header)} колонках шапки")
        self._settle(len(self.header) >= 2 and bool(self.rows),
                     "table: нужны минимум две колонки в шапке и хотя бы одна строка")
        return self


class GallerySlide(SlideBase):
    type: Literal["gallery"]
    title: Title
    images: list[Picture] = Field(max_length=4, json_schema_extra={"minItems": 2})

    @model_validator(mode="after")
    def _complete(self):
        self._settle(len(self.images) >= 2 and all(p.image for p in self.images),
                     "images: нужно минимум две картинки")
        return self


class VideoSlide(SlideBase):
    type: Literal["video"]
    title: Title
    # ссылка на ролик на внешней платформе (ADR 0022): в PDF и PPTX — обложка с этой ссылкой
    url: Annotated[str, Field(max_length=URL_MAX, json_schema_extra={"minLength": 1})]
    poster: Annotated[str, Field(max_length=ASSET_NAME_MAX)] = ""  # ассет-картинка обложки
    caption: Annotated[str, Field(max_length=120)] = ""

    @field_validator("url", mode="before")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @model_validator(mode="after")
    def _link(self):
        """Ссылка уходит в PDF и PPTX живой ссылкой, поэтому схема проверяется здесь."""
        if self.url:
            if not self.url.lower().startswith(("http://", "https://")):
                raise ValueError("url: ссылка должна начинаться с http:// или https://")
            if not VIDEO_URL.match(self.url):
                # пустышка «https://» дала бы мёртвую ссылку, а управляющий символ
                # роняет экспорт PPTX (lxml не пишет его в XML); правило — как в editors.js
                raise ValueError("url: нужна ссылка на ролик целиком, без пробелов")
        if self.poster and not self.poster.lower().endswith(POSTER_EXT):
            raise ValueError(f"poster: нужна картинка ({', '.join(POSTER_EXT)}), а не «{self.poster}»")
        self._settle(bool(self.url), "url: нужна ссылка на ролик")
        return self


class FinalSlide(SlideBase):
    type: Literal["final"]
    title: Title = "Спасибо"
    contact: Title = ""

    @model_validator(mode="after")
    def _finalize(self):
        self.placeholder = False
        return self


Slide = Annotated[
    Union[TitleSlide, AgendaSlide, SectionSlide, TextSlide, ImageSlide, ColumnsSlide,
          ComparisonSlide, QuoteSlide, ChartSlide, DualChartSlide, MetricsSlide,
          TableSlide, GallerySlide, VideoSlide, FinalSlide],
    Field(discriminator="type"),
]
SlideAdapter: TypeAdapter = TypeAdapter(Slide)


def slide_schema(skeleton: bool = False) -> dict:
    """JSON Schema слайдов; в режиме каркаса без минимальных количеств.

    Минимумы остаются в схеме полного слайда (по ним же сверяет тесты вёрстки),
    а каркасу пустые обязательные данные разрешены — их проверяет валидатор
    после разбора, с оговоркой placeholder.
    """
    schema = SlideAdapter.json_schema()
    if not skeleton:
        return schema

    def strip(node):
        if isinstance(node, dict):
            node.pop("minItems", None)
            node.pop("minLength", None)
            for value in node.values():
                strip(value)
        elif isinstance(node, list):
            for value in node:
                strip(value)

    strip(schema)
    return schema


class Deck(_Strict):
    id: str = Field(default_factory=lambda: new_id("", 12))
    title: Title = "Презентация"
    template: str = Field(default="default", pattern=TEMPLATE_PATTERN)
    slides: list[Slide] = Field(default_factory=list)
    version: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def index_of(self, slide_id: str) -> int:
        for i, s in enumerate(self.slides):
            if s.id == slide_id:
                return i
        raise KeyError(slide_id)

    def find(self, slide_id: str):
        return self.slides[self.index_of(slide_id)]

    def apply_patch(self, slide_id: str, patch: dict):
        """Меняет отдельные поля слайда; тип и id неизменяемы."""
        i = self.index_of(slide_id)
        old = self.slides[i]
        if "type" in patch and patch["type"] != old.type:
            raise ValueError("тип слайда нельзя менять патчем; удалите слайд и добавьте новый")
        if "id" in patch and patch["id"] != old.id:
            raise ValueError("id слайда нельзя менять")
        new = SlideAdapter.validate_python(old.model_dump() | patch)
        self.slides[i] = new
        return new

    def add_slide(self, data: dict, after: str | None = None):
        slide = SlideAdapter.validate_python(data)
        pos = len(self.slides) if after is None else self.index_of(after) + 1
        self.slides.insert(pos, slide)
        return slide

    def remove_slide(self, slide_id: str) -> None:
        del self.slides[self.index_of(slide_id)]

    def move_slide(self, slide_id: str, to_index: int) -> None:
        s = self.slides.pop(self.index_of(slide_id))
        self.slides.insert(max(0, min(to_index, len(self.slides))), s)
