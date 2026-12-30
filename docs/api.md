# HTTP API

## Доступ

Откройте `/docs` на запущенном сервисе для просмотра схем. Если включена
[авторизация](../README.md#авторизация), сначала войдите в браузере.
Для программного клиента порядок такой.

1. Отправьте `POST /login` с полями `username` и `password` в формате
   `application/x-www-form-urlencoded`. Успешный ответ — HTTP 303.
2. Сохраните cookie `typst_deck_session` и передавайте её в том же сеансе
   при вызовах API и скачивании файлов. Сессия действует до 12 часов.
3. Завершите работу через `POST /logout`. При HTTP 401 войдите повторно.
   После десяти неудачных попыток за минуту вход временно отвечает 429.

Без сессии при включённой защите `GET /api/health` отвечает `{"ok":true}`.
После входа доступны статус модели, шаблоны и счётчик токенов.

## Первый запрос без модели

Пример для локального [запуска через Compose](../README.md#быстрый-старт)
с пустыми настройками входа. Для защищённого сервера используйте клиент
с действующей сессией. Запрос создаёт презентацию с одним слайдом.

```sh
curl -fsS http://127.0.0.1:8091/api/agent/render_deck \
  -H 'Content-Type: application/json' \
  -d '{"template":"default","deck":{"title":"Проверка","slides":[{"type":"title","title":"Проверка сервиса"}]}}'
```

Ожидайте `status: "ready"`. Откройте `edit_url` для правки или `pdf_url`
для скачивания. У встроенного шаблона `default` поле `pptx_url` равно `null`.

## Агентское API

| Задача | Вызов |
|---|---|
| Создать презентацию по описанию и файлам | `create_deck` |
| Изменить существующую колоду по инструкции | `revise_deck` |
| Заполнить согласованный каркас | `fill_deck` |
| Собрать готовые слайды без модели | `render_deck` |

Первые три операции ждут результата до `wait_seconds` (по умолчанию 180,
допустимо от 0 до 600). Если статус остался `generating`, опрашивайте
`GET /api/agent/decks/{deck_id}` до `ready` или `failed`. При ошибке
проверьте `last_error`. Повторный `create_deck` создаст другую колоду.

```
POST /api/agent/create_deck  {brief, files: [{name, content_base64}], template, skeleton, wait_seconds}
POST /api/agent/revise_deck  {deck_id, request, wait_seconds}
POST /api/agent/fill_deck    {deck_id, wait_seconds}
POST /api/agent/render_deck  {deck: {title, slides}, template, files: [{name, content_base64}], deck_id?}
GET  /api/agent/decks/{deck_id}
→ {deck_id, status, pdf_url, pptx_url, edit_url, skeleton, placeholder_count, outline: [{n, type, title}], reply, last_error}
```

Бот про слайды не знает: передаёт задание, получает PDF и ссылку
`edit_url`, которая открывает ту же колоду в веб-интерфейсе. `template` —
id шаблона (`GET /api/templates`), по умолчанию `default`; старый id из алиаса
принимается.

`render_deck` — для агента, у которого колода уже готова: она собирается как
есть, без нейросети, текст попадает на слайды дословно. `deck` — модель колоды
(типы слайдов и поля — схема `GET /api/templates/{id}/schema`); `id`,
`version` и даты в ней не нужны и игнорируются. Картинки слайдов (`image`,
`images[].image`, `poster`) называют файлы из `files`. С `deck_id` колода
переписывается новой версией (прежняя остаётся в истории), без него —
создаётся новая. Ответ ждёт рендер, `reply` пустой. Ошибки проверки — 422,
колода не создаётся и не меняется:

```
{"error": {"code": "validation", "message": "…",
  "fields": [{"path": "slides.2.title", "message": "…", "limit": 60, "actual": 74}]}}
```

`path` — путь в `deck`. `limit` и `actual` есть у ошибок длины. Пределы
шаблона (`slots`) проверяются строго, когда сама колода прошла проверку
модели. Провал рендера — 500 `render` с выводом typst.

`pptx_url` — редактируемый PPTX на PowerPoint-мастере шаблона; `null`, если у
шаблона мастера нет (`docs/template-contract.md`, раздел «PowerPoint-мастер»).
Файл собирается на каждый запрос и колоду не меняет.

## Каркас колоды

`skeleton: true` в `POST /api/decks` или `POST /api/agent/create_deck` просит
модель собрать структуру без содержания: слайд сохраняет задуманный тип, но
данные, которых ещё нет, пусты (`labels: []`, `series: []`, `items: []`,
`header: []`, `rows: []`, `images: []`, `image: ""`, `url: ""`,
`blocks: []`, `bullets: []`, `text: ""`). У такого слайда в JSON стоит
`"placeholder": true`; без флага пустые обязательные данные — ошибка, как
раньше. Как только данных хватает, флаг снимается сам.

Каркас — обычная колода с версиями и превью: шаблон рисует вместо пустых
данных заглушку, PDF и правка работают, а PPTX до наполнения не отдаётся
(409). `POST /api/decks/{id}/fill` и `POST /api/agent/fill_deck` отправляют
агенту запрос на наполнение. Доступны только `update_slide` и `finish`.
Если агент вызывает другой инструмент или меняет состав, порядок, id или типы
слайдов, задача завершается со статусом `failed` без сохранения правок. `GET /api/decks/{id}`
и агентский ответ содержат `skeleton` и `placeholder_count`; `pptx_url` у
каркаса `null`.

## Веб-интерфейс

| Операция | Метод и путь |
|---|---|
| Загрузить материалы и начать генерацию | `POST /api/uploads`, затем `POST /api/decks` с `brief`, `upload_ids`, `template` и `skeleton` |
| Проверить фоновую задачу | `GET /api/jobs/{job_id}`. Статусы задачи — `queued`, `running`, `done`, `failed` |
| Открыть список презентаций или историю | `GET /api/decks`, `GET /api/history` |
| Выбрать шаблон, посмотреть схему и превью | `GET /api/templates`, `GET /api/templates/{id}/schema`, `GET /api/templates/{id}/preview/{n}.svg` |

В таблице ниже пути указаны относительно `/api/decks/{deck_id}`.
`POST /api/decks` возвращает `deck_id` и `job_id` с HTTP 202.

| Операция | Метод и относительный путь |
|---|---|
| Открыть, переименовать, переместить в корзину | `GET`, `PATCH`, `DELETE` по базовому пути |
| Сменить шаблон с откатом при ошибке | `POST /template` |
| Загрузить материалы, отправить сообщение, наполнить каркас, прочитать чат | `POST /uploads`, `POST /messages`, `POST /fill`, `GET /chat` |
| Посмотреть слайд и координаты полей | `GET /slides/{n}.svg`, `GET /positions` |
| Добавить, изменить, удалить или переместить слайд | `POST /slides`, `PATCH /slides/{slide_id}`, `DELETE /slides/{slide_id}`, `POST /slides/{slide_id}/move` |
| Добавить и получить изображение | `POST /assets`, `GET /assets/{asset}` |
| Посмотреть версии и восстановить выбранную | `GET /versions`, `POST /revert` |
| Скачать файл | `GET /deck.pdf`, `GET /deck.pptx` |
