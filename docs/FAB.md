# Fab и Quixel Megascans в AssetFactory

> Номера в сносках указывают пути от корня локальной копии. Эти файлы не входят в Git. Архивные ID прогонов относятся к исходной машине. Новые кадры появляются при сборке.

Команды выполняются из корня проекта в PowerShell. Нужен установленный проект с `uv`. Для просмотра каталога и скачивания достаточно CLI. Команда проверки меша запускает Blender, а полная сборка блока использует Blender и UE5. Параметр `--offline` относится к установке зависимостей через uv. Сами команды поиска и загрузки обращаются к [Fab Agent API](https://www.fab.com/llms.txt).

| Задача | Какой режим выбрать |
|---|---|
| Искать, смотреть карточки и скачивать доступные бесплатные файлы | По умолчанию запросы анонимные. Для загрузки нужно лично принять [Fab EULA](https://www.fab.com/eula). |
| Использовать аккаунт без настройки приложения Epic | `asset fab open` открывает сайт в браузере. Скачанный файл можно добавить через `asset fab import`. |
| Выполнять запросы API от своего имени | Настройте [вход через Epic](#вход-через-epic), затем используйте `--login` или `--account`. |

[Сравнить материалы и посмотреть импортированную модель](FAB.html) · [Повторить сборку](#повторить-сборку) · [Проверить FBX](#проверить-fbx)

## Поиск и выбор

```powershell
uv run --offline --frozen asset fab search "damaged concrete" --quixel --free --format texture-set
uv run --offline --frozen asset fab search "sandstone rock" --quixel --free --format fbx
uv run --offline --frozen asset fab sellers "Quixel"
```

Ответ приходит в JSON. Команда `search` возвращает до пяти карточек по умолчанию. Задайте `--count` от 1 до 24, для следующей страницы передайте `--cursor` со значением `nextCursor`. Флаг `--quixel` выбирает издателя Quixel Megascans. Для другого издателя используйте `--seller` с его `sellerId`. Без обоих параметров поиск идёт по всему каталогу. Описания, теги и названия принадлежат издателям.

Вместо UID можно указать полную ссылку на карточку. Пример для [Concrete Damaged](https://www.fab.com/listings/f3886d7c-0698-49c5-ba07-d5d86e463876).

```powershell
$uid = "f3886d7c-0698-49c5-ba07-d5d86e463876"
uv run --offline --frozen asset fab info $uid
uv run --offline --frozen asset fab preview $uid
```

`info` показывает форматы и лицензии. Цены могут отсутствовать у анонимного пользователя. `preview` сохраняет превью из карточки в `runtime/fab/previews/<uid>/preview.png`. Это иллюстрация издателя.

## Загрузка

Для анонимного запроса вариантов и скачивания сначала ознакомьтесь с [Fab EULA](https://www.fab.com/eula). Если согласны, запустите в терминале `uv run --offline --frozen asset fab accept` и подтвердите свой выбор. Решение сохраняется в `.local/` отдельно для пользователя и каталога проекта. Для доступа через аккаунт согласие проверяет Fab. Если условия лицензий отличаются, откройте карточку и выберите подходящую лицензию на сайте.

```powershell
uv run --offline --frozen asset fab files $uid --format texture-set
uv run --offline --frozen asset fab download $uid --format texture-set --file 2
uv run --offline --frozen asset fab library
```

Проверьте имя и размер варианта в `files`. Для этого материала при проверке номер 2 соответствовал ZIP 2K. Индексы начинаются с 1 и могут отличаться у других публикаций. По умолчанию выбирается первый файл, сначала идут основные файлы, затем учитывается размер по возрастанию. Лимит загрузки составляет 512 МиБ, изменить его можно через `--max-mb`.

Формат по умолчанию — `texture-set`. Для моделей доступны `fbx`, `glb` и `gltf`, если их предлагает издатель. Один вызов загружает один файл. ZIP с моделью сохраняется целиком. Для составного glTF могут понадобиться дополнительные файлы. Автоматического размещения в сцене и подмены ранее принятой формы Hunyuan нет.

В `runtime/fab/<uid>/<формат>/<номер>/` остаются файл и `source.json` с данными источника и SHA-256. Повторный запрос того же номера проверяет и использует локальную копию до обращения к сети. `library` проверяет размеры и хеши локальных файлов. При конфликте сохраните прежний каталог отдельно перед повторной загрузкой. Публикация, покупка и добавление товара в аккаунт через CLI не выполняются.

Для новых ZIP проверяются содержимое, CRC, отсутствие дублей имён, лимиты в 4096 записей и 2 ГиБ суммарного распакованного размера. В архиве текстур ищутся изображения. Для архива модели проверяются расширение и заголовок соответствующего формата. Фактическое число треугольников FBX можно получить через `fab mesh`. Для этого есть [пример с обломками](#проверить-fbx).

## Материал для сборки

```powershell
uv run --offline --frozen asset fab material $uid --file 2
```

Команда работает офлайн. Из ZIP читаются две карты RGB BaseColor и одноканальная Roughness. Поддерживаются квадратные 8-битные JPEG/PNG одинакового размера до 8192 × 8192. Для цвета также распознаются Albedo и Diffuse. Остальные файлы остаются в архиве. Для квадратного скана берётся ширина из `scanArea` в метрах. Если её нет, укажите проверенное значение через `--tile-size-m`.

Результат записывается в `materials/fab_<uid без дефисов>_<номер>/`. Перенесите **только два поля** из ответа в существующий раздел `surface` манифеста блока, сохранив остальные параметры. У проверенного образца [источник и хеши](../materials/fab_f3886d7c069849c5ba07d5d86e463876_2/source.json) соответствуют следующим значениям.

```json
{
  "material": "fab_f3886d7c069849c5ba07d5d86e463876_2",
  "tile_size_m": 2.0
}
```

Далее используйте [обычную сборку](../README.ru.md#один-предмет). Команда `material` самостоятельно не редактирует манифесты и пакеты UE. Профиль блока берёт цвет и шероховатость из скана, нормали и AO запекает по геометрии. У мешка, дивана, шины и контейнера остались собственные процедурные профили.

Для восстановления в новой копии скачайте тот же ZIP и повторите `material`. Если уже есть `source.json`, команда восстановит недостающие карты только при совпадении контрольных сумм. Изменённые вручную карты сохраняются.

## Три скана на одном блоке

[Открыть локальное сравнение](FAB.html) · [Манифест](../assets/concrete_block_fab/manifest.json) · [Параметры материала](MATERIALS.md#три-слоя-fab)

Открывайте HTML из папки `docs` в локальном браузере. В новой копии сначала восстановите ресурсы. Один из исходных снимков сохранён в `runtime/fab-comparison.png` на контрольной станции. [Установка зависимостей](INSTALL.md) · [Передача формы](HANDOFF.md#передача-выбранной-формы).

Вариант `concrete_block_fab` использует ту же утверждённую форму и четыре декали, что и `concrete_block_01`. Образец находится на отдельной карте `/Game/Maps/L_AssetValidation_ConcreteBlock_Fab`. Пакеты хранятся в `/Game/Environment/Props/ConcreteBlock_Fab`. Состав основной сцены из пяти предметов не менялся.

| Источник Quixel Megascans | Проверенный вариант | Применение |
|---|---|---|
| [Concrete Damaged](https://www.fab.com/listings/f3886d7c-0698-49c5-ba07-d5d86e463876) | 2K, 2048 × 2048, 2 × 2 м | Основной бетон. Cycles запекает BaseColor и Roughness. |
| [Mossy Cracked Concrete](https://www.fab.com/listings/43264bd3-da3d-4d55-8cf4-5eee15eb921e) | 2K, 2048 × 1024, 2 × 1 м | Участки повреждённого бетона. Карта Displacement участвует в маске и рельефе. |
| [Moss Patch](https://www.fab.com/listings/b5fad446-5ca0-44b1-96cf-74051936b0e6) | 2K, 2048 × 2048, 0,5 × 0,5 м | Мох у основания. Контур задаёт Opacity из скана. |
| [Concrete Rubble](https://www.fab.com/listings/b056e89c-d9dc-4ff6-bf04-45049a8bef52) | Mid, FBX с картами 2K | Обломки для отдельной проверки геометрии и материала в Blender. |

На момент проверки варианты были доступны бесплатно. Действуют [условия Fab](https://www.fab.com/eula). Проверьте лицензию каждого ресурса для своего проекта. Архивы, извлечённые карты, FBX и сцена Blender остаются локальными. В репозитории достаточно исходников кода, манифеста и описания источников.

### Повторить сборку

В готовой копии с входами и скачанными архивами выполните команды из корня проекта.

```powershell
uv run --offline --frozen asset build concrete_block_fab --all --resume
uv run --offline --frozen asset validate concrete_block_fab
```

Для сборки без UE замените `--all` на `--until export` и отложите `validate` до импорта. Открывайте кадр UE[^file1] после полной сборки.

В новой копии сначала [восстановите окружение и исходный блок](../README.ru.md#первый-запуск-на-новой-машине). Проверьте варианты через `files`. В этом опыте для всех четырёх позиций выбран индекс 2. Сверяйте формат, имя и размер перед первой загрузкой.

```powershell
$base = "f3886d7c-0698-49c5-ba07-d5d86e463876"
$cracks = "43264bd3-da3d-4d55-8cf4-5eee15eb921e"
$moss = "b5fad446-5ca0-44b1-96cf-74051936b0e6"
$rubble = "b056e89c-d9dc-4ff6-bf04-45049a8bef52"
foreach ($id in @($base, $cracks, $moss)) {
    uv run --offline --frozen asset fab files $id --format texture-set
}
uv run --offline --frozen asset fab files $rubble --format fbx
```

```powershell
foreach ($id in @($base, $cracks, $moss)) {
    uv run --offline --frozen asset fab download $id --format texture-set --file 2
    if ($LASTEXITCODE) { throw "Fab download $id" }
}
uv run --offline --frozen asset fab material $base --file 2
uv run --offline --frozen asset fab library
```

Только основной скан проходит через `fab material`. Для двух верхних слоёв [модуль смешивания](../pipeline/fab_layers.py) читает карты непосредственно из проверенных ZIP. Указание одной ширины через `--tile-size-m` не исправляет пропорции прямоугольной карты. Если издатель изменил архив, сравните SHA-256 с `surface.fab_layers` и данными источника. Прежде чем менять ожидаемый хеш, отдельно проверьте новую версию.

Один раз скопируйте входы уже утверждённого блока в новый каталог. Этот пример рассчитан на свежую копию проекта и прервётся, если входы варианта уже есть.

```powershell
$src = "assets/concrete_block_01"
$dst = "assets/concrete_block_fab"
$glb = (Get-Content "$src/generated/selected.json" -Raw -Encoding UTF8 | ConvertFrom-Json).glb
if ($glb -notmatch '^\d+_[0-9a-f]{32}\.glb$') { throw "GLB" }
foreach ($dir in @("references", "generated")) {
    if (Test-Path "$dst/$dir") { throw "Уже существует $dst/$dir" }
}
New-Item -ItemType Directory -Path "$dst/references","$dst/generated"
Copy-Item "$src/references/isolated.png" "$dst/references/"
Copy-Item "$src/generated/selected.json","$src/generated/$glb" "$dst/generated/"
```

Для воспроизведения исходного кадра с одним сканом уберите только `surface.fab_layers` из манифеста варианта и выполните полную сборку. Скопируйте четыре файла `ue_*.png` из `assets/concrete_block_fab/previews/` в соседний подкаталог `single/` перед возвращением секции и повторной сборкой. Зафиксируйте копию манифеста вне Git перед правкой. Если там уже есть снимки, сохраните новую серию под другим именем. Путь к неизменяемым кадрам каждого запуска также есть в `reports/p1/<run>/previews/`. Страница сравнения использует локальные файлы и цифры контрольного прогона.

## Проверить FBX

```powershell
$rubble = "b056e89c-d9dc-4ff6-bf04-45049a8bef52"
uv run --offline --frozen asset fab download $rubble --format fbx --file 2
uv run --offline --frozen asset fab mesh $rubble --file 2 --normal opengl
```

Вторая команда работает офлайн с Blender из локального конфига. Поддерживаются одиночный FBX и ZIP с одним FBX до 256 МиБ. Из архива выбирается не более одной 8-битной карты PNG/JPEG до 4096 px на канал. При нескольких LOD или нескольких комплектах одного типа выберите однозначный вариант. Меш с собственным набором материалов потребует отдельной настройки слотов. Команда назначает всем частям один проверочный материал и использует исходный масштаб.

Если ZIP скачан через сайт, вместо команды `download` используйте `import`. В следующем примере подставьте фактический путь к архиву Concrete Rubble Mid. Флаг `--local` относится к `mesh`.

```powershell
uv run --offline --frozen asset fab import $rubble "D:/Downloads/concrete_rubble_rhlxz_mid.zip" --format fbx
uv run --offline --frozen asset fab mesh $rubble --local --normal opengl
```

Поддерживаются BaseColor, Roughness, Metallic и Normal при наличии UV0. AO сохраняется для проверки отдельно. По умолчанию Normal считается DirectX. Для Concrete Rubble выбрали `--normal opengl` по согласованности направления Normal с производными Bump. Для другого скана проверьте направление освещения. Флаг задаёт интерпретацию исходника в Blender. В экспортируемом блоке UE используется DirectX.

FBX[^file2] · Сцена Blender с упакованными картами[^file3] · Рендер Cycles[^file4] · Отчёт[^file5]

Результаты лежат в `runtime/fab-mesh/<uid>/<вариант>/<normal>/`. Повторный запуск проверяет хеши результатов. При ручных изменениях сохраните свою версию отдельно. В этом опыте Blender 5.3.1 прочитал 10 частей, 4 587 вершин и 9 134 треугольника, у всех частей есть UV0. Габариты группы 14,00 × 10,14 × 6,29 см. У обломков нет подготовленной коллизии и проверенного пакета UE. Для GLB и glTF доступны загрузка и хранение.

## Через сайт Fab

```powershell
uv run --offline --frozen asset fab open
uv run --offline --frozen asset fab open $uid
```

Первая команда открывает [библиотеку аккаунта](https://www.fab.com/library), вторая — карточку. Войдите в браузере, скачайте файл на сайте и подставьте его путь вместо примера.

```powershell
uv run --offline --frozen asset fab import $uid "D:/Downloads/concrete_damaged_ogiqr20_2k.zip"
uv run --offline --frozen asset fab material $uid --local
```

При ручном импорте UID задаёт пользователь. Команда проверяет формат файла локально. Сеанс сайта остаётся в браузере, CLI не читает cookies. Для моделей передайте соответствующий `--format`.

## Вход через Epic

Для авторизации **в самом CLI** нужен собственный OAuth-клиент Epic Account Services (EAS) с разрешённым входом пользователя. Общего ключа AssetFactory нет. Это требуется только для запросов API от имени пользователя.

1. В [Epic Developer Portal](https://dev.epicgames.com/portal/) выберите продукт. Свяжите его клиент с приложением Epic Account Services в **Linked Clients**, разрешите `basic_profile`. Пользователь должен иметь доступ к приложению.
2. В **Product Settings → Clients** зарегистрируйте точный Redirect URL `http://127.0.0.1:8765/fab/callback`. Если вашему клиенту разрешён другой локальный порт или имя `localhost`, задайте совпадающий адрес в `FAB_REDIRECT_URI`. Поддерживается только HTTP на loopback с тем же путём. Для конфигураций с Deployment ID задайте `FAB_DEPLOYMENT_ID`.
3. Укажите идентификатор клиента в своём терминале. При запуске логина CLI запросит Client Secret приложения со скрытым вводом. Для локального менеджера секретов поддерживается переменная окружения `FAB_CLIENT_SECRET`. Не передавайте секрет в аргументах, файлах проекта или чате. Пароль от Epic вводите только на сайте Epic.

```powershell
$env:FAB_CLIENT_ID = "идентификатор-вашего-клиента"
uv run --offline --frozen asset fab login
uv run --offline --frozen asset fab status
uv run --offline --frozen asset fab info $uid --account
uv run --offline --frozen asset fab files $uid --account
uv run --offline --frozen asset fab logout
```

`login` открывает системный браузер и ждёт до трёх минут. При успешном ответе CLI проверяет полученный токен запросом к Fab. В Windows краткосрочный токен сохраняется в диспетчере учётных данных текущего пользователя отдельно для этого проекта. `status` проверяет локальный срок действия. После истечения срока выполните `login` снова. `logout` убирает только локальный сеанс CLI. Вход на сайте сохраняется. Кеш доступен всем, кто может читать папку проекта. Учитывайте права на файлы при совместной работе.

Флаг `--account` явно выбирает сохранённый сеанс. Для разового входа без сохранения используйте, например, `uv run --offline --frozen asset fab info $uid --login`. Без этих флагов сетевые команды всегда анонимны. Доступ к платным файлам зависит от прав аккаунта, лицензии и формата. Подписанные ссылки на скачивание не пишутся в библиотеку, токен не передаётся на CDN.

[Документация по настройке EAS](https://dev.epicgames.com/docs/epic-online-services/accounts-and-social/eos-epic-account-services/getting-started) · [Протокол авторизации Epic](https://dev.epicgames.com/docs/web-api-ref/authentication#web-applications)

## Проверки

```powershell
uv run --offline --frozen python -m pytest -q tests/test_fab.py tests/test_fab_auth.py tests/test_fab_assets.py
```

Проверки используют временные файлы и тестовые ответы. В тесте авторизации локальный сервер принимает HTTP-ответ с неверным, а затем с верным `state`. Браузер, серверы Epic и системное хранилище подменяются в тестах.

### Контрольный прогон 30 декабря 2026 года

Проверены анонимный поиск Quixel, варианты `texture-set` и `fbx`, чтение из кеша, проверка SHA-256 и CRC. Из четырёх архивов Concrete Damaged уже был на диске. Mossy Cracked Concrete (10 421 170 байт), Moss Patch (16 194 959 байт) и Concrete Rubble (11 958 318 байт) скачаны в этом опыте. Запросов на покупку и реального входа в аккаунт не было.

| Что проверили | Результат |
|---|---|
| Один скан[^file6] | 302,3 с. Вариант получил свой меш, MI, три карты 2K и отдельный уровень. Использован утверждённый GLB блока. |
| Добавление двух слоёв[^file7] | 212,7 с. Повторно импортированы только BC, N и ORM. Без запуска ComfyUI и Blender. |
| Итоговая смесь[^file8] | Вес основы 49,8 %, трещин 39,6 %, мха 10,6 %. По сравнению с одним сканом FBX, AO, Metallic и маски декалей совпадают побайтно. В ORM изменился только G. |
| Повторная сборка[^file9] | Все стадии пропущены после проверки хешей. Внешние процессы не запускались. |
| Проверка редактором[^file10] | UE 5.8.4 повторно открыл пакеты блока, пройдены 23 проверки. |

Кадры в сравнении показывают отдельный вариант на проверочном уровне и рендер обломков в Blender. Игровая карта и основной набор из пяти предметов не менялись.

[^file1]: `assets/concrete_block_fab/previews/ue_close.png`
[^file2]: `runtime/fab-mesh/b056e89c-d9dc-4ff6-bf04-45049a8bef52/2/opengl/mesh.fbx`
[^file3]: `runtime/fab-mesh/b056e89c-d9dc-4ff6-bf04-45049a8bef52/2/opengl/mesh.blend`
[^file4]: `runtime/fab-mesh/b056e89c-d9dc-4ff6-bf04-45049a8bef52/2/opengl/preview.png`
[^file5]: `runtime/fab-mesh/b056e89c-d9dc-4ff6-bf04-45049a8bef52/2/opengl/report.json`
[^file6]: `assets/concrete_block_fab/reports/p1/20261230T203146Z-0859c5b5.json`
[^file7]: `assets/concrete_block_fab/reports/p1/20261230T203843Z-0048d4b8.json`
[^file8]: `assets/concrete_block_fab/reports/p1/20261230T204422Z-26e196f6.json`
[^file9]: `assets/concrete_block_fab/reports/p1/20261230T204721Z-8c71d91e.json`
[^file10]: `assets/concrete_block_fab/reports/p1/20261230T204722Z-c1abe9b6.json`
