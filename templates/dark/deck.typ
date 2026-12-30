// Тёмный вариант заглушки: тот же контракт, другая палитра. Служит для проверки выбора шаблона.
// Заглушка корпоративного шаблона. Реализует контракт из спеки (§4):
// шестнадцать функций, каждая функция слайда — ровно одна страница, текстовые
// параметры приходят как content (обёрнуты сервисом в маркер поля),
// data/labels/series — сырые массивы. Пакеты @preview не используются.

// Цвета — из файла оформления шаблона (theme.json): те же имена читает pptx.json.
// Своя палитра, не как у эталона: accent здесь оранжевый, и второй цвет
// эталонной палитры почти с ним сливается на тёмном фоне — группа
// столбцов/линий получала бы два неотличимых оранжевых. Остальные три цвета
// подобраны на контраст друг с другом и с фоном.
#let theme = json("theme.json")
#let accent = rgb(theme.colors.accent)
#let ink = rgb(theme.colors.ink)
#let muted = rgb(theme.colors.muted)
#let negative = rgb(theme.colors.negative) // падение на графиках: читается иначе, чем рост
#let palette = theme.colors.palette.map(rgb)
// Бумага страницы. Объявлена палитрой, а не подразумевается белой: общая часть
// шаблонов красит ею заливки таблицы и заглушки видео (tint ниже), и без неё
// тёмный шаблон снова получил бы светлые серые с потолка.
#let paper = rgb(theme.colors.paper)

// Страница слайда: тело обрезается по границам, переполнение не создаёт
// вторую страницу (контракт «одна функция — одна страница»).
#let slide(body, ..args) = page(
  ..args.named(),
  box(width: 100%, height: 100%, clip: true, body),
)

#let deck(title: none, body) = {
  set document(title: if title == none { "Презентация" } else { title })
  set page(width: 16cm, height: 9cm, margin: (x: 1.1cm, top: 1cm, bottom: 0.8cm), fill: paper)
  set text(font: "DejaVu Sans", size: 11pt, fill: ink, lang: "ru")
  set list(marker: text(fill: accent)[•], spacing: 0.35em)
  body
}

// Кегль по месту: первый из размеров, при котором содержимое влезает в высоту h,
// иначе последний. Пределы из template.json приблизительны — широкие знаки всё
// равно вылезают, и это последний рубеж перед обрезкой.
#let fit-text(h, sizes, body, ..args) = layout(sz => context {
  let pick = sizes.last()
  for s in sizes {
    if measure(width: sz.width, text(size: s, ..args, body)).height <= h {
      pick = s
      break
    }
  }
  text(size: pick, ..args, body)
})

// Заголовок слайда: если в 19pt не помещается в полторы строки, уменьшается до 15pt.
#let heading-block(title) = {
  block(width: 100%, inset: (bottom: 5pt), stroke: (bottom: 1.2pt + accent))[
    #if title == none { v(19pt) } else { fit-text(19pt * 1.5, (19pt, 15pt), title, weight: "bold") }
  ]
  v(0.3cm)
}

// Общая зона тела: страницу целиком уже обрезает slide(), здесь — только ширина
// и клип по ширине. Высоту не задаём: box(height: 1fr) в Typst недопустим.
#let body-area(content) = block(width: 100%, clip: true, content)

// Высота тела страницы — как в deck(): страница минус поля. Слайдам, чьё
// содержимое может не поместиться при пределах модели (agenda — до 7 пунктов,
// comparison — до 5 тезисов в колонке, metrics — до 4 колонок, dual-chart —
// оба графика), эта константа даёт бюджет высоты для measure(), а не число
// на глаз: без него body-area молча обрезает всё, что не влезло (см. clip:
// true выше) — так однажды уже пропадала третья строка повестки.
#let body-h = 9cm - 1cm - 0.8cm

// Низ зоны содержимого на странице: та же граница, по которой slide() обрезает
// тело. Нужен затем, что бюджет «body-h минус измеренная шапка» систематически
// завышен: measure(heading-block(…)) не учитывает ни v(0.3cm) в конце, ни
// отбивку между блоками — при заголовке в 120 знаков она отдаёт 75.14 пт, тогда
// как шапка занимает 101.54. Разницу в ~26 пт до сих пор гасил fit-safety, но
// там, где запаса нет (высота кадра картинки), она уводила содержимое под обрез.
// here().position().y — то же самое место, по которому считает маркер поля,
// поэтому «сколько осталось» получается точно, а не с поправкой на глаз.
#let body-bottom = 9cm - 0.8cm

// Запас между бюджетом и measure(): content, измеренный сам по себе, внутри
// настоящей колонки/грида выходит на несколько пунктов выше, чем показал
// measure() — тот же зазор, что slide-dual-chart уже приходилось учитывать
// отдельно (см. его safety ниже, тоже 24pt, замерено там независимо). Без
// запаса «влезает по measure()» иногда на деле обрезало последнюю строку.
#let fit-safety = 24pt

