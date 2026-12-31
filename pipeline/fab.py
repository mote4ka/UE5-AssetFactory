"""CLI for online Fab acquisition and offline use of immutable local downloads."""
import argparse
import json
from pathlib import Path
import sys

from pipeline import fab_auth, fab_library as library
from pipeline.fab_client import FORMATS, QUIXEL, SITE, FabError, describe, listing_id


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("Нужно положительное целое число")
    return n


def add_commands(parent):
    parser = parent.add_parser("fab", help="Каталог Fab, Megascans и локальная библиотека")
    commands = parser.add_subparsers(dest="fab_cmd", required=True)

    def command(name, help_text, *, listing=False, online=False):
        cmd = commands.add_parser(name, help=help_text, description=help_text)
        if listing:
            cmd.add_argument("uid", type=listing_id, help="UID или ссылка на карточку Fab")
        if online:
            group = cmd.add_mutually_exclusive_group()
            group.add_argument("--account", action="store_true", help="Использовать сеанс после fab login")
            group.add_argument("--login", action="store_true", help="Войти через браузер на один запрос")
        return cmd

    index = command("index", "Начать или продолжить фоновый обход названий Megascans")
    mode = index.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="Показать прогресс без запросов к Fab")
    mode.add_argument("--check", action="store_true", help="Сверить количество и дополнить изменившиеся категории")
    mode.add_argument("--auto", action="store_true", help="Проверка при старте с учётом паузы и ASSETFACTORY_NO_INDEX")
    mode.add_argument("--pause", action="store_true", help="Остановить после текущей страницы")
    mode.add_argument("--refresh", action="store_true", help="Заново обойти каталог в фоне")
    mode.add_argument("--pages", type=positive, help="Получить до N страниц синхронно")
    find = command("find", "Искать по названиям в локальном индексе Megascans")
    find.add_argument("query")
    find.add_argument("--type", choices=("material", "decal", "3d-model", "mesh", "brush"))
    find.add_argument("--format", choices=FORMATS)
    find.add_argument("--free", action="store_true")
    find.add_argument("--count", type=positive, default=5, help="От 1 до 100")
    find.add_argument("--offset", type=int, default=0)
    find.add_argument("--fetch", action="store_true", help="Дополнить индекс одной страницей Fab по запросу")
    search = command("search", "Искать по каталогу Fab", online=True)
    search.add_argument("query", nargs="?", default="")
    seller = search.add_mutually_exclusive_group()
    seller.add_argument("--seller", help="Идентификатор продавца из fab sellers")
    seller.add_argument("--quixel", dest="seller", action="store_const", const=QUIXEL,
                        help="Только Quixel Megascans")
    search.add_argument("--format", choices=FORMATS)
    search.add_argument("--free", action="store_true", help="Только бесплатные предложения")
    search.add_argument("--count", type=positive, default=5, help="От 1 до 24")
    search.add_argument("--cursor", help="nextCursor из предыдущего ответа")
    sellers = command("sellers", "Искать продавца по имени", online=True)
    sellers.add_argument("name")
    command("info", "Форматы, условия и характеристики", listing=True, online=True)
    command("preview", "Сохранить превью в runtime/fab/previews", listing=True, online=True)
    command("library", "Перечислить локальные загрузки")
    command("accept", "Прочитать и подтвердить Fab EULA для анонимных загрузок")
    command("login", "Войти через Epic и сохранить сеанс в хранилище Windows")
    command("logout", "Забыть сохранённый сеанс для этого проекта на этом ПК")
    command("status", "Состояние локального сеанса Windows")
    browser = command("open", "Открыть в браузере свою библиотеку Fab или карточку")
    browser.add_argument("uid", nargs="?", type=listing_id)
    for name, description in (("files", "Показать варианты загрузки"),
                              ("download", "Скачать вариант в локальный кеш"),
                              ("import", "Добавить скачанный вручную файл в локальный кеш")):
        cmd = command(name, description, listing=True, online=name != "import")
        cmd.add_argument("--format", choices=FORMATS, default="texture-set")
        if name != "files":
            cmd.add_argument("--max-mb", type=positive, default=512, help="Лимит файла в МиБ")
        if name == "download":
            cmd.add_argument("--file", type=positive, default=1, help="Номер из fab files (с 1)")
        if name == "import":
            cmd.add_argument("path", type=Path)
    material = command("material", "Подготовить карты из локального ZIP для профиля бетона",
                       listing=True)
    mesh = command("mesh", "Проверить один FBX в Blender и сохранить превью", listing=True)
    mesh.add_argument("--normal", choices=("directx", "opengl"), default="directx",
                      help="Зелёный канал карты Normal в архиве (по умолчанию directx)")
    apply = command("apply", "Создать копию рецепта со сканом из локального ZIP Fab", listing=True)
    apply.add_argument("asset", help="ID предмета")
    apply.add_argument("--recipe", help="Имя исходного рецепта из materials/recipes")
    apply.add_argument("--output", required=True, help="Новое имя в materials/recipes, без .json")
    role = apply.add_mutually_exclusive_group(required=True)
    role.add_argument("--layer", help="Имя заменяемого слоя")
    role.add_argument("--decal", help="Имя заменяемого слота декали")
    apply.add_argument("--normal", choices=("directx","opengl"), required=True,
                       help="Ориентация Normal в архиве. При отсутствии Normal не используется")
    apply.add_argument("--width-cm", type=float, help="Ширина с сохранением пропорций скана")
    apply.add_argument("--area-cm", type=float, nargs=2, metavar=("W","H"),
                       help="Проверенные ширина и высота оригинала вместо scanArea")
    for subcommand in (material, mesh, apply):
        source = subcommand.add_mutually_exclusive_group()
        source.add_argument("--file", type=positive, default=1, help="Номер из fab files")
        source.add_argument("--local", dest="file", action="store_const", const="local",
                            help="Взять файл из fab import")
    material.add_argument("--tile-size-m", type=float, help="Ширина скана в метрах, если недоступна в ZIP")


