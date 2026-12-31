# AssetFactory для Unreal Engine 5

[English](README.md) · **Русский**

AssetFactory помогает художнику и агенту Codex создавать фотореалистичные статические ассеты для UE5. Выберите [тип предмета](#библиотека) и начните с фотографии или описания. На выходе получите модель в реальном масштабе, простую коллизию, PBR-материал и сцену для проверки в Unreal Editor.

**Фото или изображение из SDXL → Hunyuan3D 2.0 → GLB → Blender и PBR → FBX + 3 PNG → UE5**

SDXL создаёт референс по тексту, Hunyuan3D восстанавливает форму по изображению. Обе модели работают локально через ComfyUI. Агент запускает команды, проверяет отчёты и помогает настроить материал. Художник выбирает форму и оценивает её в игре. После загрузки весов и исходников все шаги сборки можно выполнить вручную без интернета.

[Быстрый старт](#быстрый-старт) · [Генерация по тексту](#входы-остальных-предметов) · [Материалы](#фотореалистичный-материал) · [Варианты и декали](#вариативные-материалы-и-декали-при-генерации) · [Слои Fab](#многослойный-бетон-из-fab) · [Установка](docs/INSTALL.md) · [Агентам](AGENTS.md) · [Все команды](docs/CLI.md) · [Передача ассетов](docs/HANDOFF.md)

## Скачать для Windows x64

[Скачайте переносную сборку](https://github.com/mote4ka/UE5-AssetFactory/releases/latest). Полностью распакуйте `AssetFactory-*-windows-x64.zip` в доступную для записи папку с коротким путём. Запустите **AssetFactory.exe**. В [приложении для Windows](docs/DESKTOP.md) можно выбрать предмет, сверить габариты, посмотреть кадры UE5, проверить рецепт, настроить число вариантов и seed, запустить экспорт или импорт. В разделе «Megascans → Меши» доступен поиск по названию с загрузкой превью выбранной модели. Для окна требуется WebView2.

Откройте PowerShell в распакованной папке `AssetFactory` или запустите `asset.exe` двойным щелчком для проверки пяти штатных рецептов.

```powershell
.\asset.exe --version
.\asset.exe variants --library --check
.\asset.exe --help
```

Ожидаемый результат — `OK recipes`. Первая проверка создаст недостающие настройки из шаблонов. Укажите пути к нужным инструментам в `config.local.toml`. CLI, Python, NumPy и Pillow входят в ZIP. Отдельно установите Blender для экспорта, ComfyUI с весами для генерации и UE5 для импорта в редактор.

В переносной версии пропустите установку Git и uv. В примерах ниже заменяйте `uv run --offline --frozen asset` на `.\asset.exe`, а `uv run --frozen python` и `uv run --offline --frozen python` на `.\python\python.exe`. Для тестов разработки используйте исходники.

## Быстрый старт

Соберём по фотографии **бетонный блок 180 × 45 × 65 см** с порами, ржавыми потёками под петлями и трафаретом «Б-17». Проверим результат с высоты глаз в UE5. Для первого импорта выбран `concrete_block_01`. Его текстуры нужны при создании общего мастер-материала остальных четырёх предметов.

[1. Установить инструменты](#первый-запуск-на-новой-машине) → [2. Подготовить фото и веса](#подготовка-основного-блока) → [3. Создать форму](#первый-выбор-формы) → [4–5. Запечь PBR](#фотореалистичный-материал) → [6. Импортировать в UE5](#экспорт-в-unreal-engine-5)

**Задание для Codex.** Откройте корень репозитория и передайте агенту этот текст. Все команды для ручной сборки приведены ниже.

> Прочитай AGENTS.md и docs/AGENTS.md. Проверь окружение и входы concrete_block_01. Создай форму по фото из reference.json через локальный Hunyuan3D. Покажи маску и два ракурса GLB. После моего выбора запеки rough_concrete в 2K с износом и маркировкой из манифеста. Покажи крупный план при свете слева и справа. Импортируй блок в AssetValidation, запусти validate и сообщи габариты, результат проверки коллизии, пути к кадрам и журналу.

### Первый запуск на новой машине

**1. Настройте сборку из исходников.** На Windows x64 установите [Git](https://git-scm.com/download/win), [uv](https://docs.astral.sh/uv/getting-started/installation/), драйвер NVIDIA, [Blender с Cycles](https://www.blender.org/download/) и Unreal Engine 5. Распакуйте [ComfyUI Portable для NVIDIA x64](https://github.com/Comfy-Org/ComfyUI/releases).

Проверенная конфигурация — RTX 3060 12 ГБ, 32 ГБ ОЗУ, Blender 5.3.1 и UE 5.8.4. На 12 ГБ VRAM запускайте по одному заданию.

Выполняйте команды по очереди в PowerShell. Если репозиторий уже клонирован, откройте его корень и начните с третьей строки.

```powershell
git clone --config core.autocrlf=false --config core.excludesFile=git-excludes.txt https://github.com/mote4ka/UE5-AssetFactory.git
Set-Location UE5-AssetFactory
uv run --no-project --python 3.11 setup_workspace.py
git check-ignore config.local.toml
nvidia-smi
```

[Скрипт настройки](setup_workspace.py) устанавливает зависимости по `uv.lock`, подключает исключения Git и создаёт недостающие локальные настройки. Убедитесь, что `git check-ignore` вывел `config.local.toml`. Сверьте этот файл с [примером](config.example.toml).

| Поле в `[local]` | Что указать |
|---|---|
| `portable` | Каталог с `run_nvidia_gpu.bat`, `python_embeded/python.exe` и `ComfyUI/main.py` |
| `comfy_url` | `http://127.0.0.1:8188` или порт вашей установки. CLI сам запустит Portable, если сервер выключен |
| `blender` и `unreal` | Полные пути к `blender.exe` и `UnrealEditor-Cmd.exe` |
| `project` | Оставьте `validation/AssetValidation.uproject`. В нём включены Python Editor Script Plugin и Editor Scripting Utilities |

### Подготовка основного блока

**2. Загрузите модель, скан и фотографию.** Сначала проверьте [условия использования ресурсов](docs/KNOWLEDGE.md#происхождение-ресурсов) и [настройку ComfyUI](docs/INSTALL.md#локальная-генерация). Для этого примера нужны Hunyuan3D 2.0 (4,93 ГБ) и карты бетона Poly Haven. SDXL пригодится [для старта с текста](#входы-остальных-предметов).

**Если GLB уже выбран**, восстановите [PNG, GLB и запись выбора](docs/HANDOFF.md#передача-выбранной-формы), загрузите карты командой `uv run --frozen python -m pipeline.resources` и переходите к [материалу](#фотореалистичный-материал).

**Для штатного примера** выполните все три команды. Заранее сохраните ручные правки. `pipeline.reference` заново создаёт маску и `isolated.png` по [контуру исходной фотографии](assets/concrete_block_01/reference.json).

**Для своего фото** такого же ограждения пропустите `pipeline.reference`. До запуска `doctor` положите в `assets/concrete_block_01/references/isolated.png` изображение RGBA 1024 × 1024 без фона и падающей тени.

```powershell
uv run --frozen python -m pipeline.resources --with-hunyuan
uv run --frozen python -m pipeline.reference
uv run --offline --frozen asset doctor concrete_block_01
```

- После `pipeline.reference` откройте `check_white.png` и `check_black.png` в `assets/concrete_block_01/references/`. На обоих фонах должны сохраниться петли и вырез снизу.
- В выводе `doctor` проверьте `gpu`, `weights`, `comfy_api` (CUDA), `blender` и `maps`. До первого выбора формы ожидается `selection FAIL` и ненулевой код выхода. Остальные ошибки разбирайте отдельно. Без установленного UE можно дойти до `--until export`.

### Первый выбор формы

**3. Сгенерируйте модель по изображению.** В [манифесте блока](assets/concrete_block_01/manifest.json) уже заданы путь `source.file` и `shape.seed = 42891`.

```powershell
uv run --offline --frozen asset build concrete_block_01 --until mesh
```

Первая генерация заканчивается сообщением `Review GLB` и кодом выхода 1. При повторе с теми же входами CLI покажет сохранённого кандидата. В ответ на `Read-Host` введите точное имя файла с расширением, без пути. При работе через агента подставьте имя напрямую в переменную `$candidate`. Следующие команды создадут два изображения рядом с кандидатом в `assets/concrete_block_01/generated/`.

```powershell
$candidate = Read-Host "Имя файла из Review GLB, включая .glb"
$Blender = uv run --offline --frozen python -c "from pipeline.contract import settings; print(settings()['blender'])"
& $Blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python blender/review_glb.py -- "assets/concrete_block_01/generated/$candidate"
```

Сравните `*_front.png` и `*_underside.png` с фотографией. Проверьте наклон граней, опоры, нижний вырез и обе петли. Если модель слилась с фоном или появилась лишняя подставка, исправьте маску или смените `shape.seed` и повторите шаг 3. Закрепите удачный вариант с причиной выбора.

```powershell
uv run --offline --frozen asset select concrete_block_01 $candidate --reason "Сохранены проём, петли и наклон боковых граней"
```

### Фотореалистичный материал

**4. Настройте поверхность в [манифесте блока](assets/concrete_block_01/manifest.json).** Для первого прохода оставьте штатные значения. Hunyuan даёт исходную форму. Blender по её обмерам строит детальную модель HIGH и игровую LOW с UV, а Cycles переносит на LOW нормали и затенение углублений (AO). Скрипты берут `BaseColor.png` и `Roughness.png` из `materials/rough_concrete/maps/`, добавляют мелкий рельеф, износ и декали.

| Параметр внутри `surface` | Как получить нужный вид |
|---|---|
| `material` и `tile_size_m` | Для [Rough Concrete](materials/rough_concrete/source.json) оставьте `"rough_concrete"` и `1.23`. Карты цвета и шероховатости покрывают участок 1,23 × 1,23 м. Вдоль блока получится около 1,46 повтора |
| `detail.relief` | Если при боковом свете поры выглядят слишком глубокими, уменьшите `1` до `0.7`. При `0` останутся нормали, запечённые с HIGH |
| `detail.weathering` и `detail.seed` | Снизьте `0.9` до `0.45` для более сухого и чистого блока. Меняйте `detail.seed` для другого рисунка зерна при той же форме |
| `metallic` | Оставьте `"mask"`. Блеск голой стали появится на протёртых участках петель. Бетон, краска и ржавчина остаются диэлектриками |
| `detail.decals` | Для выцветшей надписи найдите `stencil` на стороне `+y` и уменьшите `opacity` с `0.89` до `0.6`. Положение и размер задаются в сантиметрах. Декали запекаются вместе с материалом |

**5. Запеките карты и проверьте рельеф.** Команда завершит подготовку геометрии, запекание и экспорт. Для сравнения поменяйте один из параметров выше и повторите сборку.

```powershell
uv run --offline --frozen asset build concrete_block_01 --until export --resume
```

В `assets/concrete_block_01/export/` появятся `SM_ConcreteBlock_01.fbx` с выпуклой коллизией UCX и три текстуры 2048 × 2048.

| Текстура | Что попадёт в материал UE5 | Настройки UE |
|---|---|---|
| `T_ConcreteBlock_01_BC.png` | Base Color со следами износа и краской | Default, sRGB вкл. |
| `T_ConcreteBlock_01_N.png` | Normal в формате DirectX, сколы и поры | Normalmap, sRGB выкл., Flip Green Channel выкл. |
| `T_ConcreteBlock_01_ORM.png` | R → Ambient Occlusion, G → Roughness, B → Metallic | Masks, sRGB выкл. |

Проверьте блок до запуска редактора. Скрипт [просмотра](blender/preview.py) рассчитан на `ConcreteBlock_01` и обновляет кадры в `assets/concrete_block_01/previews/`.

```powershell
$Blender = uv run --offline --frozen python -c "from pipeline.contract import settings; print(settings()['blender'])"
& $Blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python blender/preview.py -- --out assets/concrete_block_01
```

Откройте `three_quarter.png` для оценки масштаба фактуры. Сравните `grazing.png` и `grazing_reverse.png`. При смене стороны света блик должен переходить на другой край скола. Если вмятины выглядят выпуклыми, проверьте зелёный канал Normal. При упаковке он уже инвертирован один раз.

### Экспорт в Unreal Engine 5

**6. Импортируйте и проверьте ассет.** Сохраните работу и закройте проверочный проект UE. При первом запуске `build` импортирует FBX и карты, создаёт и назначает материал, снимает кадры. Команда `validate` проверяет сохранённые пакеты в новом процессе UE.

```powershell
uv run --offline --frozen asset build concrete_block_01 --all --resume
uv run --offline --frozen asset validate concrete_block_01
```

1. Откройте [AssetValidation](validation/AssetValidation.uproject) и карту `/Game/Maps/L_AssetValidation`. В `/Game/Environment/Props/ConcreteBlock_01` должны быть `SM_ConcreteBlock_01`, `MI_ConcreteBlock_01` и три текстуры.
2. Проверьте размер 180 × 45 × 65 см с допуском 1% по каждой оси, масштаб актора 1 и опорную точку по центру основания. В редакторе меша включите **Simple Collision**. Сравните с `previews/ue_collision.png`. Возьмите ID запуска из строки `Log` команды `validate` и проверьте `"ok": true` в `assets/concrete_block_01/reports/p1/<run>/ue_verify.json`.
3. Посмотрите `previews/ue_close.png` и `previews/ue_eye.png`. На сухом бетоне ожидается широкий тусклый блик, на оголённой стали — узкий. Сохраните крупный план, смените `surface.roughness_multiplier` с `1` на `0.8` и повторите шаг 6. Обновятся экземпляр материала и кадры UE. Меш и все файлы в `export/` останутся прежними.
4. Для переноса в игру выделите `SM_ConcreteBlock_01` в Content Browser и выберите **Asset Actions → Migrate**. Включите в перенос экземпляр материала, мастер и три текстуры. Укажите папку `Content` целевого проекта. Проверьте коллизию игровым персонажем.

## Вариативные материалы и декали при генерации

Копии одного предмета используют общий меш и один экземпляр материала. [Рецепт](docs/VARIANTS.md) управляет четырьмя дополнительными слоями с масками и тремя слотами декалей. Всего можно задать до 16 рисунков. Для просмотра вариантов создаётся отдельный проект. У основного предмета сохраняются штатный FBX и три запечённые карты.

**Проверка в новом клоне.** После установки зависимостей проверьте пять [штатных рецептов](materials/recipes/) без Blender, UE и весов моделей. Ожидаемый результат — `OK recipes`. Команда проверяет JSON и указанные PNG. Для оценки расположения рисунков потребуется меш.

```powershell
uv run --offline --frozen asset variants --library --check
```

**Первая серия.** Завершите [импорт блока](#экспорт-в-unreal-engine-5), сохраните и закройте AssetValidation. Команда сначала соберёт и импортирует обычный контейнер, затем создаст отдельный уровень с тремя копиями.

```powershell
uv run --offline --frozen asset build metal_container_01 --all --resume --variants
```

**Правка одного предмета.** Если файла `assets/metal_container_01/variation.json` ещё нет, скопируйте туда [container.json](materials/recipes/container.json). У слота `notice` задайте `probability` равной `0`, чтобы убрать объявление, или `1`, чтобы оно было на каждой копии. Для сравнения сохраните seed и имена слотов. После импорта достаточно повторно запустить рецепт.

```powershell
uv run --offline --frozen asset variants metal_container_01 --count 3 --seed 42891
```

В `assets/metal_container_01/reports/p1/<run>/review.html` сравните износ, дополнительные слои и декали. Используйте ID **последнего** запуска. Для осмотра уровня `/Game/BAF_P4/L_Variants` откройте `runtime/p1/metal_container_01/sandbox/<run>/validation/AssetValidation.uproject`. Расстановку вариантов в своей игре настраивайте отдельно.

| Задача | Команда после `uv run --offline --frozen` | Что подготовить |
|---|---|---|
| Получить карты и план размещения без UE | `asset build metal_container_01 --until export --resume --variants` | Для первого экспорта нужен Blender. При готовом экспорте используйте `asset variants metal_container_01 --until export` |
| Сравнить [варианты MI и сменные декали P3](docs/P3.md) с двух высот | `asset variations` | Импортируйте пятёрку и выполните `asset scene` |
| Измерить стоимость [процедурного износа P4](docs/P4.md) на 50 контейнерах и 12 остальных предметах | `asset weathering --library` | Нужна та же общая сцена. Параметры ржавчины `base`, `sigma`, `min` и `max` находятся в [weathering.json](materials/weathering.json) |
| Сравнить рецепты пяти предметов | `asset variants --library` | Нужны актуальные импорты пятёрки. Общая сцена необязательна |

Откройте просмотрщик [P3](docs/P3.html) или [P4](docs/P4.html) локально и добавьте к адресу в браузере `#<run>` с ID соответствующего запуска. Кадры хранятся на рабочей станции. Замеры GPU в P4 относятся только к сценарию износа.

## Входы остальных предметов

### Из описания в 3D на примере покрышки

Профили `tire_01`, `trash_bag_01` и `old_sofa_01` поддерживают SDXL. Если уже есть RGBA PNG 1024 × 1024, положите его в `assets/tire_01/references/`, укажите в `source.file` относительный путь `references/имя.png` и перейдите к пункту 3 с установленным [Hunyuan](#подготовка-основного-блока). Для первого импорта в UE сначала [соберите основной блок](#быстрый-старт). До FBX покрышку можно собрать отдельно.

**1. Сгенерируйте референс.** В [манифесте покрышки](assets/tire_01/manifest.json) откройте `source.sdxl`. В `prompt` описана целая шина без диска в три четверти на белом фоне. В `negative` перечислены нежелательные детали. Меняйте `source.sdxl.seed` для другого кадра, `shape.seed` — для другой формы по тому же кадру.

В чистом клоне после [настройки инструментов](#первый-запуск-на-новой-машине) проверьте [условия использования весов](docs/KNOWLEDGE.md#происхождение-ресурсов) и загрузите обе модели. Если Hunyuan уже установлен, для загрузки SDXL (6,94 ГБ) достаточно `uv run --frozen python -m pipeline.resources --sdxl`.

```powershell
uv run --frozen python -m pipeline.resources --with-hunyuan --sdxl
uv run --offline --frozen asset reference tire_01
```

**2. Подготовьте маску.** Откройте PNG из `assets/tire_01/references/`. Проверьте просвет и края протектора. `source.outline` и `source.hole` размечены под исходный кадр. Для другого кадра поправьте контур и вырез либо уберите оба поля для выделения тёмной резины по порогу. При заданном `outline` порог игнорируется. Если ранее уже выбрали PNG, задайте новое имя в `source.file` перед `--use`.

```powershell
$png = Read-Host "Имя выбранного файла SDXL с расширением .png"
uv run --offline --frozen asset reference tire_01 --use $png --threshold 215
```

**3. Постройте форму.** Убедитесь, что центр шины в подготовленном PNG прозрачный. Создайте GLB и осмотрите его [как в шаге 3](#первый-выбор-формы), заменив в пути `concrete_block_01` на `tire_01`.

```powershell
uv run --offline --frozen asset build tire_01 --until mesh
```

**4. Выберите форму и настройте резину.** Оставьте `surface.metallic = 0`. За грязь в канавках протектора отвечает `surface.detail.weathering`, за пыль сверху — `surface.wear.dust`, за маркировку боковин — `surface.detail.decals`.

```powershell
$tire = Read-Host "Имя проверенного файла покрышки с расширением .glb"
uv run --offline --frozen asset select tire_01 $tire --reason "Сохранены отверстие и форма боковин"
```

Для FBX и карт без UE выполните `uv run --offline --frozen asset build tire_01 --until export --resume`. Для переноса в уже настроенный AssetValidation выполните полную сборку и проверку.

```powershell
uv run --offline --frozen asset build tire_01 --all --resume
uv run --offline --frozen asset validate tire_01
```

### Поиск Megascans по названию

В версии 0.3.0 есть снимок 23 207 публичных карточек Quixel, включая 9 412 мешей. При первом обращении он распаковывается в локальную базу SQLite без сети. После установки, при запуске приложения и при двойном щелчке по `asset.exe` программа сверяет число записей по типам и ищет новые публикации. Полный обход нужен при переименованиях и заменах с тем же общим числом записей. Для отключения автозапуска используйте `setup_workspace.py --no-index` или переменную `ASSETFACTORY_NO_INDEX=1`.

```powershell
uv run --offline --frozen asset fab index --status
uv run --offline --frozen asset fab find "rubble" --type mesh --format fbx
uv run --offline --frozen asset fab find "rust leak" --type decal
uv run --offline --frozen asset fab find "damaged concrete" --type material --format texture-set
```

Искать по уже полученным названиям можно без интернета. Если совпадений мало, добавьте `--fetch` для одного запроса к Fab. Агент выбирает UID, проверяет `asset fab info UID`, выполняет `asset fab preview UID` и осматривает один PNG. Изображений в индексе нет. [Управление и пример](docs/FAB.md#локальный-индекс-megascans)

### Многослойный бетон из Fab

Для [варианта блока Fab](assets/concrete_block_fab/manifest.json) восстановите выбранную форму и три комплекта Quixel по [инструкции](docs/FAB.md#повторить-сборку). В `surface.fab_layers` на основу Concrete Damaged накладываются трещины Mossy Cracked Concrete и мох Moss Patch у основания. Маска трещин использует Displacement, край мха — Opacity.

```powershell
uv run --offline --frozen asset build concrete_block_fab --all --resume
uv run --offline --frozen asset validate concrete_block_fab
```

В `assets/concrete_block_fab/textures/baked/FabWeights.png` красный показывает основу, зелёный — трещины, синий — мох. Сравните с картой `/Game/Maps/L_AssetValidation_ConcreteBlock_Fab`. В UE по-прежнему уходят три карты. [Поиск и загрузка Fab](docs/FAB.md) · [Пример внешнего FBX](docs/FAB.md#проверить-fbx)

## Библиотека

| Манифест | Как строится форма | Декали |
|---|---|---|
| [concrete_block_01](assets/concrete_block_01/manifest.json) | Фотография → Hunyuan → профиль блока, HIGH и LOW | Полосы и трафареты с двух сторон |
| [trash_bag_01](assets/trash_bag_01/manifest.json) | SDXL → Hunyuan → радиусы сечений и складки | Смятая лента |
| [tire_01](assets/tire_01/manifest.json) | SDXL → Hunyuan → просвет, боковины и протектор | Маркировка и мел |
| [old_sofa_01](assets/old_sofa_01/manifest.json) | SDXL → Hunyuan → обмер высот, мягкие секции и кант | Заплата и след чашки |
| [metal_container_01](assets/metal_container_01/manifest.json) | Процедурный корпус в Blender, без генерации изображения и GLB | Обрывки бумаги, номер и полоса |

Для новой категории предметов нужны свой профиль Blender, UV, коллизия и проверки. Вариант `concrete_block_fab` использует профиль блока и отдельный уровень. В общую сцену входят пять предметов из таблицы.

В Git входят сценарии, графы, манифесты, сведения об источниках и шаблон проекта проверки. Веса, фотографии, сканы, архивы Fab, готовые GLB, уровни, рендеры и журналы хранятся локально. При передаче готового ассета соблюдайте [условия источников](docs/KNOWLEDGE.md#происхождение-ресурсов) и [порядок передачи](docs/HANDOFF.md). Отдельная открытая лицензия на код пока не указана.

[Блок P0](docs/P0.md) · [Восстановление P1](docs/P1.md) · [Общая сцена P2](docs/P2.md) · [Изменения](CHANGELOG.md)

## Готовая копия

Понадобятся локальная конфигурация и подготовленные входы. Перед обновлением пакетов сохраните свою работу и закройте проверочный проект UE. Выполняйте команды по очереди, каждую после успеха предыдущей.

```powershell
uv run --offline --frozen asset batch --all --resume
uv run --offline --frozen asset scene
uv run --offline --frozen python -m pytest -q tests/p2_scenarios.py
```

1. `batch` собирает [пять штатных предметов](pipeline/batch.py) в порядке из таблицы. Журнал находится в `runtime/batches/<run>.json`.
2. `scene` требует пять актуальных импортов. Она проверяет пакеты, при необходимости пересоздаёт карту и материал пола, затем запускает UE и снимает кадр.
3. [Тесты готовых файлов](tests/p2_scenarios.py) проверяют 15 PNG, маски, хеши пакетов, отчёты импорта и состав сцены. Тесты кода запускаются отдельно через `uv run --offline --frozen python -m pytest -q`.

Откройте `/Game/Maps/L_AssetShowcase` или кадр `assets/concrete_block_01/previews/ue_group.png`. Страницы [материалов](docs/MATERIALS.html) и [Fab](docs/FAB.html) открывайте из каталога `docs` в браузере после сборки. Для сравнения с прежними версиями нужны архивные кадры.

### Один предмет

Для повторной [сборки и проверки блока](#экспорт-в-unreal-engine-5) используйте шаг 6. Для другого предмета замените `concrete_block_01` на его ID. После изменения материалов обновите общий кадр командой `uv run --offline --frozen asset scene`, когда все пять предметов готовы.

| Аргументы после `uv run --offline --frozen asset` | Результат |
|---|---|
| `doctor concrete_block_01` | Диагностика входов, оборудования, весов и инструментов в `assets/concrete_block_01/reports/doctor.json`. Для входа по картинке может запустить ComfyUI. |
| `build concrete_block_01 --until mesh` | После выбора GLB проверяет RAW, HIGH, LOW и UV. Профили P2 на этой границе уже имеют FBX, LOW и поля поверхности. |
| `build concrete_block_01 --until export` | FBX и три PNG без запуска UE. Чтобы применить изменения, затем выполнить полную сборку с `--all`. |
| `batch tire_01 old_sofa_01 --until export` | До экспорта только для перечисленных ID. |
| `build concrete_block_01 --all` | Проверяет хеши, пересчитывает нужные стадии, при изменениях выполняет импорт, проверку и съёмку. |
| `build concrete_block_01 --all --resume` | Дополнительно восстанавливает прерванную запись и проверяет пригодность черновых файлов. |
| `validate concrete_block_01` | При устаревших входах или выходах сообщает ошибку. Для актуального результата выполняет проверку в новом процессе UE. |

`surface.roughness_multiplier` доступен всем пяти предметам. Для проверки значения 0,8 в отдельной копии штатного блока с множителем 1 используйте `uv run --offline --frozen python -m tests.p1_scenarios multiplier`. Четыре профиля P2 также поддерживают `surface.tint` и `surface.wetness` в MI. Запеканием управляет `surface.detail`, у профилей P2 есть также `surface.wear`. [Справочник параметров](docs/MATERIALS.md) объясняет, когда меняются карты.

## Добавить второй блок

1. Скопируйте [манифест блока](assets/concrete_block_01/manifest.json) в `assets/concrete_block_02/manifest.json`. Задайте `id = concrete_block_02`, `stem = ConcreteBlock_02`, `ue.destination = /Game/Environment/Props/ConcreteBlock_02`. Оставьте общий мастер, размеры 180 × 45 × 65 см и коллизию `convex` или `box`.
2. Подготовьте свой `references/isolated.png` в RGBA 1024 × 1024, укажите источник и права. Используйте тот же тип ограждения с петлями и нижним вырезом.
3. Для другого скана положите `BaseColor.png` и `Roughness.png` в `materials/<имя>/maps/`. Запишите источник в `source.json`, в манифесте укажите `surface.material` и физический размер `surface.tile_size_m`. Измените надписи в `surface.detail.decals` или задайте `[]` для отключения декалей.
4. Повторите шаги 3–6 с новым ID. Скрипт `blender/preview.py` рассчитан на первый блок, для второго смотрите кадры UE и карту `/Game/Maps/L_AssetValidation_ConcreteBlock_02`. Чтобы включить шестой предмет в общий кадр, потребуется изменить состав библиотеки, раскладку и проверки сцены.

## Журнал и восстановление

Для `build` и `validate` найдите по строке `Log` журнал `assets/<id>/reports/p1/<run>.json`. Для `variants` ищите журнал у первого указанного ID. Для `scene`, `weathering`, `variations` и `benchmark` он находится у блока. Состояние, черновики и резервные копии хранятся в `runtime/p1/<id>/`. Если входы или манифест отклонены до начала задания, сначала проверьте сообщение CLI.

После устранения сбоя повторите нужную сборку с `--resume`. При конфликте сверяйте точный путь и копию в `backups/<run>/`. Не заменяйте пакет, пока не выясните происхождение правок. [Восстановление и диагностика](docs/KNOWLEDGE.md) объясняют разницу между готовым результатом, черновиком и журналом прерванной записи.

Для замены подтверждённой формы добавьте к `asset select` флаг `--replace`. Прежняя запись сохранится в `generated/history/`. При потере ответа ComfyUI проверьте очередь и историю по ID задания из `generated/*.json`. До уточнения статуса повторная отправка блокируется.

Флаг `--offline` относится к зависимостям uv. Загрузчики данных и онлайн-поиск Fab обращаются к сети. Поиск по локальному индексу работает офлайн. Для передачи закреплённого GLB сохраните окончания строк LF у графов.

## Калибровка и тестовый блок без весов

Для проверки Blender без нейросетей и UE соберите процедурный контейнер. Ожидаемый результат — FBX и три PNG в `assets/metal_container_01/export/`.

```powershell
uv run --offline --frozen asset build metal_container_01 --until export --resume
```

<details>
<summary>Проверка масштаба, тестового блока и Nanite</summary>

Для рабочей библиотеки используйте `asset build`. Ниже приведены отдельные сценарии P0 для проверки установки. Калибровка экспортирует метровый куб и асимметричный меш с UCX. Тестовая модель создаётся процедурно. Для неё требуется локальный скан бетона. Результаты находятся в `runtime/calibration/`, `runtime/test_block/` и `/Game/AssetFactoryTests/`. Импорт в новый каталог выполнять один раз. Для повторной проверки сохранённых пакетов использовать `--verify`.

```powershell
uv run --offline --frozen python -m pipeline.editor blender calibrate
uv run --offline --frozen python -m pipeline.editor unreal calibrate
uv run --offline --frozen python -m pipeline.editor blender test --size 512 --samples 4
uv run --offline --frozen python -m pipeline.finish runtime/draft_512
uv run --offline --frozen python -m pipeline.editor blender test
uv run --offline --frozen python -m pipeline.finish runtime/test_block
uv run --offline --frozen python -m pipeline.editor unreal test
uv run --offline --frozen python -m pipeline.editor unreal test --verify
```

Для рендера тестового блока в команде [просмотра](#фотореалистичный-материал) замените путь после `--out` на `runtime/test_block`.

Для отдельного сравнения LOW и плотного блока с Nanite выполните `uv run --offline --frozen asset benchmark`. Нужны проверенный HIGH, импортированный блок и поддержка DX12/SM6. Копия проекта UE создаётся в `runtime/p1/concrete_block_01/sandbox/<run>/validation/`. Кадры и `metrics.json` находятся в `assets/concrete_block_01/reports/p1/<run>/`. [Отчёт P2](docs/P2.md) поясняет ограничения замеров.

</details>
