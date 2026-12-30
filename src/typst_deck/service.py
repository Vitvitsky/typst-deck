"""Операции над колодой, общие для веб-интерфейса и агентского API."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

from pydantic import ValidationError

from .api.common import ApiError, not_found
from .config import Settings
from .contract import write_sample_assets
from .extract import UnsupportedFile, extract
from .jobs import Job, JobConflict, JobRegistry
from .llm.agent import run_agent
from .llm.client import LLM
from .llm.tools import format_validation
from .logs import log_event
from .model import SLIDE_TYPES, Deck, utcnow
from .pptx import MappingError, export_pptx
from . import render as render_mod
from .render import CompileError, CompileResult, compile_deck, compile_pdf, page_size
from .slots import apply_to_schema, check_deck, deck_violations, first_few
from .store import ASSET_EXT, DeckNotFound, DeckStore
from .templates import SAMPLE_DECK, TemplateBroken, TemplateInfo, TemplateNotFound, TemplateRegistry

# (имя, байты, извлечённый текст или None для картинок)
IngestedFile = tuple[str, bytes, str | None]

# Сообщение кнопки «Наполнить по контексту»: агент заполняет пустые данные
# каркаса, сохраняя структуру, порядок и типы слайдов.
FILL_MESSAGE = (
    "Наполни презентацию «{title}» содержанием из этого разговора и загруженных "
    "пользователем материалов. Сохрани структуру, порядок и типы слайдов. "
    "У слайдов с placeholder: true заполни обязательные поля реальными данными; "
    "у остальных добавь конкретные цифры, факты и заметки для выступающего там, "
    "где это подтверждают материалы. Не выдумывай числа, факты, источники и "
    "ссылки; допущения помечай явно. Когда закончишь, вызови finish с коротким итогом."
)

log = logging.getLogger(__name__)


# путь шаблона → (time.monotonic(), отпечаток): обход канона — сотни файлов, а
# свежесть сборки проверяется на каждый опрос страницы и на каждую колоду списка
FINGERPRINTS: dict[str, tuple[float, str]] = {}


def template_fingerprint(path: Path, ttl: float = 10.0) -> str:
    """Отпечаток файлов шаблона: число, сумма размеров и последний mtime файлов и
    каталогов. Канон
    примонтирован вживую и правится без рестарта; .git пропускается — его файлы
    меняются от git status и fetch, а не от правки шаблона."""
    key = str(path)
    hit = FINGERPRINTS.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    n = size = newest = 0
    for root, dirs, files in os.walk(path, followlinks=True):
        dirs[:] = [d for d in dirs if d != ".git"]
        try:  # mtime каталога ловит переименование и удаление файла
            newest = max(newest, os.stat(root).st_mtime_ns)
        except OSError:
            pass
        for f in files:
            try:
                st = os.stat(os.path.join(root, f))
            except OSError:
                continue
            n, size, newest = n + 1, size + st.st_size, max(newest, st.st_mtime_ns)
    fp = f"{n}:{size}:{newest}"
    FINGERPRINTS[key] = (time.monotonic(), fp)
    return fp


def _fields(e: ValidationError) -> list[dict]:
    """Ошибки pydantic по путям колоды: slides.2.title, а не slides.2.text.title —
    тег типа в loc дискриминированного союза агенту ничего не говорит."""
    out = []
    for err in e.errors():
        loc = list(err["loc"])
        if len(loc) > 2 and loc[0] == "slides" and loc[2] in SLIDE_TYPES:
            del loc[2]
        f = {"path": ".".join(str(x) for x in loc), "message": err["msg"]}
        ctx = err.get("ctx") or {}
        limit = ctx.get("max_length")
        if limit is not None:
            f["limit"] = limit
            if isinstance(err.get("input"), (str, list)):
                f["actual"] = len(err["input"])
        out.append(f)
    return out


def _picture_refs(deck: Deck) -> list[tuple[str, str]]:
    """(путь поля, имя картинки) по всем полям-картинкам колоды."""
    out = []
    for i, s in enumerate(deck.slides):
        if s.type == "image" and s.image:
            out.append((f"slides.{i}.image", s.image))
        elif s.type == "gallery":
            out += [(f"slides.{i}.images.{j}.image", p.image) for j, p in enumerate(s.images) if p.image]
        elif s.type == "video" and s.poster:
            out.append((f"slides.{i}.poster", s.poster))
    return out


def _set_pictures(deck: Deck, aids: dict[str, str]) -> None:
    """Имена файлов агента → id картинок колоды (store.add_asset даёт свои имена)."""
    for s in deck.slides:
        if s.type == "image":
            s.image = aids.get(s.image, s.image)
        elif s.type == "gallery":
            for p in s.images:
                p.image = aids.get(p.image, p.image)
        elif s.type == "video" and s.poster:
            s.poster = aids.get(s.poster, s.poster)


def _ms(started_ns: int) -> int:
    return (time.perf_counter_ns() - started_ns) // 1_000_000


class TokenMeter:
    """Расход токенов за время жизни процесса; при рестарте обнуляется.
    Полная история лежит в chat.jsonl каждой колоды."""

    def __init__(self):
        self.tokens_in = self.tokens_out = self.tokens_cached = self.requests = 0
        self.since = utcnow()

    def add(self, tokens_in: int, tokens_out: int, tokens_cached: int, requests: int) -> None:
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        self.tokens_cached += tokens_cached
        self.requests += requests

    def public(self) -> dict:
        return {"in": self.tokens_in, "out": self.tokens_out,
                "cached": self.tokens_cached, "requests": self.requests}


class DeckService:
    def __init__(self, store: DeckStore, jobs: JobRegistry, llm: LLM | None, settings: Settings):
        self.store, self.jobs, self.llm, self.settings = store, jobs, llm, settings
        self.templates = TemplateRegistry(settings.template_dir, settings.templates_dirs,
                                          settings.template_alias_map)
        self.meter = TokenMeter()
        self._preview_locks: dict[str, asyncio.Lock] = {}
        # колода -> (версия, time.monotonic(), причина) последней неудачной ленивой сборки
        self._lazy_failed: dict[str, tuple[int, float, str]] = {}
        # колоды, чьи превью собирает фон по просьбе списка; по одной за раз
        self._building: set[str] = set()
        self._bg_tasks: set[asyncio.Task] = set()
        self._bg_slot = asyncio.Semaphore(1)
        self._typst_version: str | None = None
        # причина, если фоновая проверка шаблонов упала целиком; иначе checked=False
        # неотличимо от «ещё выполняется» (/api/health её и показывает)
        self.template_check_error: str | None = None

    # --- шаблоны
    def template(self, tid: str) -> TemplateInfo:
        """Шаблон по id; неизвестный или сломанный — 422 с понятным текстом."""
        try:
            return self.templates.get(tid)
        except TemplateBroken as e:
            raise ApiError(422, "validation", f"шаблон «{e.args[0]}» сломан: {e.reason}")
        except TemplateNotFound:
            raise ApiError(422, "validation", f"шаблон «{tid}» не найден")

    def template_schema(self, tid: str) -> dict:
        """Схема слайда, суженная slots шаблона (та же, что в промпте модели)."""
        return apply_to_schema(self.template(tid).slots)

    def check_templates(self) -> None:
        """Стартовая проверка шаблонов; идёт в фоне, итог — в лог и в /api/health.

        Проверка идёт в отдельном потоке (см. app.py): исключение отсюда никто
        не подхватит, поток тихо умрёт, checked навсегда останется False, а
        сломанный шаблон — ни скрытым, ни отвергнутым. Поэтому вся проверка —
        под try/except: причина падения запоминается и видна в /api/health.
        """
        try:
            with tempfile.TemporaryDirectory() as tmp:
                self.templates.check_all(self.settings.typst_bin, Path(tmp))
        except Exception as e:
            self.template_check_error = f"{type(e).__name__}: {e}"
            log.exception("проверка шаблонов при старте упала")
            return
        self.template_check_error = None
        for tid, reason in self.templates.broken.items():
            log_event(log, "template.broken", template=tid, reason=reason, level=logging.ERROR)
        for tid, notes in self.templates.warnings.items():
            for w in notes:
                log_event(log, "template.warning", template=tid, warning=w, level=logging.WARNING)

    def templates_health(self) -> dict:
        t = self.templates
        return {"checked": t.checked, "ok": [x.id for x in t.list()],
                "broken": dict(t.broken), "warnings": dict(t.warnings),
                "pptx_off": dict(t.pptx_off), "error": self.template_check_error}

    def template_dir(self, tid: str):
        return self.template(tid).path

    async def template_preview(self, tid: str, n: int):
        """SVG n-й страницы образца в шаблоне; рендер кешируется в data/template-previews/<id>/.
        Компиляция уходит в поток по той же причине, что и в render()."""
        t = self.template(tid)
        tdir = t.path
        # по действующему id: старый id из алиаса не заводит рядом свою копию кэша
        out = self.settings.data_dir / "template-previews" / t.id
        stamp = out / "build" / "stamp.txt"
        newest = max((p.stat().st_mtime for p in tdir.rglob("*") if p.is_file()), default=0)
        # рендер в потоке, поэтому два первых превью одного шаблона больше не
        # сериализуются сами собой и подрались бы за build.tmp
        async with self._preview_locks.setdefault(t.id, asyncio.Lock()):
            if not stamp.exists() or stamp.read_text() != str(newest):
                out.mkdir(parents=True, exist_ok=True)
                write_sample_assets(out)  # образцу нужны его картинки рядом
                try:
                    await asyncio.to_thread(
                        compile_deck, SAMPLE_DECK.model_copy(update={"template": t.id}), out, tdir,
                        self.settings.typst_bin, fonts_dir=t.fonts,
                    )
                except CompileError as e:
                    raise ApiError(500, "render", f"шаблон «{t.id}» не собрался: {e.stderr[:1500]}")
                stamp.write_text(str(newest))
        p = out / "build" / f"slide-{n}.svg"
        if not p.exists():
            raise not_found("страница образца")
        return p

    def _slots(self, deck: Deck) -> tuple[dict, str]:
        """Объявленная ёмкость слотов шаблона колоды и его имя для сообщений.
        Пропавший шаблон не должен ломать правку: без объявления действуют глобальные пределы."""
        try:
            t = self.templates.get(deck.template)
        except TemplateNotFound:
            return {}, deck.template
        return t.slots, t.name

    # --- история обращений по всем колодам
    def history(self, limit: int = 200) -> list[dict]:
        items = []
        for d in self.store.list_decks():
            for m in self.store.read_chat(d.id):
                if m.get("role") == "user":
                    items.append({"deck_id": d.id, "deck_title": d.title, "text": m["content"], "ts": m.get("ts", ""),
                                  "version": m.get("version")})
        items.sort(key=lambda x: x["ts"], reverse=True)
        return items[:limit]

    # --- чтение
    def load(self, deck_id: str) -> Deck:
        try:
            return self.store.load(deck_id)
        except DeckNotFound:
            raise not_found("колода")

    def deck_response(self, deck_id: str) -> dict:
        deck = self.load(deck_id)
        placeholders = sum(1 for s in deck.slides if s.placeholder)
        active, last = self.jobs.active_for(deck_id), self.jobs.last_for(deck_id)
        status = "generating" if active else ("failed" if last and last.status == "failed" else "ready")
        build = self.store.deck_dir(deck_id) / "build"
        wp = build / "warnings.json"
        warnings = json.loads(wp.read_text()) if wp.exists() else []
        base = self.settings.public_base_url.rstrip("/")
        has_pptx = False
        try:
            info = self.templates.get(deck.template)
            template = info.public()
            has_pptx = info.pptx is not None
            # пределы проверяются на лету, а не запоминаются: предупреждение
            # исчезает вместе с причиной, как только текст сократили
            # check_deck без before намеренно: предупреждение перечисляет все текущие нарушения, в отличие от manual
            warnings = warnings + first_few(check_deck(deck, info.slots, info.name))
        except TemplateNotFound as e:
            reason = e.reason if isinstance(e, TemplateBroken) else "шаблон не найден"
            template = {"id": deck.template, "name": deck.template, "description": reason}
        return {
            "deck": deck.model_dump(mode="json"),
            "template": template,
            "status": status,
            "job": active.public() if active else None,
            "version": deck.version,
            "slide_count": len(deck.slides),
            # каркас: у части слайдов ещё пустые обязательные данные; UI показывает
            # кнопку «Наполнить по контексту», а PPTX до наполнения не отдаётся
            "skeleton": placeholders > 0,
            "placeholder_count": placeholders,
            "pdf_url": f"{base}/api/decks/{deck_id}/deck.pdf",
            # только у шаблона с PowerPoint-мастером; ключ есть всегда, чтобы схема не менялась
            "pptx_url": f"{base}/api/decks/{deck_id}/deck.pptx" if has_pptx and not placeholders else None,
            "edit_url": f"{base}/d/{deck_id}",
            "warnings": warnings,
            "last_error": last.error if last else None,
            # признак сборки — слайды, а не PDF: он собирается лениво
            "has_build": (build / "slide-1.svg").exists(),
            # причина провала ленивой сборки этой версии; страница её показывает
            "build_error": self.build_error(deck),
            # размер страницы отсюда, чтобы фронт не качал slide-1.svg целиком ради viewBox
            "page": page_size(build / "slide-1.svg"),
            # версия на слайд: правка одного слайда не меняет URL остальных
            "pages": json.loads(pp.read_text()) if (pp := build / "pages.json").exists() else [],
        }

    async def list_decks(self) -> list[dict]:
        """Каталог. Колоды без свежей сборки ставятся в фоновую очередь: превью
        появляются без открытия каждой колоды, а typst идёт по одной колоде за раз,
        а не двадцатью сразу при открытии списка. Обход — файловый, в потоке:
        сотня колод не держит цикл событий."""
        out, stale = await asyncio.to_thread(self._scan_decks)
        for deck_id in stale:
            self._build_in_background(deck_id)
        for item in out:
            item["building"] = item["id"] in self._building
        return out

    def _scan_decks(self) -> tuple[list[dict], list[str]]:
        out, stale = [], []
        pptx: dict[str, bool] = {}  # шаблон → есть ли мастер; реестр читает template.json на каждый get
        stamps: dict[str, str | None] = {}
        for d in self.store.list_decks():
            active, last = self.jobs.active_for(d.id), self.jobs.last_for(d.id)
            status = "generating" if active else ("failed" if last and last.status == "failed" else "ready")
            if d.template not in pptx:
                pptx[d.template] = self._has_pptx(d.template)
            build = self.store.deck_dir(d.id) / "build"
            error = self.build_error(d)
            if d.slides and not active and not self._retry_later(d) and not self.build_fresh(d, stamps):
                stale.append(d.id)
            pages = json.loads(pp.read_text()) if (pp := build / "pages.json").exists() else []
            out.append({
                "id": d.id, "title": d.title, "slide_count": len(d.slides), "version": d.version,
                "created_at": d.created_at.isoformat(), "updated_at": d.updated_at.isoformat(),
                "status": status,
                "has_build": (build / "slide-1.svg").exists(),
                "build_error": error,
                # версия миниатюры — хеш первой страницы: пересборка без новой версии
                # колоды (метка, канон) меняет адрес, и браузер не держит старую год
                "thumb": pages[0] if pages else None,
                "pptx": pptx[d.template],
                "skeleton": any(s.placeholder for s in d.slides),
            })
        return out, stale

    def _build_in_background(self, deck_id: str) -> None:
        if deck_id in self._building:
            return
        self._building.add(deck_id)

        async def run():
            try:
                async with self._bg_slot:
                    await self.ensure_build(deck_id)
            except Exception as e:  # колоду удалили, пока ждала очереди, и т. п.
                log_event(log, "build.background_failed", deck=deck_id, err=f"{type(e).__name__}: {e}"[:300],
                          level=logging.WARNING)
            finally:
                self._building.discard(deck_id)

        task = asyncio.get_running_loop().create_task(run())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def _has_pptx(self, tid: str) -> bool:
        try:
            return self.templates.get(tid).pptx is not None
        except TemplateNotFound:
            return False

    def outline(self, deck: Deck) -> list[dict]:
        return [{"n": i + 1, "type": s.type, "title": getattr(s, "title", "")} for i, s in enumerate(deck.slides)]

    def agent_response(self, deck_id: str) -> dict:
        r = self.deck_response(deck_id)
        replies = [m for m in self.store.read_chat(deck_id) if m["role"] == "assistant"]
        return {
            "deck_id": deck_id, "status": r["status"], "pdf_url": r["pdf_url"],
            "pptx_url": r["pptx_url"], "edit_url": r["edit_url"],
            "skeleton": r["skeleton"], "placeholder_count": r["placeholder_count"],
            "outline": self.outline(self.load(deck_id)),
            "reply": replies[-1]["content"] if replies else "",
            "last_error": r["last_error"],
        }

    # --- рендер
    async def render(self, deck: Deck) -> CompileResult:
        """typst — блокирующий subprocess, поэтому уходит в поток: иначе на время
        компиляции встаёт весь сервер, включая статику и превью чужих колод.

        Блокировку колоды не берёт и колоду не сохраняет: блокировку держит
        вызывающий (manual, generate, pdf, ensure_build), а asyncio.Lock не реентерабелен."""
        t = self.template(deck.template)
        stamp = await asyncio.to_thread(self.build_stamp, t)
        try:
            return await asyncio.to_thread(
                compile_deck, deck, self.store.deck_dir(deck.id), t.path,
                self.settings.typst_bin, fonts_dir=t.fonts, stamp=stamp,
            )
        except CompileError as e:
            raise ApiError(500, "render", f"{e}: {e.stderr[:2000]}")

    def build_stamp(self, t: TemplateInfo) -> str:
        """Метка сборки: чем она собрана — код рендера, typst, шаблон (путь и
        отпечаток файлов). Сборка с другой меткой устарела и пересобирается при
        первом обращении: после выкатки и правки канона — без rm -rf build/."""
        if self._typst_version is None:
            try:
                r = subprocess.run([self.settings.typst_bin, "--version"], capture_output=True, text=True, timeout=10)
                self._typst_version = r.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                self._typst_version = ""
        raw = json.dumps([render_mod.RENDER_VERSION, render_mod.FIELDS_HASH, self._typst_version,
                          str(t.path.resolve()), str(t.fonts), template_fingerprint(t.path)])
        return hashlib.blake2b(raw.encode(), digest_size=8).hexdigest()

    def build_fresh(self, deck: Deck, stamps: dict[str, str | None] | None = None) -> bool:
        """Сборка есть и собрана тем же, чем собралась бы сейчас. Шаблон пропал или
        сломан — пересобрать всё равно не выйдет: годится любая имеющаяся.
        stamps — метки по шаблонам на один обход списка: reg.get() читает
        template.json и сканирует корни шаблонов, на сотню колод это заметно."""
        build = self.store.deck_dir(deck.id) / "build"
        if not (build / "slide-1.svg").exists():
            return False
        stamps = {} if stamps is None else stamps
        if deck.template not in stamps:
            try:
                stamps[deck.template] = self.build_stamp(self.templates.get(deck.template))
            except TemplateNotFound:
                stamps[deck.template] = None
        if stamps[deck.template] is None:
            return True
        stamp = build / "stamp.txt"
        return stamp.exists() and stamp.read_text() == stamps[deck.template]

    def build_error(self, deck: Deck) -> str | None:
        failed = self._lazy_failed.get(deck.id)
        return failed[2] if failed and failed[0] == deck.version else None

    def _retry_later(self, deck: Deck) -> bool:
        """Провал ленивой сборки этой версии свежий — повторять рано (LAZY_RETRY_S)."""
        failed = self._lazy_failed.get(deck.id)
        return bool(failed and failed[0] == deck.version and time.monotonic() - failed[1] < self.LAZY_RETRY_S)

    LAZY_RETRY_S = 300

    async def ensure_build(self, deck_id: str, *, for_pdf: bool = False) -> bool:
        """Сборки нет или она устарела (build_fresh) — собрать при первом обращении:
        перенос колод (migrate_slides) сносит устаревший build/, выкатка и правка
        канона меняют метку, и без этого колода стояла бы без превью или со старыми,
        а PDF отвечал бы 404 до первой правки. Пустая колода и колода, которую
        сейчас собирает модель, не трогаются.

        Страница колоды (for_pdf=False) не ждёт чужую блокировку и не падает:
        провал виден как отсутствие сборки, причина пишется в лог и запоминается,
        чтобы каждый опрос страницы не гонял typst заново под блокировкой. Повтор —
        после правки колоды (новая версия) или через LAZY_RETRY_S: канон правят
        вживую, без рестарта. PDF (for_pdf=True) ждёт блокировку и отдаёт ошибку
        сборки как есть — с причиной, а не 404.

        False — сборка не свежая и сейчас не собрана (её держит фон или правка,
        либо она упала): странице есть смысл заглянуть позже."""
        if await asyncio.to_thread(self.build_fresh, self.load(deck_id)):
            return True
        lock = self.store.lock(deck_id)
        if not for_pdf and lock.locked():
            return False  # колоду сейчас правят или собирают — не висеть на этом
        async with lock:
            # под блокировкой: колоду могли опустошить, а модель — начать сборку
            deck = self.load(deck_id)
            if await asyncio.to_thread(self.build_fresh, deck):  # мог успеть параллельный запрос
                return True
            if not deck.slides or self.jobs.active_for(deck_id):
                return True  # ждать нечего: собирать нечего, или соберёт модель
            if not for_pdf and self._retry_later(deck):
                return False
            try:
                await self.render(deck)
            except Exception as e:
                reason = e.detail["message"] if isinstance(e, ApiError) else f"{type(e).__name__}: {e}"
                self._lazy_failed[deck_id] = (deck.version, time.monotonic(), reason[:2000])
                log_event(log, "build.lazy_failed", deck=deck_id, err=f"{type(e).__name__}: {e}"[:300],
                          level=logging.WARNING)
                if for_pdf:
                    raise
                return False
            self._lazy_failed.pop(deck_id, None)
            return True

    async def pdf(self, deck_id: str) -> Path:
        """PDF по требованию: собирается при первом скачивании и лежит в build/
        до следующей правки, которая заменяет build/ целиком и снимает его."""
        deck = self.load(deck_id)
        build = self.store.deck_dir(deck_id) / "build"
        ready = build / "deck.pdf"
        fresh = await asyncio.to_thread(self.build_fresh, deck)
        if ready.exists() and fresh:
            return ready
        if not fresh:  # пересборка снимает и устаревший deck.pdf
            await self.ensure_build(deck_id, for_pdf=True)
        if not (build / "deck.typ").exists():
            raise not_found("PDF")
        async with self.store.lock(deck_id):
            if ready.exists():  # мог успеть параллельный запрос
                return ready
            deck = self.load(deck_id)  # под блокировкой: правка могла успеть раньше нас
            t = self.template(deck.template)  # сломанный или пропавший шаблон — 422 с причиной
            # build/template — абсолютная ссылка на каталог, под который собирали build/.
            # После переноса колоды на новый id или смены точки монтирования она ведёт
            # в никуда или на прежний шаблон: build/ пересобирается под действующий.
            # render() блокировку не берёт и колоду не сохраняет: скачивание PDF
            # не даёт ни новой версии, ни записи в чате.
            link = build / "template"
            if not (link / "deck.typ").exists() or link.resolve() != t.path.resolve():
                await self.render(deck)
            try:
                return await asyncio.to_thread(compile_pdf, build, self.settings.typst_bin, fonts_dir=t.fonts)
            except CompileError as e:
                raise ApiError(500, "render", f"{e}: {e.stderr[:2000]}")

    async def pptx(self, deck_id: str) -> tuple[bytes, str]:
        """PPTX на мастере шаблона — на каждый запрос, без кэша (24 слайда — 0,3 с).

        Колода читается снимком, без блокировки: экспорт ничего не пишет —
        ни версии, ни записи в чате, build/ не трогает.
        """
        t0 = time.perf_counter_ns()
        deck = self.load(deck_id)
        t = self.template(deck.template)  # сломанный или пропавший шаблон — 422 с причиной
        if any(s.placeholder for s in deck.slides):
            raise ApiError(409, "conflict",
                           "в колоде есть незаполненные слайды каркаса: наполните колоду или скачайте PDF")
        if t.pptx is None:
            reason = self.templates.pptx_off.get(t.id)
            if reason:
                raise ApiError(422, "validation", f"экспорт в PPTX у шаблона «{t.id}» выключен: {reason}")
            raise ApiError(422, "validation", f"у шаблона «{t.id}» нет PowerPoint-мастера")
        warnings: list[str] = []
        try:
            data = await asyncio.to_thread(export_pptx, deck, t.path, t.pptx, self.store.deck_dir(deck_id) / "assets",
                                           self.settings.typst_bin, warnings)
        except MappingError as e:
            # канон обновили после старта — причина та же, что дала бы стартовая проверка;
            # без лога оператор узнаёт о сломанном каноне только от пользователей
            log_event(log, "pptx.mapping_error", deck=deck_id, template=t.id, err=str(e), level=logging.WARNING)
            raise ApiError(422, "validation", f"экспорт в PPTX у шаблона «{t.id}»: {e}")
        except Exception as e:
            log.exception("экспорт PPTX упал: колода %s", deck_id)
            raise ApiError(500, "render", f"экспорт в PPTX не удался: {type(e).__name__}: {e}")
        for w in warnings:
            log_event(log, "pptx.warning", deck=deck_id, warning=w, level=logging.WARNING)
        log_event(log, "pptx.done", deck=deck_id, slides=len(deck.slides), kb=len(data) // 1024, ms=_ms(t0))
        return data, deck.title

    # --- ручные правки
    async def manual(self, deck_id: str, fn: Callable[[Deck], object], check_slots: bool = True) -> dict:
        """Под блокировкой: fn правит колоду, новая версия, рендер; при ошибке рендера — откат.

        check_slots=False у отката и смены шаблона: откат возвращает состояние,
        которое уже собиралось, а переезд в тесный шаблон даёт предупреждение,
        а не отказ (спека §7) — иначе колода застревает между шаблонами.
        """
        t0 = time.perf_counter_ns()
        async with self.store.lock(deck_id):
            deck = self.load(deck_id)
            prev = deck.version
            before = deck.model_copy(deep=True) if check_slots else None
            try:
                fn(deck)
            except ValidationError as e:
                raise ApiError(422, "validation", format_validation(e))
            except KeyError as e:
                raise not_found(str(e).strip("'"))
            except ValueError as e:
                raise ApiError(422, "validation", str(e))
            if before is not None:
                declared, template_name = self._slots(deck)
                bad = check_deck(deck, declared, template_name, before=before)
                if bad:
                    raise ApiError(422, "validation", "; ".join(bad))
            self.store.save(deck)
            try:
                await self.render(deck)
            except ApiError:
                self.store.revert(deck_id, prev)
                log_event(log, "manual.failed", deck=deck_id, v=prev, ms=_ms(t0), level=logging.WARNING)
                raise
        log_event(log, "manual.done", deck=deck_id, v=deck.version, slides=len(deck.slides), ms=_ms(t0))
        return self.deck_response(deck_id)

    # --- готовая колода без модели
    async def render_ready(self, raw: dict, template: str, files: dict[str, bytes],
                           deck_id: str | None = None) -> str:
        """Колода от агента — как есть, без нейросети: проверка модели, картинок и
        пределов шаблона, затем рендер. Ошибки — 422 с fields по путям колоды,
        и ничего не создаётся. С deck_id колода переписывается новой версией
        (прежняя — в истории), иначе создаётся новая. Возвращает id колоды."""
        t0 = time.perf_counter_ns()
        if deck_id is not None:
            self.load(deck_id)
            if self.jobs.active_for(deck_id):
                raise ApiError(409, "conflict", "колода сейчас собирается; дождитесь окончания")
        template = self.resolve_template(template, "agent.render")
        info = self.template(template)
        body = {k: v for k, v in raw.items() if k not in ("id", "version", "created_at", "updated_at", "template")}
        try:
            deck = Deck.model_validate({**body, "template": template})
        except ValidationError as e:
            raise ApiError(422, "validation", format_validation(e), fields=_fields(e))
        if not deck.slides:
            raise ApiError(422, "validation", "slides: нужен хотя бы один слайд",
                           fields=[{"path": "slides", "message": "нужен хотя бы один слайд"}])
        known = set(self.store.assets(deck_id)) if deck_id else set()
        refs, errors = _picture_refs(deck), []
        for path, name in refs:
            if name not in files and name not in known:
                errors.append({"path": path, "message": f"картинка «{name}» не передана в files"})
            elif name in files and Path(name).suffix.lower() not in ASSET_EXT:
                errors.append({"path": path, "message": f"картинка «{name}»: нужен PNG, JPG или SVG"})
        errors += deck_violations(deck, info.slots, info.name)
        if errors:
            raise ApiError(422, "validation", "; ".join(f"{e['path']}: {e['message']}" for e in errors[:5]),
                           fields=errors)
        target = deck_id or deck.id
        (self.store.deck_dir(target) / "assets").mkdir(parents=True, exist_ok=True)
        aids = {name: self.store.add_asset(target, name, files[name]) for name in {n for _, n in refs} if name in files}
        _set_pictures(deck, aids)
        if deck_id is not None:
            try:
                await self.manual(deck_id, lambda d: (setattr(d, "title", deck.title), setattr(d, "template", template),
                                                      setattr(d, "slides", deck.slides)), check_slots=False)
            except ApiError:
                for aid in aids.values():  # откат колоды не оставляет и её новых картинок
                    self.store.asset_path(deck_id, aid).unlink(missing_ok=True)
                raise
        else:
            self.store.create(deck)
            async with self.store.lock(target):
                try:
                    await self.render(deck)
                except ApiError:
                    self.store.delete(target)  # провал рендера новой колоды — колоды нет, как у ошибок выше
                    raise
        log_event(log, "agent.render", deck=target, slides=len(deck.slides), new=deck_id is None, ms=_ms(t0))
        return target

    # --- файлы и генерация
    def require_llm(self) -> LLM:
        if self.llm is None:
            raise ApiError(503, "llm_unavailable", "LLM не настроена: задайте TYPST_DECK_LLM_API_KEY")
        return self.llm

    def ingest_file(self, name: str, data: bytes) -> IngestedFile:
        if len(data) > self.settings.max_upload_mb * 1024 * 1024:
            raise ApiError(413, "too_large", f"файл {name} больше {self.settings.max_upload_mb} МБ")
        try:
            ex = extract(name, data)
        except UnsupportedFile as e:
            raise ApiError(422, "validation", str(e))
        return name, data, (ex.text if ex.kind == "text" else None)

    def resolve_template(self, template: str, via: str) -> str:
        """Действующий id шаблона. Старый id из алиаса пишется в журнал событием
        template.alias: перед снятием алиаса неделю считаем, кто его ещё шлёт (ADR 0012).
        Только на входе в сервис: reg.get() зовётся на каждый опрос страницы."""
        new = self.templates.resolve(template)
        if new != template:
            log_event(log, "template.alias", old=template, new=new, via=via)
        return new

    def new_deck_from_brief(self, brief: str, files: list[IngestedFile], template: str = "default",
                            via: str = "create", skeleton: bool = False) -> tuple[Deck, Job]:
        self.require_llm()
        template = self.resolve_template(template, via)
        self.template_dir(template)
        first_line = (brief.strip().splitlines() or [""])[0].strip()
        deck = self.store.create(Deck(title=first_line[:120] or "Презентация", template=template))
        for name, data, text in files:
            if text is None:
                self.store.add_asset(deck.id, name, data)
            self.store.add_upload(deck.id, name, data, text)
        job = self.jobs.create(deck.id)
        self.jobs.start(job, lambda: self.generate(deck.id, brief, first=True, skeleton=skeleton))
        return deck, job

    def submit_message(self, deck_id: str, text: str, *, fill: bool = False) -> Job:
        self.require_llm()
        self.load(deck_id)
        try:
            job = self.jobs.create(deck_id)
        except JobConflict as e:
            raise ApiError(409, "conflict", str(e))
        self.jobs.start(job, lambda: self.generate(deck_id, text, first=False, fill=fill))
        return job

    def submit_fill(self, deck_id: str) -> Job:
        """Наполнение меняет только поля слайдов согласованной структуры."""
        deck = self.load(deck_id)
        return self.submit_message(deck_id, FILL_MESSAGE.format(title=deck.title), fill=True)

    async def generate(self, deck_id: str, message: str, first: bool, skeleton: bool = False,
                       *, fill: bool = False) -> int:
        llm = self.require_llm()
        job = self.jobs.active_for(deck_id)
        job_id = job.id if job else None
        t0 = time.perf_counter_ns()
        log_event(log, "job.start", deck=deck_id, job=job_id, first=first)
        async with self.store.lock(deck_id):
            if job:
                job.phase = "reading"
            t_read = time.perf_counter_ns()
            deck = self.store.load(deck_id)
            prev = deck.version  # агент правит эту же колоду на месте, а save поднимет version
            files = self.store.list_uploads(deck_id)  # исходники нужны и при правках: кеш промпта делает это дёшево
            # ошибки тоже уходят в модель: без них она не знает, что прошлая правка
            # не собралась, и повторяет её (см. чат колоды 0o97cztaysre 2026-09-09)
            history = [m for m in self.store.read_chat(deck_id)
                       if m["role"] in ("user", "assistant", "error")]
            self._chat(deck_id, "user", message, deck.version)
            log_event(log, "stage.reading", deck=deck_id, job=job_id, files=len(files),
                      chars=sum(len(t) for _, t in files), history=len(history), ms=_ms(t_read))
            try:
                if job:
                    job.phase = "model"
                infos = self.templates.list()
                # пределы всех шаблонов, а не только текущего: модель может сменить
                # шаблон через set_template, и правки после этого проверяются по новому
                limits = {t.id: (t.slots, t.name) for t in infos}
                # колода могла остаться на старом id — пределы у него те же, что у нового
                limits |= {old: limits[new] for old, new in self.templates.aliases.items() if new in limits}
                # Агент меняет объект на месте, поэтому фиксируем структуру до вызова.
                structure = [(s.id, s.type) for s in deck.slides] if fill else None
                out = await run_agent(llm, deck, message, files, history, self.store.assets(deck_id),
                                      templates=[t.public() for t in infos], limits=limits,
                                      aliases=self.templates.aliases, skeleton=skeleton, fill=fill)
                if fill and [(s.id, s.type) for s in out.deck.slides] != structure:
                    raise ValueError("Наполнение изменило структуру каркаса. Изменения не сохранены.")
                if out.changed:
                    if job:
                        job.phase = "render"
                    self.store.save(out.deck)
                    try:
                        await self.render(out.deck)
                    except Exception:
                        # как в manual: колода, которая не собирается, не остаётся сохранённой
                        self.store.revert(deck_id, prev)
                        raise
            except Exception as e:
                self._chat(deck_id, "error", f"{type(e).__name__}: {e}", deck.version)
                log_event(log, "job.failed", deck=deck_id, job=job_id, err=f"{type(e).__name__}: {e}",
                          ms=_ms(t0), level=logging.ERROR)
                raise
            self.meter.add(out.tokens_in, out.tokens_out, out.tokens_cached, out.iterations)
            self._chat(deck_id, "assistant", out.reply, out.deck.version, ops=out.ops, changes=out.changes,
                       tokens_in=out.tokens_in, tokens_out=out.tokens_out, tokens_cached=out.tokens_cached,
                       iterations=out.iterations, llm_ms=out.llm_ms)
            log_event(log, "job.done", deck=deck_id, job=job_id, v=out.deck.version,
                      slides=len(out.deck.slides), tok_in=out.tokens_in, tok_out=out.tokens_out,
                      cached=out.tokens_cached, iter=out.iterations, ms=_ms(t0))
            return out.deck.version

    # --- материалы, удаление, переименование
    def add_material(self, deck_id: str, name: str, data: bytes) -> dict:
        """Файл из чата: картинка становится ассетом, документ — материалом для модели."""
        self.load(deck_id)
        name, data, text = self.ingest_file(name, data)
        if text is None:
            aid = self.store.add_asset(deck_id, name, data)
            self.store.add_upload(deck_id, name, data, None)
            return {"name": name, "kind": "image", "asset_id": aid}
        self.store.add_upload(deck_id, name, data, text)
        return {"name": name, "kind": "text", "chars": len(text)}

    def delete_deck(self, deck_id: str) -> None:
        self.load(deck_id)
        if self.jobs.active_for(deck_id):
            raise ApiError(409, "conflict", "колода сейчас собирается; дождитесь окончания")
        self.store.delete(deck_id)

    async def rename(self, deck_id: str, title: str) -> dict:
        def fn(d: Deck):
            d.title = title
        return await self.manual(deck_id, fn)

    async def change_template(self, deck_id: str, template: str) -> dict:
        """Сменить шаблон колоды; рендер и откат при ошибке — как в manual.

        Пределы нового шаблона проверяются не здесь: переезд даёт предупреждение
        в ответе колоды, а не отказ (спека §7).
        """
        template = self.resolve_template(template, "change")
        self.template_dir(template)
        return await self.manual(deck_id, lambda d: setattr(d, "template", template), check_slots=False)

    def _chat(self, deck_id: str, role: str, content: str, version: int, **extra) -> None:
        self.store.append_chat(deck_id, {"role": role, "content": content, "version": version,
                                         "ts": utcnow().isoformat(), **extra})