// Заливка — оттенок чернил на бумаге шаблона, а не зашитый серый. Замер:
// #eeeeee на тёмном шаблоне давал контраст 1.05:1 при минимуме 4.5:1 (заголовок
// таблицы и чётные строки пропадали), а tint(9%) даёт 12.26:1 на тёмном и
// 12.29:1 на светлом, повторяя прежний светлый серый почти в точности.
#let tint(k) = color.mix((ink, k), (paper, 100% - k), space: rgb)

// Заглушка каркаса: слайд сохраняет свой тип, но обязательные данные ещё пусты.
// Служебный текст намеренно нейтральный — его заменят реальные данные после
// наполнения; шаблон лишь показывает, где будет содержимое.
#let placeholder-box(label, height: 5cm) = block(
  width: 100%,
  height: height,
  fill: tint(5%),
  stroke: 0.7pt + tint(28%),
  radius: 4pt,
  inset: 8pt,
)[
  #align(center + horizon, text(fill: muted, size: 10pt, weight: "bold", label))
]

// Готовый список тезисов по месту: тот же приём, что у agenda/comparison —
// кандидаты от крупного к мелкому, берём первый, что уложился в бюджет, иначе
// последний. Список приходит от сервиса уже собранным (он обёрнут в маркер
// поля и правится по клику), поэтому интервал задаётся set-правилом, а не
// аргументом list().
//
// Ширину колонки передаёт вызывающий, и это не мелочь: layout() внутри ячейки
// грида отдаёт размер объемлющего контейнера, а не ячейки. Список в узкой
// колонке (slide-image, slide-chart) мерился бы по всей полосе тела, подгонка
// считала бы, что всё влезает, и текст всё равно уходил под обрез — замерено:
// image 6×200 давал +182 пт уже после подгонки. Так же, по явно посчитанной
// ширине, меряют slide-comparison и slide-columns.
// Нижние ступени лесенки (5pt и мельче) — не размер для чтения, а последний
// рубеж перед молчаливой обрезкой: на самом потолке модели (шесть тезисов по
// 200 знаков рядом с картинкой) читаемого кегля, при котором текст влезает,
// не существует — нужен примерно 4.9pt. Лучше мелко, но целиком, чем крупно и
// с отрезанной половиной; то, что потолок модели упирается в такие ступени, —
// повод сузить пределы в slots, а не растить зону.
#let fit-bullets(
  w, budget, bullets,
  steps: ((11pt, 0.35em), (10pt, 0.3em), (9pt, 0.25em), (8pt, 0.2em), (7pt, 0.16em),
          (6pt, 0.12em), (5.5pt, 0.1em), (5pt, 0.08em), (4.5pt, 0.07em), (4pt, 0.06em)),
) = context {
  let render(step) = {
    let (size, spacing) = step
    set list(spacing: spacing)
    text(size: size, bullets)
  }
  let pick = steps.last()
  for step in steps {
    // Мерить надо block(width: w), а не measure(width: w, …): именованная
    // ширина не доходит до layout() внутри маркера поля, тот берёт ширину
    // объемлющего контейнера, и список в узкой колонке мерился по всей полосе —
    // подгонка считала, что влезает, а текст уходил под обрез. Настоящий блок
    // заданной ширины такой контейнер и создаёт.
    if measure(block(width: w, render(step))).height + fit-safety <= budget {
      pick = step
      break
    }
  }
  render(pick)
}

#let slide-title(title: none, subtitle: none, author: none, department: none) = slide(
  background: place(top, rect(width: 100%, height: 1.1cm, fill: accent)),
)[
  #v(1fr)
  #if title != none { fit-text(2.4cm, (28pt, 22pt, 17pt, 14pt), title, weight: "bold") }
  #v(0.35cm)
  #if subtitle != none { fit-text(1.1cm, (14pt, 12pt, 10pt), subtitle, fill: muted) }
  #v(1.4fr)
  // автор и департамент — отдельные блоки контракта, прижаты к низу слайда;
  // порядок подписи: сначала человек, потом подразделение
  #if author != none { text(size: 10pt, fill: muted, author); linebreak() }
  #if department != none { text(size: 10pt, fill: muted, department) }
]

#let slide-section(title: none, subtitle: none) = slide(fill: accent)[
  #set text(fill: white)
  #v(1fr)
  #if title != none { fit-text(2.4cm, (26pt, 20pt, 16pt, 14pt), title, weight: "bold") }
  #if subtitle != none { v(0.3cm); fit-text(1.0cm, (13pt, 11pt), subtitle) }
  #v(1fr)
]

// Кегль и интерлиньяж списка, при которых до семи пунктов (предел модели)
// укладываются в реально оставшуюся высоту тела — тем же приёмом, что и у
// slide-dual-chart: измеряем кандидатов от крупного к мелкому и берём первый,
// который не превышает бюджет; последний (самый убористый) — если не влез и он.
#let slide-agenda(title: none, items: ()) = slide[
  #heading-block(title)
  #if items.len() == 0 [
    #placeholder-box("Повестка")
  ] else [
  #layout(full-sz => context {
    let budget = body-bottom - here().position().y
    let steps = ((11pt, 0.45em), (10pt, 0.38em), (9pt, 0.3em), (8pt, 0.22em), (7pt, 0.18em))
    let render(step) = {
      let (size, spacing) = step
      text(size: size, enum(spacing: spacing, ..items))
    }
    let pick = steps.last()
    for step in steps {
      if measure(width: full-sz.width, render(step)).height + fit-safety <= budget {
        pick = step
        break
      }
    }
    body-area(render(pick))
  })
  ]
]

