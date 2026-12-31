# Установка AssetFactory на Windows

[Начало](../README.ru.md) · [Что передать коллеге](HANDOFF.md) · [Все команды](CLI.md) · [Проверки агента](AGENTS.md)

AssetFactory запускается из распакованной сборки или из клона Git. Консольная команда `asset` читает соседние папки `assets`, `materials`, `workflows`, `blender`, `unreal` и `validation`. Сохраняйте структуру папок. Команды ниже предназначены для PowerShell. Если какой-либо шаг завершился с ошибкой, сначала разберите её вывод.

## Переносная сборка Windows x64

1. На странице [GitHub Releases](https://github.com/mote4ka/UE5-AssetFactory/releases/latest) скачайте `AssetFactory-<версия>-windows-x64.zip` и соответствующий файл `.sha256`. В разделе **Source code** лежат исходники без готового `asset.exe`.
2. Сравните результат `Get-FileHash .\AssetFactory-0.3.0-windows-x64.zip -Algorithm SHA256` с первой строкой файла `.sha256`. Подставьте имя скачанного ZIP. При несовпадении повторите загрузку. Архив и исполняемый файл AssetFactory выпускаются без подписи издателя.
3. Распакуйте всю папку `AssetFactory`, например в `D:\Tools`. Держите `asset.exe`, каталог `python` и остальные папки вместе. Запускайте программу от обычного пользователя в каталоге, где он может создавать файлы.
4. Для графического интерфейса откройте [AssetFactory.exe](DESKTOP.md). Нужен WebView2 Runtime. В разделе «Пути к программам» можно открыть настройки проекта.
5. Двойной щелчок по `asset.exe` проверяет пять штатных рецептов. То же из PowerShell можно выполнить командой `.\asset.exe variants --library --check`. После `OK recipes` настройте пути в `config.local.toml` по [примеру](../config.example.toml). Существующие настройки сохраняются.

Начиная с 0.3.0 [индекс Megascans](FAB.md#локальный-индекс-megascans) входит в ZIP. Запуск приложения или `asset.exe` без аргументов сверяет количество названий Quixel в фоне. Для отключения перед запуском задайте `$env:ASSETFACTORY_NO_INDEX = "1"`. Для проверки рецептов без сети используйте `.\asset.exe variants --library --check`.

Для пробного экспорта укажите путь к Blender и выполните из папки с `asset.exe` следующие команды.

```powershell
.\asset.exe build metal_container_01 --until export --resume --variants
Get-ChildItem assets/metal_container_01/export
```

В `export` появятся FBX и три PNG. Дополнительные карты и план размещения лежат в каталоге последнего запуска `variants`. Для этого примера достаточно Blender. Генеративные модели и Unreal Engine устанавливайте по мере необходимости.

| Команда из инструкции к исходникам | Эквивалент в распакованной сборке |
|---|---|
| `uv run --offline --frozen asset doctor concrete_block_01` | `.\asset.exe doctor concrete_block_01` |
| `uv run --frozen python -m pipeline.resources --with-hunyuan` | `.\python\python.exe -m pipeline.resources --with-hunyuan` |
| `uv run --frozen python -m pipeline.reference` | `.\python\python.exe -m pipeline.reference` |
| `uv run --offline --frozen asset build concrete_block_01 --all --resume` | `.\asset.exe build concrete_block_01 --all --resume` |

В релизе используются CPython 3.13 x64, NumPy и Pillow. Версии и контрольные суммы установочных файлов указаны в `BUILD.txt`. Для проверки рецептов не нужны Git, uv или системный Python. Инструкции ниже по клонированию и `setup_workspace.py` относятся к разработке из исходников.

Для обновления распакуйте релиз отдельно. Перенесите пути инструментов и [утверждённые входы](HANDOFF.md) и соберите результат в новой папке. Оставьте прежнюю копию до проверки результата. Готовые пакеты редактора связаны с локальным состоянием сборки.

### Как собрать ZIP из исходников

На Windows x64 с Git, Python 3.11–3.13 и MinGW-w64 GCC для `x86_64-w64-mingw32` для архива CLI выполните `python windows/build.py` из корня репозитория. Для полной версии с интерфейсом сначала [соберите приложение](DESKTOP.md#из-исходников) и используйте `python windows/build.py --desktop`. [Скрипт](../windows/build.py) берёт файлы из последнего коммита, сверяет SHA-256 встраиваемого Python и двух пакетов из `uv.lock`, компилирует [загрузчик](../windows/launcher.c) и проверяет запуск из заново распакованного архива. Для первого запуска требуется доступ к python.org и files.pythonhosted.org. Загрузки кешируются в `runtime/windows-downloads/`. Результат — ZIP и его SHA-256 в `dist/`.

## Выберите первый результат

| Хочу получить | Что установить или подготовить |
|---|---|
| Справка CLI, тесты, поиск Fab | Git, uv, Python 3.11 и зависимости из `uv.lock`. Для сети Fab нужны доступ к интернету и условия конкретной карточки |
| Проверка пяти рецептов | После установки зависимостей достаточно `asset variants --library --check`. Веса, редакторы и загружаемые PNG для штатных рецептов не нужны |
| Первый FBX с тремя картами 2K | То же и Blender. Начните с процедурного контейнера |
| Посмотреть скачанный FBX в Blender | То же и файл из `asset fab download` или `import`. Для `fab mesh` нужен Blender |
| Блок с уже выбранным GLB | Blender, два канала бетона, подготовленный PNG, запись выбора и файл меша |
| Новая форма по фотографии | Дополнительно NVIDIA с драйвером, ComfyUI Portable и Hunyuan3D 2.0 |
| Референс по тексту | ComfyUI и SDXL Base 1.0. Для последующей генерации формы отдельно нужен Hunyuan |
| Проверка в редакторе и общая сцена | UE 5.8 с Python и Editor Scripting Utilities. Сначала импортируйте основной блок |
| Варианты предмета в UE | Актуальные импорты блока и выбранного предмета, [рецепт и карты](VARIANTS.md). Для сравнений [P3](P3.md) и [P4](P4.md) в UE требуется общая сцена пятёрки |
| Три слоя Fab | Подготовленный блок, три набора Quixel и отдельный манифест. См. [Fab](FAB.md#повторить-сборку) |

На контрольной станции использовались Windows x64, RTX 3060 12 ГБ, 32 ГБ ОЗУ, Git 2.49, uv 0.12.5, Python 3.11.9, Blender 5.3.1, Unreal Engine 5.8.4 и ComfyUI 0.50.0. Это проверенная конфигурация. Проект Python допускает версии от 3.11 до 3.13 включительно. Для нескольких моделей, черновиков и резервных копий удобно иметь 100–150 ГБ на SSD сверх места под редакторы. Контейнер и тесты требуют значительно меньше.

## 1. Установите Git и uv

Скачайте [Git for Windows](https://git-scm.com/download/win) и [uv](https://docs.astral.sh/uv/getting-started/installation/). Если доступен WinGet, можно поставить оба инструмента через него.

```powershell
winget install --id Git.Git --exact
winget install --id astral-sh.uv --exact
```

Откройте новое окно PowerShell и проверьте версии. Установку Python можно пропустить при наличии Python 3.11 x64.

```powershell
git --version
uv --version
uv python install 3.11
```

Выберите короткий путь без синхронизации с облаком. Для помощника установки потребуется клон Git. Встроенный в GitHub архив исходников не содержит истории Git. В каталоге для проектов выполните команды ниже.

```powershell
git clone --config core.autocrlf=false --config core.excludesFile=git-excludes.txt https://github.com/mote4ka/UE5-AssetFactory.git
Set-Location UE5-AssetFactory
uv run --no-project --python 3.11 setup_workspace.py
uv run --offline --frozen asset --help
uv run --offline --frozen asset variants --library --check
uv run --offline --frozen python -m pytest -q
```

[Помощник установки](../setup_workspace.py) проверяет корень Git и исключения, создаёт `config.local.toml` и `validation/Config/DefaultEngine.ini` из шаблонов и выполняет `uv sync --frozen --python 3.11`. Существующие файлы сохраняются. Окружение `.venv` обслуживает только CLI. Пакеты Pillow, NumPy и pytest включены в синхронизацию. Глобальный pytest устанавливать не требуется.

После синхронизации установщик запускает [индексацию названий Megascans](FAB.md#локальный-индекс-megascans) в фоне. Для установки без обращения к Fab укажите `--no-index`. С флагом установщика `--offline` индексация также пропускается. Продолжить обход можно через `uv run --offline --frozen asset fab index`.

На первом запуске можно сразу передать реальные пути. Следующая строка заменяет вызов помощника выше. Исправьте пути перед запуском. Если конфигурация уже создана, редактируйте её вручную.

```powershell
uv run --no-project --python 3.11 setup_workspace.py --blender "D:/Tools/Blender/blender.exe" --unreal "D:/Epic Games/UE_5.8/Engine/Binaries/Win64/UnrealEditor-Cmd.exe" --portable "D:/AI/ComfyUI_windows_portable"
```

Проверка рецептов в свежем клоне выводит пять имён профилей и `OK recipes`. Значение `0 PNG` означает, что рисунки создаются процедурно. Отдельный пример `container_mortar` читает четыре локальных PNG и в эту проверку не входит. [Подготовка примера с раствором](VARIANTS.md#контейнер-с-засохшим-раствором).

### Защита рабочей копии

Исключения проекта заданы в [git-excludes.txt](../git-excludes.txt). Их подключает локальная настройка Git каждой копии. При клонировании через GitHub Desktop запустите помощник до загрузки ресурсов. Если у клона уже есть свой `core.excludesFile`, помощник сохранит его. При конфликте объедините правила своего файла с правилами проекта. Проверяйте список до добавления файлов в Git.

```powershell
git check-ignore config.local.toml validation/Config/DefaultEngine.ini runtime/fab/sample.zip assets/demo/generated/selected.json
git status --short
```

Первая команда должна показать все четыре пути. Не добавляйте приватные файлы принудительно. При пропуске помощника настройте Git и скопируйте шаблоны один раз.

```powershell
git config --local core.excludesFile git-excludes.txt
if (-not (Test-Path config.local.toml)) { Copy-Item config.example.toml config.local.toml }
if (-not (Test-Path validation/Config/DefaultEngine.ini)) { Copy-Item validation/Config/DefaultEngine.example.ini validation/Config/DefaultEngine.ini }
uv sync --frozen --python 3.11
```

Хеш графа считается по байтам JSON. Автозамена LF на CRLF при извлечении файлов в Windows может сделать прежний выбор GLB недействительным. Проверьте `git ls-files --eol -- workflows`. Для графов ожидается `i/lf w/lf`. При расхождении удобнее создать рядом новый клон с указанным выше `--config core.autocrlf=false` и перенести проверенные входы. Изменение настройки после выдачи файлов само по себе их не преобразует. Сохраните локальные изменения и не редактируйте хеши вручную.

## 2. Настройте Blender и соберите первый предмет

1. Установите [Blender](https://www.blender.org/download/) для Windows x64 с Cycles и импортом FBX/glTF. Можно распаковать официальную portable-версию.
2. Откройте `config.local.toml` и замените `blender` на путь к `blender.exe`. В TOML для Windows удобны прямые слеши или одинарные кавычки. Относительные пути считаются от корня репозитория. Сверьте остальные поля с [шаблоном](../config.example.toml).
3. Из корня запустите дважды один и тот же экспорт.

```powershell
uv run --offline --frozen asset build metal_container_01 --until export --resume
uv run --offline --frozen asset build metal_container_01 --until export --resume
Get-ChildItem assets/metal_container_01/export
```

Должны появиться `SM_MetalContainer_01.fbx` и `T_MetalContainer_01_BC.png`, `_N.png`, `_ORM.png`. При следующем запуске без правок ожидается `0 changed files`. Эта проверка доступна до установки UE и генеративных моделей. Если она падает, проверьте `assets/metal_container_01/reports/p1`, путь к Blender и его версию. Внешний Python не должен импортировать `bpy`.

### Проверка вариантов без UE

После успешного экспорта контейнера выполните из корня проекта следующую команду.

```powershell
uv run --offline --frozen asset variants metal_container_01 --until export --count 3 --seed 42891
```

В конце вывода найдите `OK <run>`. В `assets/metal_container_01/reports/p1/<run>/` проверьте `inputs.json` и девять текстур `T_MetalContainer_01_*.png`. Здесь хранится план размещения трёх копий. Для первой сборки с нуля можно объединить экспорт и подготовку вариантов через `asset build metal_container_01 --until export --resume --variants`.

## 3. Настройте Unreal Editor

1. Установите [Epic Games Launcher и UE](https://www.unrealengine.com/download). В разделе Unreal Engine → Library выберите ветку 5.8 и редактор для Windows. После установки один раз запустите редактор, дождитесь установки компонентов и компиляции шейдеров.
2. Задайте в `unreal` путь к `Engine/Binaries/Win64/UnrealEditor-Cmd.exe`. Оставьте `project = "validation/AssetValidation.uproject"`. В [проекте](../validation/AssetValidation.uproject) включены Python Editor Script Plugin и Editor Scripting Utilities. В редакторе это можно проверить через Edit → Plugins. Python там встроенный.
3. Открытие пустого уровня Entry до импорта ожидаемо. Перед автоматизацией сохраните изменения и закройте только проверочный проект. Код работает с выделенным проектом и временными копиями. Задавать путь к рабочей игре в `project` нельзя.
4. После подготовки входов соберите `concrete_block_01 --all` по [инструкции выбора формы](../README.ru.md#первый-выбор-формы). Текстуры блока нужны при создании общего материала профилей P2. Выполните `asset validate` с ID предмета. В редакторе откройте нужную карту в Content Browser.

### Просмотр вариантов в UE

После импорта блока выберите один из двух путей.

- Для первой сборки контейнера выполните `uv run --offline --frozen asset build metal_container_01 --all --resume --variants`.
- Для уже импортированного контейнера выполните `uv run --offline --frozen asset variants metal_container_01 --count 3 --seed 42891`.

Откройте `assets/metal_container_01/reports/p1/<run>/review.html` в браузере. Для проверки всех копий используйте карту `/Game/BAF_P4/L_Variants` в отдельном проекте из [отчёта](VARIANTS.md#выходы-и-повторная-проверка). При `--until export` на диске появляются только план и карты текстур. HTML с кадрами появится при запуске с редактором.

Для сравнения Nanite необходимы DX12 и SM6. Для фоновых захватов кадров нужен работающий графический драйвер. Если движок не установлен, завершайте сборку на `--until export` и указывайте статус проверки UE отдельно.

## 4. Подготовьте данные по выбранному маршруту

Сначала восстановите карты бетона Poly Haven. Загрузчик сверяет SHA-256 с метаданными.

```powershell
uv run --frozen python -m pipeline.resources
```

**Если есть утверждённые PNG и GLB**, перенесите их вместе с выбором по [инструкции](HANDOFF.md#передача-выбранной-формы). Проверьте соответствие графа и входов. Пропустите `pipeline.reference` и генерацию новой формы. Для повторной обработки утверждённого GLB веса не требуются.

**Если начинаете с фотографии**, выполните следующую команду. Она заново записывает `isolated.png` и маску, поэтому сохраните ручные правки заранее.

```powershell
uv run --frozen python -m pipeline.reference
```

Сценарий скачивает фотографию Wikimedia Commons и создаёт `mask.png`, `isolated.png`, `check_black.png` и `check_white.png` по [контуру](../assets/concrete_block_01/reference.json). [Авторы и лицензии](KNOWLEDGE.md#происхождение-ресурсов) описаны отдельно.

### Локальная генерация

1. Проверьте `nvidia-smi`. Для RTX 3060 используйте подходящий [драйвер NVIDIA](https://www.nvidia.com/Download/index.aspx). На 12 ГБ VRAM запускайте по одному заданию, batch 1. Закройте лишние модели после сохранения работы.
2. Установите [7-Zip](https://www.7-zip.org/). Распакуйте `ComfyUI_windows_portable_nvidia.7z` из [официального релиза](https://github.com/Comfy-Org/ComfyUI/releases) для NVIDIA x64. Если уже есть рабочая установка, проверьте её структуру. Задайте в `portable` каталог, где вместе лежат `run_nvidia_gpu.bat`, `python_embeded/python.exe` и `ComfyUI/main.py`. Пакет содержит свои Python и PyTorch. Отдельная установка CUDA Toolkit для штатной сборки Portable не нужна.
3. Оставьте `comfy_url = "http://127.0.0.1:8188"` либо укажите другой порт на этом же IP. Клиент проверяет `/system_stats` и `/object_info`. При отсутствии сервера он запускает Portable с отключёнными custom/API nodes. Если вы заранее запустили `run_nvidia_gpu.bat`, сервер должен относиться к тому же каталогу. Результаты читаются из каталога вывода указанной установки. Журнал автоматического запуска — `runtime/comfy.log`.
4. Сначала проверьте применимость [условий моделей](KNOWLEDGE.md#происхождение-ресурсов). У Hunyuan есть территориальные ограничения. При допустимом использовании загрузите только нужные модели. Команда `--with-hunyuan` также восстанавливает сканы Poly Haven. `--sdxl` отдельно скачивает только SDXL.

```powershell
uv run --frozen python -m pipeline.resources --with-hunyuan
uv run --frozen python -m pipeline.resources --sdxl
uv run --offline --frozen python -m pipeline.comfy
uv run --offline --frozen asset doctor concrete_block_01
```

| Назначение | Файл в `ComfyUI/models/checkpoints/` | Размер и привязки |
|---|---|---|
| Один вид → GLB | `hunyuan3d-dit-v2_fp16.safetensors` | 4,93 ГБ · [Hunyuan](../workflows/hy3d_20.inputs.json) |
| Текст → PNG | `sd_xl_base_1.0.safetensors` | 6,94 ГБ · [SDXL](../workflows/sdxl.inputs.json) |

`doctor` выдаёт отдельные результаты в `assets/<id>/reports/doctor.json`. Отсутствие хотя бы одного компонента даёт ненулевой код. До первого выбора GLB ожидается `selection FAIL`. Для процедурного контейнера диагностика тоже проверяет GPU и UE, хотя экспорт возможен отдельно. Продолжайте по [инструкции основного блока](../README.ru.md#первый-выбор-формы) и [инструкции SDXL](../README.ru.md#входы-остальных-предметов).

## 5. Повторный запуск и обновления

После обновления исходников синхронизируйте зависимости через `uv sync --frozen --python 3.11`. При готовом кеше добавьте `--offline`. Повторный запуск помощника без доступа к индексам пакетов выглядит так.

```powershell
uv run --offline --no-project --python 3.11 setup_workspace.py --offline
uv run --offline --frozen python -m pytest -q
```

`uv --offline` управляет установкой зависимостей uv. Загрузчики данных, поиск Fab и вход в аккаунт сами используют сеть. С готовыми файлами обычная сборка работает локально. Для смены версии Blender, UE или Portable зафиксируйте прежние версии, сравните скрипты, графы и входы, затем проверьте один предмет перед пакетным запуском.
