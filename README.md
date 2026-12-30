# AssetFactory для Unreal Engine 5

AssetFactory собирает статические предметы для UE5 на Windows. Можно начать с фотографии, сгенерировать референс локально или построить процедурный контейнер. На выходе — FBX с простой коллизией, три карты PBR, экземпляр материала, проверочный уровень UE и отчёт. Для сравнения материалов есть отдельный блок с тремя сканами Fab.

[Установка](docs/INSTALL.md) · [Справочник команд](docs/CLI.md) · [Памятка художнику](docs/HANDOFF.md) · [Изменения](CHANGELOG.md) · [Агенты](AGENTS.md)

## Первый запуск на новой машине

Установите [Git для Windows](https://git-scm.com/download/win) и [uv](https://docs.astral.sh/uv/getting-started/installation/). Откройте PowerShell в каталоге для проектов. Если репозиторий уже клонирован через GitHub Desktop, откройте его корень и начните с `setup_workspace.py`.

```powershell
git clone --config core.autocrlf=false --config core.excludesFile=git-excludes.txt https://github.com/mote4ka/UE5-AssetFactory.git
Set-Location UE5-AssetFactory
uv run --no-project --python 3.11 setup_workspace.py
uv run --offline --frozen python -m pytest -q
uv run --offline --frozen asset --help
```

[Помощник](setup_workspace.py) подключает правила исключений Git, создаёт недостающие локальные настройки и синхронизирует окружение по `uv.lock`. Перед добавлением своих файлов проверьте `git check-ignore config.local.toml`. Для передачи ранее выбранного GLB сохраните окончания строк LF у графов. [Пошаговая установка](docs/INSTALL.md) объясняет эти настройки и ручной вариант установки.

**Первый экспорт без весов и UE.** Установите Blender и укажите путь к `blender.exe` в `config.local.toml`. Выполните из корня проекта следующую команду.

```powershell
uv run --offline --frozen asset build metal_container_01 --until export --resume
```

Проверьте FBX и три PNG в `assets/metal_container_01/export/`. При неизменных входах повтор должен показать `0 changed files`. Для первого импорта в UE начните с [основного блока](#подготовка-основного-блока). Его текстуры используются при создании общего мастер-материала.

В Git входят сценарии, графы, манифесты, сведения об источниках и шаблон пустого проекта проверки. Фото, готовые GLB, архивы Fab, веса, уровни, рендеры и журналы остаются локальными. Для восстановления готовых входов или подготовки новых прочтите [памятку по передаче](docs/HANDOFF.md). Условия использования сторонних ресурсов собраны в [базе знаний](docs/KNOWLEDGE.md#происхождение-ресурсов). Отдельная открытая лицензия на код пока не указана.

## С чего начать

| Задача | Порядок действий |
|---|---|
| Открыть готовую сцену | В [AssetValidation](validation/AssetValidation.uproject) открыть `/Game/Maps/L_AssetShowcase`. После сборки общий кадр доступен в `assets/concrete_block_01/previews/ue_group.png`. |
| Сравнить один и три скана на блоке | [Кадры UE и меш Concrete Rubble](docs/FAB.html) · [Инструкция](docs/FAB.md#три-скана-на-одном-блоке). Вариант `concrete_block_fab` открывается на карте `/Game/Maps/L_AssetValidation_ConcreteBlock_Fab` отдельно от основной пятёрки. |
| Найти и скачать ассеты Fab или Quixel Megascans | [Поиск, загрузка, импорт карт и вход через браузер](docs/FAB.md). Попробуйте `uv run --offline --frozen asset fab search concrete --quixel --free --format texture-set`. Вход по желанию. |
| Поменять блеск или наклейку | Выбрать [манифест предмета](#библиотека), изменить параметр по [руководству](docs/MATERIALS.md) и [пересобрать предмет](#один-предмет). |
| Собрать и проверить библиотеку | В [готовой копии](#готовая-копия) проверить сборку, обновить сцену, затем запустить тесты готовых файлов. |
| Развернуть чистый клон | Начать с [настройки](#первый-запуск-на-новой-машине). В Git входят код, манифесты, графы и сведения об источниках. Для старых кадров и журналов нужна локальная копия с архивами. |

Страницы [материалов](docs/MATERIALS.html) и [Fab](docs/FAB.html) открывайте в браузере из каталога `docs` локальной копии после сборки. На GitHub отображается исходный HTML. Для просмотра старых серий нужны сохранённые снимки.

Команды выполняются в PowerShell из каталога с `pyproject.toml`. После установки используйте `uv run --offline --frozen` для работы в закреплённом окружении. Для справки выполните `uv run --offline --frozen asset --help`.

## Библиотека

| Манифест | Как строится форма | Декали |
|---|---|---|
| [concrete_block_01](assets/concrete_block_01/manifest.json) | Фотография → Hunyuan → профиль блока, HIGH и LOW | Полосы и трафареты с двух сторон |
| [trash_bag_01](assets/trash_bag_01/manifest.json) | SDXL → Hunyuan → радиусы сечений и складки | Смятая лента |
| [tire_01](assets/tire_01/manifest.json) | SDXL → Hunyuan → просвет, боковины и протектор | Маркировка и мел |
| [old_sofa_01](assets/old_sofa_01/manifest.json) | SDXL → Hunyuan → обмер высот, мягкие секции и кант | Заплата и след чашки |
| [metal_container_01](assets/metal_container_01/manifest.json) | Процедурный корпус в Blender, без генерации изображения и GLB | Обрывки бумаги, номер и полоса |

Отдельный [вариант блока Fab](assets/concrete_block_fab/manifest.json) использует ту же форму и три скана. На общей карте остаются пять предметов. Пример [Concrete Rubble](docs/FAB.md#проверить-fbx) проверяет импорт внешнего FBX в Blender.

[Первый блок P0](docs/P0.md) · [Сценарии восстановления P1](docs/P1.md) · [Исходная сцена P2](docs/P2.md) · [Замеры после доработки материалов](docs/MATERIALS.md)

## Готовая копия

Понадобятся локальная конфигурация и подготовленные входы. Перед обновлением пакетов сохраните свою работу и закройте проверочный проект UE. Выполняйте команды по очереди, каждую после успеха предыдущей.

```powershell
uv run --offline --frozen asset batch --all --resume
uv run --offline --frozen asset scene
uv run --offline --frozen python -m pytest -q tests/p2_scenarios.py
```

1. `batch` без списка использует [пять штатных ID](pipeline/batch.py) в указанном выше порядке. Первый блок даёт текстуры по умолчанию для создания общего мастер-материала профилей P2. Журнал находится в `runtime/batches/<run>.json`. Если сборка завершилась с ошибкой, сначала разберите запись нужного предмета.
2. `scene` требует пять актуальных импортов. Она проверяет пакеты, при необходимости пересоздаёт карту `/Game/Maps/L_AssetShowcase` и материал пола, открывает сцену в отдельном процессе UE и снимает кадр. Команда запускает UE и при неизменных пакетах. Новые каталоги в `assets/` автоматически в сцену не попадают.
3. [Тесты готовых файлов](tests/p2_scenarios.py) читают 15 экспортированных PNG, маски, хеши пакетов, отчёты последнего импорта и состав сцены. Для свежего чтения предмета в редакторе служит `asset validate <id>`. Основные тесты кода запускаются отдельно через `uv run --offline --frozen python -m pytest -q`.

### Один предмет

Для обычной пересборки блока достаточно первой команды. Вторая повторно открывает сохранённый результат в UE. Для обновления общей сцены после изменений выполните `uv run --offline --frozen asset scene`, когда готовы все пять предметов.

```powershell
uv run --offline --frozen asset build concrete_block_01 --all --resume
uv run --offline --frozen asset validate concrete_block_01
```

У блока своя карта `/Game/Maps/L_AssetValidation`. В `/Game/Environment/Props/ConcreteBlock_01` хранятся один Static Mesh, один Material Instance и три текстуры. Внешние FBX и PNG лежат в `assets/concrete_block_01/export/`.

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

## Подготовка основного блока

Сначала [настройте Blender и UE](docs/INSTALL.md#2-настройте-blender-и-соберите-первый-предмет). Затем восстановите карты бетона Poly Haven. Загрузчик сверяет SHA-256 с метаданными.

```powershell
uv run --frozen python -m pipeline.resources
```

**Если есть утверждённые PNG и GLB**, перенесите их вместе с выбором по [инструкции](docs/HANDOFF.md#передача-выбранной-формы). Проверьте соответствие графа и входов. Пропустите `pipeline.reference` и генерацию новой формы. Для повторной обработки утверждённого GLB веса не требуются.

**Если начинаете с фотографии**, выполните следующую команду. Она заново записывает `isolated.png` и маску, поэтому сохраните ручные правки заранее.

```powershell
uv run --frozen python -m pipeline.reference
```

Если нужна новая форма, настройте [Portable и Hunyuan3D 2.0](docs/INSTALL.md#локальная-генерация) с учётом условий весов. Для работы по фотографии достаточно Hunyuan. SDXL нужен только для генерации изображений по тексту.

### Первый выбор формы

Диагностика возвращает ненулевой код при любой неуспешной проверке, включая отсутствие выбранной формы, модели или редактора. Изучите результаты по отдельности. Например, без UE можно собирать до `export`, а утверждённый GLB повторно используется без запуска модели.

```powershell
uv run --offline --frozen asset doctor concrete_block_01
```

Для создания или проверки меша выполните отдельно следующую команду.

```powershell
uv run --offline --frozen asset build concrete_block_01 --until mesh
```

До первого выбора GLB в результате `doctor` ожидайте `selection FAIL`. Сборка по новому фото или seed получает один GLB и останавливается с сообщением `Review GLB` и точным именем. При уже закреплённом подходящем GLB переходите к `build ... --all`. Подставить выведенное имя GLB без пути в `$candidate`. Сценарий Blender создаёт два PNG рядом с моделью. Осмотреть силуэт, дно, заднюю сторону и петли. После осмотра отдельно подтвердить выбор и указать причину.

```powershell
$candidate = 'ИМЯ_ФАЙЛА.glb'
$Blender = uv run --offline --frozen python -c "from pipeline.contract import settings; print(settings()['blender'])"
& $Blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python blender/review_glb.py -- "assets/concrete_block_01/generated/$candidate"
```

После осмотра выполнить следующие команды.

```powershell
uv run --offline --frozen asset select concrete_block_01 $candidate --reason "Сохранены проём, петли и наклон боковых граней"
uv run --offline --frozen asset build concrete_block_01 --all
uv run --offline --frozen asset validate concrete_block_01
```

При осознанной смене варианта добавить к `select` флаг `--replace`. Прежний выбор сохранится в `generated/history/`. При потере ответа ComfyUI сверить локальные очередь и историю по ID задания из `generated/*.json`. До выяснения статуса повторная отправка блокируется.

## Входы остальных предметов

Сначала соберите исходный блок до UE. Для мешка, шины и дивана можно задать свой локальный RGBA PNG 1024 × 1024 через `source.file` и перейти сразу к созданию формы. Команда `reference` работает с настройками `source.sdxl` и кандидатами соответствующего задания. Для генерации из текста изучить [условия SDXL](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/blob/462165984030d82259a11f4367a4eed129e94a7b/LICENSE.md). При допустимом использовании установить веса один раз. Подготовленные входы не требуют повторной загрузки.

```powershell
uv run --frozen python -m pipeline.resources --sdxl
uv run --offline --frozen asset reference trash_bag_01 tire_01 old_sofa_01
```

В каталоге `references/` каждого предмета выбрать PNG, на котором предмет показан целиком. В примере ниже заменить имена на фактические имена без каталогов. В манифестах примеров записаны контуры `source.outline` и вырез `source.hole` для конкретных кадров. При замене кадра изменить контур или убрать эти поля, чтобы использовать порог. Подбор порога рассчитан на тёмный предмет со светлым фоном. При других условиях вручную подготовить маску. Проверить, что отверстие покрышки осталось прозрачным.

```powershell
uv run --offline --frozen asset reference tire_01 --use "ИМЯ_КАНДИДАТА.png" --threshold 215
uv run --offline --frozen asset build tire_01 --until mesh
```

При первом создании GLB сборка останавливается для проверки формы. Осмотреть его через `blender/review_glb.py` по примеру блока. Подтвердить только подходящий результат. Ранее выбранный GLB сохраняется. При смене промпта сначала выполнить `asset reference <id>`, осмотреть кадр, поменять `source.file` на новое имя в `references/` и закрепить PNG через `--use`. При заданном `source.outline` порог `--threshold` на пиксели маски не влияет. Команда `build` читает готовый `source.file`. После осмотра нового GLB для замены предыдущего выбора добавить `--replace` к `asset select`.

```powershell
uv run --offline --frozen asset select tire_01 "ИМЯ_ФАЙЛА.glb" --reason "Сохранено отверстие и форма боковин"
uv run --offline --frozen asset build tire_01 --all --resume
```

Повторить выбор для мешка и дивана. Контейнер обходится без фотографий и нейросетей. После подготовки входов вернуться к [полной сборке](#готовая-копия). Результат с другим seed требует повторной визуальной проверки.

Для отдельного сравнения LOW и плотного блока с Nanite выполните `uv run --offline --frozen asset benchmark`. Нужны проверенный HIGH, импортированный блок и поддержка DX12/SM6. Копия проекта UE создаётся в `runtime/p1/concrete_block_01/sandbox/<run>/validation/`. Кадры и `metrics.json` находятся в `assets/concrete_block_01/reports/p1/<run>/`. [Отчёт P2](docs/P2.md) поясняет ограничения замеров.

## Добавить второй блок

1. Создать `assets/concrete_block_02/`, скопировать только [манифест блока](assets/concrete_block_01/manifest.json). Задать уникальные `id = concrete_block_02`, `stem = ConcreteBlock_02`, `ue.destination = /Game/Environment/Props/ConcreteBlock_02`. Оставить общий мастер. Каждый предмет получает отдельную проверочную карту. Настроить номера и отметки в `surface.detail.decals`, чтобы не дублировать маркировку. Для отключения всех декалей задать `[]`.
2. Указать источник и права, подготовить собственный `references/isolated.png` в RGBA 1024 × 1024 с проверенной маской. Для другого материала положить `BaseColor.png` и `Roughness.png` в `materials/<имя>/maps/`, записать происхождение, имя материала и реальный размер скана `tile_size_m`.
3. Для этого профиля оставить размеры 180 × 45 × 65 см, выбрать `convex` или `box`. P1 восстанавливает форму конкретного типа ограждения. Другие размеры, отверстия, мягкие предметы и форма без петель требуют отдельного профиля Blender, разметки UV и адаптации проверок. В P2 добавлены четыре профиля из таблицы выше.
4. Повторить `build --until mesh`, выбор, `build --all` и `validate` с новым ID. Проверить кадры и одну копию меша на `/Game/Maps/L_AssetValidation_ConcreteBlock_02`. Для включения шестого предмета в общий кадр потребуется отдельно изменить состав библиотеки, раскладку и проверки сцены.

## Журнал и восстановление

Для `build` и `validate` найдите по строке `Log` журнал `assets/<id>/reports/p1/<run>.json`. Для `scene` и `benchmark` он находится у блока. Состояние, черновики и резервные копии хранятся в `runtime/p1/<id>/`. Если входы или манифест отклонены до начала задания, сначала проверьте сообщение CLI.

После устранения сбоя повторите нужную сборку с `--resume`. При конфликте сверяйте точный путь и копию в `backups/<run>/`. Не заменяйте пакет, пока не выясните происхождение правок. [Восстановление и диагностика](docs/KNOWLEDGE.md) объясняют разницу между готовым результатом, черновиком и журналом прерванной записи.

## Калибровка и тестовый блок без весов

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

## Просмотр

В [скрипте Blender](blender/preview.py) задано имя `ConcreteBlock_01`. Для тестовой формы замените путь после `--out` на `runtime/test_block`. Скрипт обновляет файлы Blender в `previews/`. Для остальных предметов используйте [кадры UE5](docs/MATERIALS.html).

```powershell
$Blender = uv run --offline --frozen python -c "from pipeline.contract import settings; print(settings()['blender'])"
& $Blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python blender/preview.py -- --out assets/concrete_block_01
```

В Unreal Editor открыть проект `validation/AssetValidation.uproject` и карту `/Game/Maps/L_AssetValidation` или `/Game/Maps/L_AssetShowcase`. Убедиться, что объект имеет масштаб 1. В редакторе статического меша включить Simple Collision. Для ручной игровой проверки использовать управляемого персонажа своей игры. Кадры Blender воспроизводят экспортированные карты и форму UCX. Финальную художественную оценку выполнять по игровой камере в UE.
