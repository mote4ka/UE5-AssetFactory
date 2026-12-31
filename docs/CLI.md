# Справочник команд AssetFactory

[Установка](INSTALL.md) · [Пример первого предмета](../README.ru.md#один-предмет) · [Работа с Fab](FAB.md) · [Материалы](MATERIALS.md) · [Рецепты](VARIANTS.md) · [Диагностика](KNOWLEDGE.md#признаки-ошибки)

Из корня проекта в PowerShell добавляйте перед каждой командой `asset` префикс `uv run --offline --frozen`. Подставляйте вместо `ID` имя каталога в `assets` без пути и расширения. Справку по любой подкоманде даёт `--help`. Флаг uv не блокирует HTTP внутри самой утилиты.

```powershell
uv run --offline --frozen asset --help
uv run --offline --frozen asset build --help
uv run --offline --frozen asset variants --help
uv run --offline --frozen asset weathering --help
uv run --offline --frozen asset fab --help
uv run --offline --frozen asset fab mesh --help
```

## От входа до UE

| Команда | Когда применять | Что проверить |
|---|---|---|
| `asset doctor [ID]` | Перед первым запуском. По умолчанию берёт `concrete_block_01` | `assets/ID/reports/doctor.json`. Для фото может запустить ComfyUI. Любой провал даёт ненулевой код. Рассматривайте готовность каждого этапа отдельно |
| `asset reference ID [ID …]` | Для манифестов с `source.sdxl` | Печатает путь к PNG-кандидату и сохраняет задание. Повтор с тем же ключом использует прежний PNG |
| `asset reference ID --use NAME.png [--threshold 215]` | После осмотра одного кандидата | Только имя из `references/`. Создаёт изолированный RGBA и запись выбора. Для новой версии задайте новый `source.file` |
| `asset build ID --until mesh` | Сгенерировать GLB при необходимости, после выбора собрать форму | Для блока — RAW, HIGH, LOW, UV. Для профилей P2 — RAW, LOW, поля поверхности, FBX. Для нового GLB ожидается остановка `Review GLB` |
| `asset select ID NAME.glb --reason "Результат осмотра" [--replace]` | Закрепить осмотренный GLB по имени из `generated/` | Нужен JSON задания. При замене прежняя запись сохраняется в `generated/history/`. Сама команда не запускает сборку |
| `asset build ID --until export` | Проверить FBX, UCX и три PNG без UE | `assets/ID/export/`, `reports/`, `textures/baked/`. Изменения ещё не поступили в UE |
| `asset build ID --all` | Импорт, проверка и кадры, если изменились входы или результаты | Управляемая папка `/Game/Environment/Props/<stem>` и карта. Сравните `requested` и `saved` в журнале UE |
| `asset validate ID` | Проверить актуальность и повторно прочитать сохранённые пакеты | При устаревших данных сначала нужна сборка. Проверка не восстанавливает повреждённые файлы |
| `asset batch [ID …] --until mesh`, `--until export` или `--all` | Последовательно собрать перечисленные уникальные ID. Без списка берёт [пять штатных предметов](../pipeline/batch.py) | Журнал `runtime/batches/<run>.json`. После обычной ошибки переходит к следующему предмету. Прерывает очередь при `TimeoutError`, `ConnectionError` или ошибке со словом `submission`. После `subprocess.TimeoutExpired` из Blender или UE может продолжить работу |
| `asset scene` | После полной сборки всей пятёрки | Карта `/Game/Maps/L_AssetShowcase`, свежий кадр `assets/concrete_block_01/previews/ue_group.png`. Повтор запускает UE |
| `asset variations` | После `asset scene` сравнить по три копии каждого предмета на отдельной карте | [P3](P3.md) · 24 кадра с двух высот, параметры MI, шесть декалей уровня и замеры в `assets/concrete_block_01/reports/p1/<run>/`. Рабочая карта не меняется |
| `asset weathering [--library] [--seed N] [--until export]` | [P4](P4.md) на 50 контейнерах. Флаг `--library` добавляет по три блока, пакета, шины и дивана. Целый seed от 0 до 4294967295, по умолчанию из [настроек](../materials/weathering.json) | Для запуска UE нужен актуальный `asset scene`. В `assets/concrete_block_01/reports/p1/<run>/` проверьте `inputs.json`, карты, `metrics.json`, кадры и CSV. С `--until export` будут только план и карты |
| `asset variants ID [ID …]` или `asset variants --library` | [Рецепты масок, текстур и декалей](VARIANTS.md). Допускаются `--recipe NAME`, `--count 1..50`, `--seed 0..4294967295` | Одна карта на запуск, три кадра на каждый ID. Файлы `review.html`, `inputs.json` и `metrics.json` в отчётах первого ID. Основные импорты сохраняются |
| `asset variants ID --check` или `asset variants ID --until export` | Проверить JSON и PNG без запуска сборки либо подготовить план и карты по подтверждённому экспорту без UE | Профиль, путь к рецепту, число PNG. При экспорте используйте последний идентификатор запуска |
| `asset build ID --until export --variants` или `asset build ID --all --variants` | Сразу после обычной сборки получить варианты по рецепту данного ID. Поддерживает `--resume` основной сборки | Отдельный журнал этапа `variants`. Если обычный экспорт уже прошёл, исправьте рецепт и повторите `asset variants ID --until export`. После успешного импорта можно повторить `asset variants ID` |
| `asset benchmark` | Сравнить LOW блока с более плотной версией Nanite | Нужны HIGH, импортированный блок и DX12/SM6. Изолированная карта, кадры и `metrics.json` в каталоге прогона. [Метод и ограничения](P2.md#блок-low-и-плотный-вариант-nanite) |

Для `build` и `batch` задайте ровно одну границу и при необходимости добавьте `--resume`. Кеш проверяется всегда. Флаг дополнительно разрешает восстановление прерванной записи и повторное использование проверенного черновика. Он не подтверждает GLB и не обходит защиту ручных правок.

### Параметры рецепта и границы сборки

- `--variants` доступен у `build` вместе с `--until export` или `--all`. Он запускает второй этап с рецептом по умолчанию для одного ID. Отдельных флагов рецепта у `build` и `batch` нет. Передавайте `--recipe`, `--count` и `--seed` команде `asset variants`.
- Задайте либо список уникальных ID, либо `--library`. Указанный через `--recipe NAME` шаблон должен подходить всем выбранным профилям. При отсутствии этого флага CLI ищет `assets/<id>/variation.json`, затем `materials/recipes/<profile>.json`.
- `--check` и `--until export` взаимоисключающие. Без обоих флагов открывается копия UE с выбранными предметами. Нужны актуальные импорты этих ID и три текстуры основного блока. Подробности и [проверка без UE](VARIANTS.md#выбор-режима).

Маска SDXL использует порог 1–254 для тёмного предмета на светлом фоне. Полигон `source.outline` заменяет пороговую сегментацию, а `source.hole` вырезает эллипс. На другом снимке проверьте оба поля. Для поставляемого основного блока используйте сценарий с фотографией `python -m pipeline.reference`.

## Fab и Quixel

Для `UID` подходят идентификатор или ссылка на карточку. Форматы `texture-set` по умолчанию, `fbx`, `glb`, `gltf`. У сетевых команд `search`, `sellers`, `info`, `preview`, `files`, `download` есть взаимоисключающие режимы `--account` для активного сеанса и `--login` для разового входа. Без флага запросы анонимные. Условия, авторизация, размеры карт и команды для [конкретных четырёх архивов](FAB.md#три-скана-на-одном-блоке) описаны отдельно.

| После `asset fab` | Действие |
|---|---|
| `index` | Начать или продолжить [фоновую индексацию названий Megascans](FAB.md#локальный-индекс-megascans). Анонимный запрос, без скачивания картинок и архивов |
| `index --status` · `index --pause` | Показать прогресс или приостановить обход после текущего запроса. Обе команды работают локально |
| `index --check` · `index --auto` | Сверить счётчики категорий и докачать недостающие записи в фоне. Автоматический режим учитывает паузу и `ASSETFACTORY_NO_INDEX=1`. Ручная проверка снимает паузу |
| `index --refresh` · `index --pages N` | Перечитать каталог с начала в фоне или продолжить синхронно до N страниц. Сначала остановите фоновый обход |
| `find "слова" [--type T] [--format F] [--free] [--count N] [--offset N] [--fetch]` | Локальный поиск Quixel по началам слов. Типы `material`, `decal`, `mesh` (синоним `3d-model`), `brush`. Для FBX используйте `find "rock" --type mesh --format fbx`. По умолчанию 5 результатов, максимум 100. Только `--fetch` отправляет запрос и дополняет индекс одной страницей |
| `search [текст] [--quixel] [--free] [--format F] [--count N] [--cursor C]` | Найти предложения. Можно заменить `--quixel` на `--seller ID`. От 1 до 24 результатов, обычно 5. Для продолжения берите `nextCursor` |
| `sellers "имя"` | Найти идентификатор продавца |
| `info UID` и `preview UID` | Метаданные или один PNG выбранной карточки в `runtime/fab/previews`. Повторный анонимный `preview` читает проверенный локальный PNG |
| `accept` | Интерактивное подтверждение Fab EULA лично пользователем для анонимных загрузок |
| `files UID [--format F]` | Сверить варианты, форматы и размеры до скачивания |
| `download UID [--format F] [--file N] [--max-mb N]` | Скачать один вариант. Индексы от 1, по умолчанию первый, лимит 512 МиБ. Повтор сначала проверяет кеш |
| `open [UID]` | Открыть библиотеку или карточку в браузере |
| `import UID PATH [--format F] [--max-mb N]` | Внести скачанный через браузер файл под ключом `local`. Проверьте происхождение и условия вручную |
| `library` | Проверить локальный список, размеры и SHA-256 в `runtime/fab/` |
| `material UID [--file N] [--tile-size-m M]` | Подготовить квадратные BaseColor и Roughness. Примените возвращённые два поля в `surface`. Прямоугольные сканы поддерживаются в [слоях блока](MATERIALS.md#три-слоя-fab) |
| `mesh UID [--file N] [--normal opengl]` | Проверить один FBX в Blender, сохранить измерения, сцену и превью. По умолчанию `directx`. Для материала или меша из ручного импорта замените `--file N` на `--local` |
| `apply UID asset --output NAME (--layer SLOT | --decal SLOT) --normal opengl` | Создать новый рецепт из проверенного локального texture-set. Для слоя задайте `--width-cm`, для прямоугольного скана при необходимости `--area-cm W H`. Исходный рецепт не изменяется. |
| `login`, `status`, `logout` | Войти в Epic через свой OAuth-клиент, проверить срок сеанса или завершить его. Для публичного поиска вход не нужен |

## Вспомогательные сценарии

В таблице для модулей Python также подразумевается префикс `uv run --offline --frozen`. Загрузчики используют сеть при отсутствии входов. Скрипты диагностики P0 пишут прямо в указанные каталоги. Для рабочей библиотеки применяйте `asset build`, который проверяет хеши и сохраняет предыдущую успешную версию.

| Команда | Назначение и ограничения |
|---|---|
| `python -m pipeline.resources` | Загрузить два скана Poly Haven. `--with-hunyuan` добавляет веса формы. `--sdxl` отдельно ставит только веса SDXL. Оба флага вместе дают обе модели и сканы |
| `python -m pipeline.reference` | Фото и фиксированный контур исходного блока. Создаёт маску и PNG заново. Предварительно сохраните собственные правки |
| `python -m pipeline.comfy` | Проверка API и узлов Hunyuan без генерации. `--generate` отправляет отдельное задание для основного блока. Сначала проверьте ранее отправленные задания |
| `python -m pipeline.editor blender calibrate` и `unreal calibrate` | Контроль единиц и осей. Куб 1 м должен стать 100 см. `--verify` у импорта UE проверяет результат |
| `python -m pipeline.editor blender test` | Процедурный блок. `--size` и `--samples` для черновика, `--geometry-only` для меша. `--synthetic-maps` ожидает готовые `runtime/synthetic/BaseColor.png` и `Roughness.png` |
| `python -m pipeline.finish runtime/test_block` | Обработка карт теста. Предполагает имя ConcreteBlock_01. Не применяйте к рабочим выпускам P1/P2 |
| `python -m pipeline.editor unreal test` | Импорт теста 2K в отдельное место. При повторном чтении используйте `--verify` |
| `python -m pipeline.editor play real` | Симуляция столкновения ACharacter с исходным блоком на карте проверки. Результат в `assets/concrete_block_01/reports/ue_play.json`. Проверка движения в вашей игре остаётся отдельной задачей |
| `python -m pipeline.editor capture real` | Старый прямой захват основного блока перезаписывает рабочие кадры. Используйте в отдельной копии. Для актуального результата P1 предпочтительна команда `build --all` |
| `python -m tests.p1_scenarios CASE` | Независимые испытания в копиях. [Список случаев и ограничения](P1.md#порядок-проверок). Пример `multiplier` проверяет изменение только MI |
| `python -m pytest -q` и `python -m pytest -q tests/p2_scenarios.py` | Первая команда проверяет код из чистого клона. Вторая требует пять готовых импортов и общую сцену |

Режимы P0 `blender real --glb PATH` и `unreal real` обращаются к путям основного блока напрямую. Для разовой диагностики используйте отдельную копию. Поддерживаются `--rotate-z` в градусах и `--cage-mm` в миллиметрах. Для профиля блока текущий выбор хранит их в `generated/selected.json`.

### Просмотр в Blender

```powershell
$Blender = uv run --offline --frozen python -c "from pipeline.contract import settings; print(settings()['blender'])"
& $Blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python blender/preview.py -- --out assets/concrete_block_01 --fast
```

- Без `--fast` создаётся полная серия видов блока, включая UCX и скользящий свет. Файлы в `previews` могут обновиться. Скрипт ожидает имя `ConcreteBlock_01`.
- `--inspect-glb PATH` создаёт виды исходного GLB. `--relief` отдельно сравнивает экспорт с процедурным рельефом. Эти режимы взаимоисключающие, а результат эксперимента с рельефом живёт только в Blender.
- Для проверки кандидата до утверждения используйте [blender/review_glb.py](../blender/review_glb.py) по [примеру](../README.ru.md#первый-выбор-формы). Для Fab используйте `asset fab mesh` либо кадры UE варианта блока.
