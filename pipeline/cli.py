"""AssetFactory command line, run from the project root through uv."""
import argparse
import sys

from pipeline import contract
from pipeline.build import build
from pipeline.jobs import exclusive, write_json
from pipeline.pin import pin


def main():
    if sys.platform=="win32":
        for stream in (sys.stderr,sys.stdout):
            if hasattr(stream,"reconfigure"):
                stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="asset",description="Локальная сборка моделей для UE5")
    sub = parser.add_subparsers(dest="action",required=True)
    doc = sub.add_parser("doctor",help="Проверить компоненты по отдельности")
    doc.add_argument("id",nargs="?",default="concrete_block_01")
    task = sub.add_parser("build",help="Собрать предмет")
    task.add_argument("id")
    target = task.add_mutually_exclusive_group(required=True)
    target.add_argument("--until",choices=["mesh","export"])
    target.add_argument("--all",action="store_true")
    task.add_argument("--variants",action="store_true",help="После экспорта или импорта собрать варианты по рецепту")
    task.add_argument("--resume",action="store_true",help="Проверить и использовать результаты прерванного запуска")
    sub.add_parser("validate",help="Перепроверить файлы и сохранённые пакеты UE5").add_argument("id")
    select = sub.add_parser("select",help="Закрепить осмотренный GLB по имени файла")
    select.add_argument("id")
    select.add_argument("candidate")
    select.add_argument("--replace",action="store_true")
    select.add_argument("--reason",required=True)
    ref = sub.add_parser("reference",help="Получить локальный референс SDXL или выбрать проверенный PNG")
    ref.add_argument("id",nargs="+")
    ref.add_argument("--use",metavar="PNG")
    ref.add_argument("--threshold",type=int,default=215)
    group = sub.add_parser("batch",help="Собрать список по очереди или все пять предметов")
    group.add_argument("ids",nargs="*")
    goal = group.add_mutually_exclusive_group(required=True)
    goal.add_argument("--until",choices=["mesh","export"])
    goal.add_argument("--all",action="store_true")
    group.add_argument("--resume",action="store_true")
    sub.add_parser("scene",help="Собрать и снять общую карту пяти предметов")
    sub.add_parser("variations",help="Сравнить копии пяти предметов, материалы и декали в отдельной сцене UE5")
    weather = sub.add_parser("weathering",help="Сравнить запечённый и процедурный износ 50 контейнеров в UE5")
    weather.add_argument("--library",action="store_true",help="Добавить по три копии остальных четырёх предметов")
    weather.add_argument("--seed",type=int,help="Seed расстановки от 0 до 4294967295")
    weather.add_argument("--until",choices=["export"],help="Только чистые карты и маски без запуска UE")
    variants = sub.add_parser("variants",help="Вариативные материалы и декали по JSON-рецепту")
    variants.add_argument("ids",nargs="*",metavar="ID")
    variants.add_argument("--library",action="store_true",help="Пять штатных предметов")
    variants.add_argument("--recipe",metavar="NAME",help="Имя из materials/recipes без .json")
    variants.add_argument("--seed",type=int)
    variants.add_argument("--count",type=int,default=3,help="Копий каждого предмета, 1–50")
    goal = variants.add_mutually_exclusive_group()
    goal.add_argument("--check",action="store_true",help="Проверить рецепты и PNG без сборки")
    goal.add_argument("--until",choices=["export"],help="Собрать карты и план без UE")
    sub.add_parser("benchmark",help="Сравнить LOW с плотным Nanite в копии проекта")
    from pipeline import fab
    fab.add_commands(sub)
    args = parser.parse_args()
    try:
        if args.action=="fab":
            return fab.main(args, contract.ROOT)
        if args.action=="variants":
            from pipeline.variants import variants
            result = variants(args.ids,args.library,args.recipe,args.seed,args.count,args.check,args.until=="export")
            print("OK",result["run"] if result else "recipes")
            return 0
        if args.action=="weathering":
            from pipeline.weathering import weathering
            result = weathering(args.seed, args.until=="export", args.library)
            print("OK",result["run"],result["seconds"])
            return 0
        if args.action=="variations":
            from pipeline.variations import variations
            result = variations()
            print("OK",result["run"],result["seconds"])
            return 0
        if args.action in ("scene","benchmark"):
            from pipeline.gallery import gallery
            result = gallery(args.action=="benchmark")
            print("OK",result["run"],result["seconds"])
            return 0
        if args.action=="batch":
            from pipeline.batch import batch, LIBRARY
            result = batch(args.ids or LIBRARY,args.until or "all",args.resume)
            print("Batch",result["run"],"OK" if result["ok"] else "failed")
            return int(not result["ok"])
        if args.action=="reference":
            if args.use and len(args.id)!=1:
                raise ValueError('Select one reference for one id at a time')
            from pipeline.sdxl import reference
            with exclusive(contract.ROOT/"runtime/p1"):
                for key in args.id:
                    reference(contract.ROOT/"assets"/contract.identifier(key),args.use,args.threshold)
            return 0
        asset = contract.ROOT/"assets"/contract.identifier(args.id)
        if args.action=="doctor":
            with exclusive(contract.ROOT/"runtime/p1"):
                report = contract.doctor(asset)
                write_json(asset/"reports/doctor.json",report)
            for name,check in report.items():
                print(name,"OK" if check["ok"] else "FAIL",check.get("value",check.get("error")))
            return int(not all(item["ok"] for item in report.values()))
        if args.action=="select":
            pin(asset/"generated"/args.candidate,args.reason,asset,args.replace)
        else:
            if getattr(args,"variants",False) and args.until=="mesh":
                raise ValueError("--variants requires --until export or --all")
            result = build(asset,getattr(args,"until",None) or "all",
                           getattr(args,"resume",False),args.action=="validate")
            print(f"OK {result['run']}  {result['seconds']}s  {len(result['published'])} changed files")
            if getattr(args,"variants",False):
                from pipeline.variants import variants
                result = variants([args.id],export=args.until=="export")
                print("OK variants",result["run"])
    except (Exception,KeyboardInterrupt) as exc:
        print(f"ERROR {type(exc).__name__}: {exc}",file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