// Единственный тяжёлый по телу тип, у которого подгонки не было вовсе: шесть
// тезисов по 200 знаков (предел модели) показывали три, остальное съедал
// clip: true молча. Теперь — тем же fit-bullets, что и у остальных.
#let slide-text(title: none, bullets: none) = slide[
  #heading-block(title)
  #if bullets == none [
    #placeholder-box("Тезисы")
  ] else [
    #layout(full-sz => context {
      let budget = body-bottom - here().position().y
      body-area(fit-bullets(full-sz.width, budget, bullets))
    })
  ]
]

#let slide-image(title: none, bullets: none, image: none, image-size: "medium", caption: none) = slide[
  #heading-block(title)
  #layout(full-sz => context {
    let budget = body-bottom - here().position().y
    // Без картинки (каркас image или пропал ассет) рисуем заглушку кадра:
    // слайд сохраняет задуманный тип, а тезисы остаются рядом, в своей колонке.
    if image == none {
      let img-frac = (small: 0.30, medium: 0.42, large: 0.55).at(image-size)
      let gap = 0.6cm
      let text-w = full-sz.width - img-frac * full-sz.width - gap
      let frame = grid(
        rows: (1fr, auto), row-gutter: 2pt,
        placeholder-box("Картинка", height: 100%),
        if caption != none { text(size: 8pt, fill: muted, caption) } else { [] },
      )
      if bullets == none {
        body-area(block(width: 100%, height: budget, frame))
      } else {
        body-area(grid(
          columns: (1fr, img-frac * 100%), column-gutter: gap,
          fit-bullets(text-w, budget, bullets),
          block(width: 100%, height: budget, frame),
        ))
      }
    } else {
      let img-frac = (small: 0.30, medium: 0.42, large: 0.55).at(image-size)
      let gap = 0.6cm
      // ширина колонки тезисов: полоса тела минус картинка и зазор
      let text-w = full-sz.width - img-frac * full-sz.width - gap
      body-area(grid(
        columns: (1fr, img-frac * 100%), column-gutter: gap,
        [#if bullets != none { fit-bullets(text-w, budget, bullets) }],
        // Высота кадра — не константа и не измерение. Прежние 4.4 см не знали
        // про высоту шапки: при заголовке в 120 знаков тело начинается только
        // на y = 129.89, и кадр с подписью кончался на 309.72 при границе
        // 232.44. Померить подпись заранее тоже нельзя — measure не удерживает
        // ширину внутри маркера поля (см. оговорку у fit-bullets), и подпись
        // считалась двумя строками вместо трёх. Поэтому раскладку делает сам
        // grid: колонка ровно в оставшуюся высоту, подпись занимает своё
        // (auto), кадр — всё остальное (1fr). Ни одно число не берётся на глаз.
        block(height: budget, grid(
          rows: (1fr, auto), row-gutter: 2pt,
          // картинка приходит с width/height 100% и fit: contain — контейнер задаём здесь
          box(width: 100%, height: 100%, image),
          if caption != none { text(size: 8pt, fill: muted, caption) } else { [] },
        )),
      ))
    }
  })
]

// Кегль общий на все колонки и подбирается по самой длинной: разные размеры
// шрифта в соседних блоках читались бы как ошибка вёрстки. Без подбора слайд
// на потолке модели (3 блока по 300 знаков) терял последние строки всех трёх.
#let slide-columns(title: none, blocks: ()) = slide[
  #heading-block(title)
  #if blocks.len() == 0 [
    #placeholder-box("Блоки текста")
  ] else [
  #layout(full-sz => context {
    let budget = body-bottom - here().position().y
    let gap = 0.6cm
    let w = (full-sz.width - gap * (blocks.len() - 1)) / calc.max(blocks.len(), 1)
    let block-body(b, step) = {
      let (hs, ts) = step
      [
        #if b.heading != none { text(size: hs, weight: "bold", b.heading); v(0.2cm) }
        #if b.text != none { text(size: ts, b.text) } else { text(size: ts, fill: muted, "—") }
      ]
    }
    let steps = ((11pt, 9.5pt), (10pt, 8.5pt), (9pt, 7.5pt), (8pt, 6.5pt), (7pt, 6pt), (6pt, 5.5pt))
    let pick = steps.last()
    for step in steps {
      // block(width: w), а не measure(width: w, …) — см. оговорку у fit-bullets
      let tallest = calc.max(0pt, ..blocks.map(b => measure(block(width: w, block-body(b, step))).height))
      if tallest + fit-safety <= budget {
        pick = step
        break
      }
    }
    body-area(grid(
      columns: blocks.map(_ => 1fr), column-gutter: gap,
      ..blocks.map(b => block-body(b, pick)),
    ))
  })
  ]
]

