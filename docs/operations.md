# Эксплуатация

Для первого запуска используйте [Docker Compose](../README.md#быстрый-старт).
Настройки описаны в [примере .env](../.env.example). Ниже приведены
проверки после запуска, порядок обновления и отдельный вариант для Podman.

## Проверка стенда

Из каталога сервиса выполните

```sh
docker compose config --quiet
docker compose ps
curl -fsS http://127.0.0.1:8091/api/health
```

Замените адрес на URL своего стенда. У сервиса `app` ожидается статус
`healthy`. При включённом входе анонимный ответ `{"ok":true}` подтверждает
только доступность HTTP. Для полной проверки войдите в браузере.

1. Откройте `/api/health`. Дождитесь `templates.checked: true`. Проверьте
   `templates.broken`, `templates.warnings` и `templates.pptx_off`.
2. Найдите нужный ID в `/api/templates`. Для экспорта PowerPoint должно быть
   `"pptx":true`. Проверьте [подключение шаблона](template-contract.md#подключение),
   если его нет в списке.
3. Создайте [тестовую презентацию](../README.md#первая-презентация), измените
   заголовок и скачайте PDF. Если есть мастер, проверьте и PPTX. Поле `llm`
   отражает настройку клиента. Доступность модели проверяет реальная генерация.
4. Выйдите и откройте ссылку на презентацию. Если включена защита,
   откроется форма входа. После входа должна открыться исходная презентация.

## Публикация через HTTPS

Когда прокси и Compose находятся на одном сервере, оставьте
`DECK_BIND_IP=127.0.0.1`. Задайте [логин и пароль](../README.md#авторизация)
и `TYPST_DECK_PUBLIC_BASE_URL=https://slides.example.org` в `.env`.
Сервис использует этот адрес для ссылок редактора и файлов.

Прокси должен сохранять исходный `Host` и передавать схему HTTPS. Учитывайте
время ожидания агентского API до 600 секунд и размер всего запроса с файлами.
После изменения `.env` выполните `docker compose up -d --force-recreate --wait`.
Проверьте вход и адреса `edit_url`, `pdf_url` и `pptx_url` из ответа API.

## Обновление и откат Docker Compose

Команды ниже подходят для проекта со стандартным `docker-compose.yml`.
Перед обновлением завершите активные задания, сохраните копию тома данных,
текущую версию исходников, `.env` и подключённые шаблоны. Резервные копии
с секретами храните вне Git. Перезапуск завершает сессии.

```sh
docker image tag "$(docker compose images -q app)" typst-deck:previous
docker compose up -d --build --wait
docker compose logs --tail 100 app
```

Повторите [проверку стенда](#проверка-стенда). Для отката верните прежние
настройки и шаблоны, затем запустите сохранённый образ через дополнительный
файл Compose. Сохраните тот же проект и том данных.

```sh
printf 'services:\n  app:\n    image: typst-deck:previous\n' > compose.rollback.yaml
docker compose -f docker-compose.yml -f compose.rollback.yaml up -d --no-build --pull never --wait
```

Если используете дополнительные файлы Compose, перечислите их через `-f`
перед `compose.rollback.yaml`. При следующем обычном запуске без этого
файла Compose снова выберет основной образ.

## Podman и Quadlet

### Контейнер

Пример локального запуска с rootless Podman 5.7.

```sh
podman build -t typst-deck .
podman run -p 127.0.0.1:8088:8000 -v typst-deck-data:/data \
  -e DEEPSEEK_API_KEY -e DEEPSEEK_MODEL=deepseek-chat typst-deck
```

Ключ передаётся из переменной окружения хоста `DEEPSEEK_API_KEY`.
Файлы сборки называются `Dockerfile` и `.dockerignore` и переименования не
требуют: podman читает их как есть. Образ для Quadlet-юнита собирается
командой `podman build -t localhost/typst-deck:latest .` (см. «Пример юнита»).

В образ попадают только встроенные шаблоны: на последнем шаге сборки
`python -m typst_deck.templates` проверяет их по контракту, и `podman build`
падает, если какой-то его нарушил. Образ не содержит корпоративных файлов и
может публиковаться. Корпоративный шаблон монтируется при запуске вторым
корнем: `-v ~/projects/<канон>:/corp/<id>:ro -e TYPST_DECK_TEMPLATES_DIR=/app/templates:/corp`.

### Пример юнита

Вариант с пользовательским systemd подходит для сервера, на котором
контейнеры уже работают через Quadlet. Сохраните `typst-deck.container`
в `~/.config/containers/systemd/`. Основные параметры секции `[Container]`
для запуска за локальным прокси приведены ниже.

```ini
[Container]
Image=localhost/typst-deck:latest
PublishPort=127.0.0.1:8088:8000
Volume=typst-deck-data:/data
Volume=%h/projects/<канон>:/corp/<id>:ro
Environment=TYPST_DECK_TEMPLATES_DIR=/app/templates:/corp
```

Подставьте каталог и ID шаблона. Настройте переменные модели и входа
через `EnvironmentFile=`. При изменении юнита выполните
`systemctl --user daemon-reload`. Проверьте том от имени владельца
процесса через `podman volume ls`.

### Выкатка и откат

1. Тесты на том, что выкатывается, — обычные и с корпоративными шаблонами:
   `uv run pytest -q` и `TYPST_DECK_TEST_TEMPLATES=~/corp-templates uv run pytest -q`.
2. Метка отката на текущий образ:
   `podman tag localhost/typst-deck:latest localhost/typst-deck:pre-<что>`.
3. Сборка: `podman build -t localhost/typst-deck:latest ~/projects/typst-deck`.
   Последний шаг сборки проверяет встроенные шаблоны по контракту и роняет
   сборку, если какой-то его нарушил.
4. `systemctl --user restart typst-deck`.
5. [Проверка стенда](#проверка-стенда) на порту 8088. Команды ниже предполагают запуск без встроенного входа.

   ```sh
   curl -s 127.0.0.1:8088/api/health | python3 -m json.tool   # templates: checked true, broken {}, pptx_off {}
   curl -s 127.0.0.1:8088/api/templates                        # pptx: true у шаблонов с мастером
   curl -s -o /dev/null -w "%{http_code}\n" 127.0.0.1:8088/api/decks/<id>/deck.pdf
   curl -s -o /dev/null -w "%{http_code}\n" 127.0.0.1:8088/api/decks/<id>/deck.pptx
   ```

Откат — вернуть метку и перезапустить:
`podman tag localhost/typst-deck:pre-<что> localhost/typst-deck:latest && systemctl --user restart typst-deck`.
Колоды откат не трогает: они в volume `typst-deck-data`.

## Правка канона

Если каталог шаблона подключён напрямую, пользователи увидят изменения его файлов
при пересборке. Обновление отдельной рабочей копии не меняет файлы на сервере.

- Новое поле в `template.json` или `pptx.json` — сначала выкатить typst-deck,
  который его знает (шаги выше), потом править канон. Старая версия отвергает
  неизвестные ключи `pptx.json`, и экспорт в PPTX отвечает 422 — так 2026-09-11
  сломалось поле `font`, пока его не откатили.
- Правку готовить на копии канона (git worktree) и проверять там:
  `docs/template-contract.md`, раздел «Подключение».
- После правки проверьте `/api/health` и выгрузка PDF и PPTX. Стартовая
  проверка шаблонов идёт только при запуске: чтобы `/api/health` проверил новый
  канон, перезапустить сервис.
- Готовые сборки живых колод (`build/`: превью, зоны полей, PDF) помнят, чем
  собраны (`build/stamp.txt`: код рендера, typst, путь и отпечаток файлов
  шаблона). После правки канона устаревшая сборка пересобирается сама — при
  открытии колоды, скачивании PDF или в фоне, когда открыт список колод (по
  одной колоде за раз). Удалять `build/` руками больше не нужно. Отпечаток
  шаблона кешируется на 10 с.
- Выкатка, меняющая `fields.typ`, пересобирает сборки так же. Правка
  `render_typ`, меняющая вывод `deck.typ`, — поднять `RENDER_VERSION` в
  `render.py`.

## Что видно в логах

Откройте `docker compose logs -f app` или `podman logs typst-deck`.
По длительности событий видно, куда ушло время — чтение материалов, каждый вызов модели, компиляция typst
(отдельно PDF, SVG и запрос позиций), итог задачи, ручные правки и все
HTTP-запросы. `/api/health` в лог не попадает — иначе HEALTHCHECK контейнера
занимает 80% строк.

```
job.start      deck=3a7d4cn2 job=jfcddeur first=True
stage.reading  deck=3a7d4cn2 job=jfcddeur files=2 chars=8412 history=4 ms=18
llm.done       iter=1 tok_in=8421 tok_out=1204 cached=0 calls=1
llm.done       iter=2 tok_in=9980 tok_out=142 cached=8320 calls=1
render.done    deck=3a7d4cn2 slides=3 svg_kb=39 pdf_ms=65 svg_ms=47 query_ms=43 ms=157
job.done       deck=3a7d4cn2 job=jfcddeur v=2 slides=3 tok_in=18401 tok_out=1346 cached=8320 iter=2 ms=177
http           method=POST path=/api/decks status=202 ms=247
```

Старый id шаблона из алиаса пишется событием `template.alias` там, где приходит:
`via=create` (веб), `agent.create` (бот), `change` (смена шаблона), `llm` (модель
вызвала `set_template`). Перед снятием алиаса — неделя без событий:

```sh
journalctl --user -u typst-deck --since -7d | grep template.alias
```

и перенос колод, ещё хранящих старый id: `python -m typst_deck.migrate_template
lmru-hr lemana-tech` (ADR 0012).

`TYPST_DECK_LOG_FORMAT=json` даёт те же события построчным JSON для сборщика
логов. `httpx` и `uvicorn.access` приглушены до WARNING: они дублируют
`llm.done` и `http`, но без токенов и без времени ответа.

## Счётчик токенов

Один запрос пользователя — это до 12 вызовов модели, поэтому считается сумма по
всем итерациям агента. Цифры берутся из поля `usage` ответа провайдера, не
оцениваются.

- **В чате** под каждым ответом модели: `18 401 → 1 346 тк · кэш 45% · 23.1 с · модель ×2`.
  Хранится в `chat.jsonl` рядом с `ops` и `changes`; у записей, сделанных до
  этой версии, полей нет — тогда строка не показывается.
- **В полном ответе `/api/health`** — сумма за время жизни процесса (при рестарте
  обнуляется, поэтому рядом отдаётся `since`):
  `"tokens": {"in": 18401, "out": 1346, "cached": 8320, "requests": 2}`.
