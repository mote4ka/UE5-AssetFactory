"""Sequential launches. Each asset owns its state, package set and failure log."""
from datetime import datetime, timezone
import uuid

from pipeline import contract
from pipeline.build import build
from pipeline.jobs import write_json

LIBRARY = ("concrete_block_01","trash_bag_01","tire_01","old_sofa_01","metal_container_01")


def batch(ids=LIBRARY,target="all",resume=False):
    if not ids or len({contract.identifier(key).casefold() for key in ids})!=len(ids):
        raise ValueError("Provide unique asset ids")
    run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-")+uuid.uuid4().hex[:8]
    path = contract.ROOT/"runtime/batches"/(run+".json")
    report = dict(run=run,target=target,items=[],ok=False)
    print("Batch",path,flush=True)
    write_json(path,report)
    for key in ids:
        item = {"id":key}
        report["items"].append(item)
        try:
            result = build(contract.ROOT/"assets"/key,target,resume)
            item.update(status=result["status"],run=result["run"],seconds=result["seconds"],
                        published=result["published"],processes=[p["name"] for p in result["processes"]])
        except Exception as exc:
            item.update(status="error",error=str(exc))
            print(key,type(exc).__name__,exc,flush=True)
            # Do not start a GPU consumer while the preceding prompt may still be running.
            if isinstance(exc,(TimeoutError,ConnectionError)) or "submission" in str(exc).lower():
                break
        finally:
            write_json(path,report)
    report["ok"] = len(ids)==len(report["items"]) and all(i["status"]=="ok" for i in report["items"])
    write_json(path,report)
    return report