// Обе колонки на одном кегле, иначе разные объёмы тезисов дали бы разные
// размеры шрифта слева и справа — измеряем по более длинной стороне.
#let slide-comparison(title: none, left: (:), right: (:)) = slide[
  #heading-block(title)
  #layout(full-sz => context {
    let budget = body-bottom - here().position().y
    let gap = 0.7cm
    let w = (full-sz.width - gap) / 2
    let side-block(side, step) = {
      let (size, spacing) = step
      [
        #if side.heading != none { text(weight: "bold", fill: accent, side.heading); v(0.2cm) }
        // bullets приходит массивом маркеров (не готовым list()) — оборачиваем сами
        #if side.bullets != none { text(size: size, list(spacing: spacing, ..side.bullets)) } else { placeholder-box("Пункты", height: 3cm) }
      ]
    }
    let steps = ((9.5pt, 0.35em), (8.5pt, 0.28em), (7.5pt, 0.22em), (6.5pt, 0.16em),
                 (6pt, 0.14em), (5.5pt, 0.12em), (5pt, 0.1em), (4.5pt, 0.08em), (4pt, 0.06em))
    let pick = steps.last()
    for step in steps {
      if calc.max(
        measure(width: w, side-block(left, step)).height,
        measure(width: w, side-block(right, step)).height,
      ) + fit-safety <= budget {
        pick = step
        break
      }
    }
    body-area(grid(
      columns: (1fr, 1fr), column-gutter: gap,
      side-block(left, pick), side-block(right, pick),
    ))
  })
]

#let slide-quote(text: none, author: none) = slide[
  #if text == none [
    #align(center + horizon, placeholder-box("Цитата"))
  ] else [
    #v(1fr)
    #fit-text(3.2cm, (20pt, 17pt, 14pt), text, weight: "bold")
    #if author != none { v(0.4cm); std.text(size: 10pt, fill: muted, author) }
    #v(1fr)
  ]
]

// Столбчатая диаграмма со знаком: общая нулевая линия, подписи категорий —
// единой строкой под всей зоной графика. Одна серия — столбец красится по
// знаку (рост accent, падение negative), подпись значения с внешней стороны
// столбца. Несколько серий — в каждой категории ряды встают группой друг
// рядом с другом с небольшим зазором, цвет ряда — из общей палитры; подписи
// значений на столбцах убраны (их называет легенда в slide-chart), иначе
// подписи соседних столбцов налезали бы друг на друга.
// height — зона столбцов на оба знака; параметр, а не константа, потому что
// slide-chart уменьшает её, когда сверху уже стоит легенда (иначе подписи
// категорий под графиком обрезаются клипом body-area).
#let bars(labels, series, unit, height: 3.4cm) = {
  if labels.len() == 0 or series.len() == 0 {
    return placeholder-box("График", height: height)
  }
  let all = series.map(s => s.values).flatten()
  let hi = calc.max(0, ..all)
  let lo = calc.min(0, ..all)
  // Вырожденные данные — все значения нулевые. В hi и lo всегда подмешан 0,
  // поэтому при нулевых значениях они оба нули, размах схлопывается, и up/down
  // по формуле дают ноль: коробка столбцов становится 2*lab независимо от
  // запрошенной высоты. График перестаёт занимать отведённое место, а высота
  // стороны dual-chart перестаёт слушаться chart-h вовсе — замерено, «мебель»
  // стороны выходила 105.85 пт при бюджете 102.55 и уходила под обрез на +3.30
  // одинаково при любой chart-h (оттого правки самой chart-h ничего и не меняли).
  // На тех же данных, но ненулевых, тот же слайд шёл с запасом −20.51.
  // При нулевом размахе отдаём зону целиком положительной части: рисовать нечего,
  // но место занять надо — тогда геометрия снова линейна по высоте.
  let flat = hi - lo <= 0
  let span = calc.max(hi - lo, 0.000001)
  let full = height                      // высота зоны столбцов на оба знака
  let lab = 0.42cm                       // полоса под подпись значения над/под столбцом
  let up = if flat { full } else { full * hi / span }
  let down = if flat { 0pt } else { full * (-lo) / span }
  let cols = labels.map(_ => 1fr)
  let n = series.len()
  let gutter = 1.5pt                     // зазор между столбцами одной группы
  let w = (100% - gutter * (n - 1)) / n
  let value-label(v) = text(size: 8pt, str(v) + if unit != none { " " + unit } else { "" })
  let slot(i) = box(width: 100%, height: lab + up + down + lab)[
    #if n == 1 {
      let v = series.at(0).values.at(i)
      let h = calc.max(full * calc.abs(v) / span, 1pt)
      if v >= 0 {
        place(bottom + center, dy: -lab - down,
          rect(width: 100%, height: h, fill: accent, radius: (top: 2pt)))
        place(bottom + center, dy: -lab - down - h - 3pt, value-label(v))
      } else {
        place(top + center, dy: lab + up,
          rect(width: 100%, height: h, fill: negative, radius: (bottom: 2pt)))
        place(top + center, dy: lab + up + h + 3pt, value-label(v))
      }
    } else {
      for (k, s) in series.enumerate() {
        let v = s.values.at(i)
        let h = calc.max(full * calc.abs(v) / span, 1pt)
        let color = palette.at(calc.rem(k, palette.len()))
        let dx = k * (w + gutter)
        if v >= 0 {
          place(bottom + left, dx: dx, dy: -lab - down,
            rect(width: w, height: h, fill: color, radius: (top: 2pt)))
        } else {
          place(top + left, dx: dx, dy: lab + up,
            rect(width: w, height: h, fill: color, radius: (bottom: 2pt)))
        }
      }
    }
  ]
  box(width: 100%)[
    #grid(columns: cols, column-gutter: 0.35cm, ..labels.enumerate().map(((i, _)) => slot(i)))
    #place(top + left, dy: lab + up,
      line(start: (0pt, 0pt), end: (100%, 0pt), stroke: 0.5pt + muted))
  ]
  // Строка подписей категорий росла без всякого предела: 24 подписи по 30 знаков
  // в колонках по ~14 пт переносятся каждая на несколько строк и в одиночку
  // перерастают полосу — оттого chart по верхнему пределу давал +38.33, а сторона
  // dual-chart +43.83. У lines() этой беды нет: там подписи place-ятся в коробку
  // постоянной высоты и вниз ничего не двигают. Подписи приходят сырыми строками,
  // без маркеров поля, поэтому measure() им можно верить (ср. оговорку
  // у fit-bullets) — ужимаем кегль, пока строка не уляжется в свою долю высоты.
  layout(sz => context {
    let row(size) = grid(columns: cols, column-gutter: 0.35cm, align: center,
      ..labels.map(l => text(size: size, fill: muted, l)))
    let sizes = (8pt, 7pt, 6pt, 5pt, 4.5pt, 4pt)
    let pick = sizes.last()
    for cand in sizes {
      if measure(block(width: sz.width, row(cand))).height <= 0.9cm {
        pick = cand
        break
      }
    }
    row(pick)
  })
}