def run(args, root):
    cmd = args.fab_cmd
    if cmd in ("login", "status", "logout"):
        return fab_auth.session_command(root, cmd)
    if cmd == "open":
        fab_auth.open_browser(SITE + args.uid if args.uid else "https://www.fab.com/library")
        return {"opened": "browser", "scope": "website"}
    if cmd == "accept":
        print(f"I have read and agree to the [Fab End User License Agreement]({fab_auth.EULA}).",
              file=sys.stderr)
        if not sys.stdin.isatty():
            raise FabError("Подтвердите соглашение лично в интерактивном терминале.")
        print("Подтверждаете для этого проекта? [да/нет] ", end="", file=sys.stderr, flush=True)
        return fab_auth.accept(root, input())
    if cmd in ("index", "find"):
        from pipeline import fab_index
        if cmd == "index":
            return fab_index.index(root, inspect=args.status, refresh=args.refresh,
                                   pause=args.pause, pages=args.pages, check=args.check, automatic=args.auto)
        kind = "3d-model" if args.type == "mesh" else args.type
        return fab_index.find(root, args.query, kind=kind, fmt=args.format, free=args.free,
                              count=args.count, offset=args.offset, fetch=args.fetch)
    if cmd == "library":
        return library.library(root)
    if cmd == "import":
        return library.publish(root, args.uid, args.format, "local", args.max_mb * 1024**2,
                               local=args.path)
    if cmd == "mesh":
        from pipeline import fab_mesh
        return fab_mesh.inspect(root, args.uid, args.file, args.normal)
    if cmd == "apply":
        from pipeline import fab_variants
        return fab_variants.apply(root, args)
    if cmd == "material":
        return library.material(root, args.uid, args.file, args.tile_size_m)
    if cmd == "preview" and not args.account and not args.login:
        hit = library.cached_preview(root, args.uid)
        if hit:
            return hit
    if cmd == "download":
        hit = library.cached(root, args.uid, args.format, args.file)
        if hit:
            return dict(hit, cached=True)
    client = fab_auth.client(root, args)
    if cmd == "search":
        if args.count > 24:
            raise ValueError("--count должен быть в диапазоне 1–24")
        return client.search(args.query, seller=args.seller, fmt=args.format, free=args.free,
                             count=args.count, cursor=args.cursor)
    if cmd == "sellers":
        return client.sellers(args.name)
    item = client.details(args.uid)
    if cmd == "info":
        return describe(item)
    if cmd == "preview":
        return library.preview(root, item)
    files = client.files(item, args.format, agreed=not client.signed_in and fab_auth.agreed(root))
    if cmd == "files":
        return library.file_options(files)
    if args.file > len(files):
        raise FabError("Нет такого номера. Проверьте варианты через asset fab files.")
    return library.publish(root, args.uid, args.format, args.file, args.max_mb * 1024**2,
                           item=item, remote=files[args.file - 1])


def main(args, root):
    try:
        result = run(args, root)
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError):
        raise FabError("Неожиданная структура ответа Fab или локальных метаданных") from None
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