// Линейный график: одна или несколько серий, точки соединены кривой,
// цвет ряда — из общей палитры. height — как в bars(): убавляется слайдом,
// когда сверху рисуется легенда.
#let lines(labels, series, height: 3.4cm) = {
  if labels.len() == 0 or series.len() == 0 {
    return placeholder-box("График", height: height)
  }
  let all = series.map(s => s.values).flatten()
  let hi = calc.max(1, ..all)
  let lo = calc.min(0, ..all)
  layout(sz => {
    let w = sz.width
    let h = height
    let pad = 1cm // чтобы крайние точки и подписи не обрезались
    let n = labels.len()
    let xstep = (w - 2 * pad) / calc.max(n - 1, 1)
    let y(v) = h - h * ((v - lo) / (hi - lo))
    box(width: w, height: h + 0.6cm)[
      #place(top + left, line(start: (0pt, y(0)), end: (w, y(0)), stroke: 0.5pt + muted))
      #for (i, s) in series.enumerate() {
        let color = palette.at(calc.rem(i, palette.len()))
        let pts = s.values.enumerate().map(((j, v)) => (pad + xstep * j, y(v)))
        place(top + left, curve(
          stroke: 1.5pt + color,
          curve.move(pts.at(0)),
          ..pts.slice(1).map(p => curve.line(p)),
        ))
        for p in pts {
          place(top + left, dx: p.at(0) - 2pt, dy: p.at(1) - 2pt, circle(radius: 2pt, fill: color))
        }
      }
      #for (j, l) in labels.enumerate() {
        place(top + left, dx: pad + xstep * j - 1cm, dy: h + 3pt,
          box(width: 2cm, align(center, text(size: 7pt, fill: muted, l))))
      }
    ]
  })
}

#let slide-chart(title: none, kind: "line", labels: (), series: (), unit: none, bullets: none) = slide[
  #heading-block(title)
  // столбцы: знак у одной серии красится, у нескольких — палитра по рядам;
  // линии: как раньше, легенда сверху. Легенда занимает часть высоты над
  // графиком — зону графика убавляем ровно настолько, чтобы подписи
  // категорий под ним не съехали под клип body-area (замерено рендером).
  #let show-legend = kind == "line" or series.len() > 1
  #let chart-h = if show-legend { 2.9cm } else { 3.4cm }
  #let chart = if kind == "bar" { bars(labels, series, unit, height: chart-h) } else { lines(labels, series, height: chart-h) }
  // Единица печатается один раз на всю легенду, а не у каждого ряда: она у рядов
  // общая, а при четырёх рядах единица в 60 знаков повторялась четырежды — 248
  // знаков одной только единицы. Легенда переносилась на несколько строк и
  // сдвигала вниз колонку выводов: замерено +27.77 пт под обрез на обоих
  // шаблонах, ровно столько же давали имена рядов по 60 знаков.
  // Имя ряда — обычным текстом, а не внутри box: box с автоширины не переносит
  // содержимое вовсе, и имя в 120 знаков занимало целую строку независимо от
  // кегля. Оттого легенда из четырёх таких имён выходила 134.25 пт на 8pt и
  // всё ещё 65.45 пт на нижней ступени 4.5pt — вдвое выше своего потолка.
  // В боксе остаётся только квадратик цвета: ему переноситься нельзя.
  #let legend-at(size) = {
    series.enumerate().map(((i, s)) => {
      box(width: size, height: size, fill: palette.at(calc.rem(i, palette.len())))
      h(3pt)
      text(size: size, s.name)
      h(10pt)
    }).join()
    if unit != none { text(size: size, fill: muted, ", " + unit) }
  }
  // Кегль легенды — по месту, как у остального: легенде отводится не больше
  // трети оставшейся полосы, иначе она съедает то, что подписывает. Имена рядов
  // и единица приходят сырыми строками, без маркеров поля, поэтому measure()
  // здесь можно верить (см. оговорку у fit-bullets).
  // Легенде отведена ПОСТОЯННАЯ высота, а не «сколько получится». Пока высота
  // зависела от длины имён, от них же зависел и бюджет колонки выводов, и кривая
  // ёмкости выходила рваной: имя в 80 знаков влезало (−1.77), а в 60, 40, 30, 24
  // и 20 — нет (+0.98…+2.30), потому что на коротком имени лестница брала ступень
  // крупнее и съедала выигрыш. Предел на имя такую дыру не закрывает — для этого
  // понадобился бы минимум, а не максимум. Кегль подбирается под эту высоту,
  // а что не уместилось и на нижней ступени, ОБРЕЗАЕТСЯ — и обрезается молча,
  // так что размен стоит назвать честно. Замер: четыре имени по 120 знаков
  // с единицей в 120 дают натуральные 36.49 пт при коробке 21.26 — видно два
  // имени из четырёх, единицы нет вовсе; у стороны dual-chart три имени по 120
  // дают 67.06 пт при коробке 14.17 — не видно ни одного, включая первое.
  // На правдоподобных именах (16 знаков) видно всё. Сказать «нечитаемо при
  // любом кегле» было бы преуменьшением: теряется содержимое, а не только
  // читаемость. Взамен бюджет соседней колонки перестаёт зависеть от длины
  // имён — без этого ёмкость шла зубцами (см. model.py у UNIT_MAX и спеку §4).
  #let legend-h = 0.75cm
  #if show-legend {
    block(height: legend-h, clip: true, layout(sz => context {
      let sizes = (8pt, 7pt, 6pt, 5pt, 4.5pt, 4pt)
      let pick = sizes.last()
      for cand in sizes {
        if measure(block(width: sz.width, legend-at(cand))).height <= legend-h {
          pick = cand
          break
        }
      }
      legend-at(pick)
    }))
    v(0.15cm)
  }
  // Колонка выводов — та же подгонка, что у slide-text, но в узкой колонке и от
  // прежнего кегля 9.5pt вниз: без неё четыре вывода по 200 знаков (предел
  // модели) показывали примерно один. Бюджет — тело минус шапка и легенда.
  #if bullets == none { chart } else {
    layout(full-sz => context {
      // здесь мы уже стоим ниже шапки и легенды, поэтому вычитать их отдельно
      // не нужно: here() и так показывает, сколько осталось до низа полосы
      let budget = body-bottom - here().position().y
      let gap = 0.6cm
      // колонка выводов — треть полосы за вычетом зазора (грид 2fr : 1fr)
      let text-w = (full-sz.width - gap) / 3
      grid(
        columns: (2fr, 1fr), column-gutter: gap, chart,
        fit-bullets(
          text-w, budget, bullets,
          steps: ((9.5pt, 0.3em), (8.5pt, 0.25em), (7.5pt, 0.2em), (6.5pt, 0.16em),
                  (6pt, 0.12em), (5.5pt, 0.1em), (5pt, 0.08em), (4.5pt, 0.07em), (4pt, 0.06em)),
        ),
      )
    })
  }
]

// Два графика рядом: та же пара bars/lines, что и в slide-chart, но без
// общих bullets — у каждой стороны легенда (по тому же правилу, что в
// slide-chart: линии — всегда, столбцы — от двух серий, только компактнее —
// колонка вдвое уже) и подпись под графиком.
//
// Высоту графика каждая сторона считает сама, а не берёт готовое число:
// у столбцов после самого графика есть ещё строка подписей категорий,
// у линий — нет, а между соседними блоками (легенда/график/подпись) Typst
// сам добавляет отступы, которые на глаз не предсказать. Поэтому вместо
// констант — измерение: собираем ту же стопку (легенда, если есть, график
// пробной высоты, подпись, если есть) целиком и меряем её реальную высоту;
// разница между этим измерением и пробной высотой графика — это «всё
// остальное» (легенда, отступы, строка категорий), и высота графика — это
// оставшееся место минус «всё остальное». Раньше числа 2.6cm/3cm были
// подобраны на глаз и либо обрезали подпись (столбцы с легендой — обе серии
// на «Центр/Север/Юг»), либо занижали график там, где место было (одна серия
// без легенды) — правило §7 требует высоту от содержимого, а не с потолка.
#let slide-dual-chart(title: none, left: (:), right: (:)) = slide[
  #heading-block(title)
  #layout(full-sz => context {
    // сколько осталось под шапкой — по месту, а не измерением шапки:
    // measure(heading-block(…)) занижает её примерно на 26 пт (см. body-bottom)
    let budget = body-bottom - here().position().y
    body-area(grid(
      columns: (1fr, 1fr), column-gutter: 0.7cm,
      ..(left, right).map(side => layout(sz => context {
        let show-legend = side.kind == "line" or side.series.len() > 1
        // единицу называет легенда — как в slide-chart. Иначе unit, объявленный
        // спекой полем стороны, не показывался нигде: bars() печатает его только
        // у единственной серии, а у линий подписей значений нет вовсе.
        // единица — один раз на легенду, а не у каждого ряда (см. slide-chart)
        // имя ряда — обычным текстом, не внутри box: box не переносит содержимое,
        // и имя в 120 знаков занимало целую строку (см. slide-chart). У стороны
        // dual-chart это стоило дороже всего: «остальное» разрасталось до 225–270 пт
        // при бюджете 102.55, chart-h уходил в −146…−191, график схлопывался,
        // а остаток всё равно не влезал — отсюда неподвижные +43.83.
        let legend-at(size) = {
          side.series.enumerate().map(((i, s)) => {
            box(width: size, height: size, fill: palette.at(calc.rem(i, palette.len())))
            h(2pt)
            text(size: size, s.name)
            h(6pt)
          }).join()
          if side.unit != none { text(size: size, fill: muted, ", " + side.unit) }
        }
        // Кегль легенды подбирается, а не берётся жёстким 6.5pt. Замер: на потолке
        // модели легенда стороны занимала 141.10 пт — больше всего бюджета стороны
        // (102.55), из-за чего «остальное» перерастало полосу, chart-h уходил
        // в минус, график схлопывался, а высота переставала зависеть от входа
        // вовсе: +43.83 держались хоть при именах в 120 знаков, хоть в 16.
        // Потолок — треть бюджета, как у slide-chart.
        // и здесь высота легенды постоянная — по той же причине, что в slide-chart:
        // иначе «остальное» зависит от длины имён, а с ним и высота графика
        let legend-h = 0.5cm
        let legend = if show-legend {
          block(height: legend-h, clip: true, {
            let sizes = (6.5pt, 6pt, 5.5pt, 5pt, 4.5pt, 4pt)
            let pick = sizes.last()
            for cand in sizes {
              if measure(block(width: sz.width, legend-at(cand))).height <= legend-h {
                pick = cand
                break
              }
            }
            legend-at(pick)
          })
        }
        let caption = if side.caption != none { align(center, text(size: 8pt, fill: muted, side.caption)) }
        // Стопка стороны: ею же и меряем, и рисуем — на одной и той же высоте.
        let build(h) = [
          #if legend != none { legend; v(0.1cm) }
          #if side.kind == "bar" { bars(side.labels, side.series, side.unit, height: h) } else { lines(side.labels, side.series, height: h) }
          #if caption != none { v(2pt); caption }
        ]
        // измеренная стопка вне страницы выходит короче той же стопки внутри
        // настоящей колонки грида — запас берёт эту разницу с небольшим избытком.
        // Поднимать его бесполезно: угол на одной подписи к нему нечувствителен
        // (замер: 24 → 30 пт сдвинули все работающие случаи ровно на 6 пт, а
        // +3.30 не сдвинули совсем), зато каждый исправный dual-chart терял
        // на этом 6 пт высоты графика.
        let safety = 24pt
        // Высота подгоняется к бюджету по замеру той самой стопки, которую и
        // рисуем, а не экстраполяцией от пробного графика. Шаг сходится сразу
        // (стопка линейна по h при фиксированной раскладке), второй — страховка.
        //
        // Оговорка, чтобы никто не искал тут вчерашнюю причину: переполнение
        // на вырожденных (нулевых) данных лечится НЕ здесь, а в bars() — там
        // коробка столбцов схлопывалась и переставала зависеть от высоты, так
        // что ни эта подгонка, ни величина safety на него не влияли вовсе.
        let chart-h = budget - safety
        for _ in range(2) {
          chart-h += (budget - safety) - measure(width: sz.width, build(chart-h)).height
        }
        build(chart-h)
      })),
    ))
  })
]

// Колонки прижаты к верху (не к середине — «horizon» давал лесенку сам по
// себе), а значение, подпись и дельта — три строки грида, а не переводы
// строки внутри одной ячейки: перевод строки делает высоту ячейки зависимой
// от того, перенеслись ли именно её значение или подпись на вторую строку,
// и колонки с разным числом строк съезжают друг относительно друга. Строкой
// грид выравнивает все ячейки одной строки по высоте самой высокой — подписи
// и дельты остаются на одной высоте, сколько бы строк ни занял самый длинный
// value по соседству. Кегль — тем же измерением, что у agenda/comparison: до
// четырёх колонок (предел модели) должны уложиться в бюджет тела, не срезая
// нижнюю дельту.
#let slide-metrics(title: none, items: ()) = slide[
  #heading-block(title)
  #if items.len() == 0 [
    #placeholder-box("Показатели")
  ] else [
  #layout(full-sz => context {
    let budget = body-bottom - here().position().y
    let gap = 0.5cm
    let cols = items.map(_ => 1fr)
    let value-cell(m, vs) = if m.value == none or m.value == "" {
      text(size: vs, fill: muted, "—")
    } else {
      text(size: vs, weight: "bold", m.value)
    }
    let label-cell(m, ls) = if m.label != none { text(size: ls, fill: muted, m.label) } else { [] }
    let delta-cell(m, ds) = if m.delta != none {
      text(size: ds, fill: if m.trend == "down" { negative } else if m.trend == "up" { accent } else { muted }, m.delta)
    } else { [] }
    let rows(step) = {
      let (vs, ls, ds) = step
      items.map(m => value-cell(m, vs)) + items.map(m => label-cell(m, ls)) + items.map(m => delta-cell(m, ds))
    }
    let build(step) = grid(
      columns: cols, column-gutter: gap, row-gutter: 4pt, align: center + top,
      ..rows(step),
    )
    let steps = ((28pt, 9pt, 9pt), (22pt, 8pt, 8pt), (18pt, 7pt, 7pt), (14pt, 6.5pt, 6.5pt),
                 (11pt, 6pt, 6pt), (9pt, 5.5pt, 5.5pt))
    let pick = steps.last()
    for step in steps {
      if measure(width: full-sz.width, build(step)).height + fit-safety <= budget {
        pick = step
        break
      }
    }
    body-area(build(pick))
  })
  ]
]

// Кегль и поля ячеек — по месту: восемь строк по шесть ячеек (потолок модели)
// на прежних жёстких 9pt уходили под обрез на сотню пунктов, и восьмая строка
// пропадала молча. Отступ ячейки убавляется вместе с кеглем: на восьми строках
// он весит не меньше самого текста.
#let slide-table(title: none, header: (), rows: (), numeric: ()) = slide[
  #heading-block(title)
  #if header.len() == 0 [
    #placeholder-box("Таблица")
  ] else [
  #layout(full-sz => context {
    let budget = body-bottom - here().position().y
    let build(step) = {
      let (size, pad) = step
      table(
        columns: header.map(_ => 1fr),
        align: numeric.map(n => if n { right } else { left }),
        stroke: 0.5pt + tint(18%),
        inset: pad,
        fill: (_, y) => if y == 0 { tint(9%) } else if calc.even(y) { tint(4%) },
        table.header(..header.map(h => text(size: size, weight: "bold", h))),
        ..rows.flatten().map(c => text(size: size, c)),
      )
    }
    let steps = ((9pt, 5pt), (8pt, 4pt), (7pt, 3.5pt), (6pt, 3pt), (5.5pt, 2.5pt),
                 (5pt, 2pt), (4.5pt, 1.5pt), (4pt, 1.2pt))
    let pick = steps.last()
    for step in steps {
      if measure(block(width: full-sz.width, build(step))).height + fit-safety <= budget {
        pick = step
        break
      }
    }
    body-area(build(pick))
  })
  ]
]

// Высота кадров — из оставшейся полосы, а не константами 1.7/3.6 см: при
// четырёх картинках с подписями второй ряд уходил под обрез на 90 пт. Подпись
// внутри ячейки берёт своё (auto), кадр — остальное (1fr); мерить подпись
// заранее нельзя, см. оговорку у fit-bullets.
#let slide-gallery(title: none, images: ()) = slide[
  #heading-block(title)
  #if images.len() == 0 [
    #placeholder-box("Галерея")
  ] else [
  #layout(full-sz => context {
    let budget = body-bottom - here().position().y
    let two-rows = images.len() == 4
    let rg = 0.3cm
    let cell-h = if two-rows { (budget - rg) / 2 } else { budget }
    let cell(p) = block(height: cell-h, grid(
      rows: (1fr, auto), row-gutter: 2pt,
      box(width: 100%, height: 100%, p.image),
      if p.caption != none { text(size: 8pt, fill: muted, p.caption) } else { [] },
    ))
    body-area(grid(
      columns: if two-rows { (1fr, 1fr) } else { images.map(_ => 1fr) },
      column-gutter: 0.4cm, row-gutter: rg,
      ..images.map(cell),
    ))
  })
  ]
]

// Кадр — в оставшуюся полосу, а не жёсткие 3.6 см: подпись под ним уходила
// под обрез на 32 пт. Раскладку делает grid, как у картинки и галереи.
#let slide-video(title: none, poster: none, url: none, caption: none) = slide[
  #heading-block(title)
  #layout(full-sz => context {
    let budget = body-bottom - here().position().y
    let frame = box(width: 100%, height: 100%, fill: if poster == none { tint(12%) } else { none })[
      #if poster != none { poster }
      #place(center + horizon, circle(radius: 0.6cm, fill: accent.transparentize(20%))[
        #align(center + horizon, text(fill: white, size: 14pt, "▶"))
      ])
    ]
    body-area(block(height: budget, grid(
      rows: (1fr, auto), row-gutter: 2pt,
      if url == none { frame } else { link(url, frame) },
      if caption != none { text(size: 8pt, fill: muted, caption) } else { [] },
    )))
  })
]

#let slide-final(title: none, contact: none) = slide(fill: accent)[
  #set text(fill: white)
  #v(1fr)
  // автокегль, как у титульного и разделительного: заголовок в 120 знаков
  // жёстким 28pt уходил под обрез на 88 пт
  #if title != none { fit-text(2.6cm, (28pt, 22pt, 17pt, 14pt), title, weight: "bold") }
  #if contact != none { v(0.4cm); fit-text(1.0cm, (12pt, 11pt, 10pt), contact) }
  #v(1fr)
]
