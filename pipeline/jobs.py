"""Stage receipts, resumable working files and transactional publication."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid

from pipeline.comfy import digest, load


def signature(data):
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False, separators=(",",":")).encode()).hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix+".partial")
    part.write_text(json.dumps(data, indent=2, ensure_ascii=False)+"\n","utf-8")
    os.replace(part,path)


def actual(path):
    return digest(path) if path.is_file() else None


@contextmanager
def exclusive(directory):
    """The OS releases this lock even when the runner is terminated."""
    directory.mkdir(exist_ok=True,parents=True)
    with (directory/"build.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another AssetFactory operation is running") from exc
        yield


def checked_path(parent, rel):
    path = (parent/rel).resolve()
    if not path.is_relative_to(parent.resolve()):
        raise ValueError(f"Outside the working directory: {rel}")
    return path


def replace_file(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name+".partial")
    shutil.copyfile(source,part)
    os.replace(part,dest)


class Publication:
    """Replace only declared outputs. A crash journal remains until state is installed last."""
    def __init__(self, root, cache):
        self.root, self.cache = root, cache
        self.journal = cache/"publication.json"

    def output_path(self, rel):
        path = checked_path(self.root,rel)
        local = self.root/"assets"/self.cache.name
        content = self.root/"validation/Content"
        if path==self.cache/"state.json":
            return path
        if path.is_relative_to(content) and path.suffix in (".umap",".uasset"):
            return path
        if path.is_relative_to(local) and path.relative_to(local).parts[0] not in ("manifest.json","generated","references"):
            return path
        raise ValueError(f"Unexpected publication target: {rel}")

    def recover(self):
        if not self.journal.exists():
            return
        transaction = load(self.journal)
        folder = checked_path(self.cache/"backups",transaction["id"])
        for entry in reversed(transaction["files"]):
            target = self.output_path(entry["path"])
            current = actual(target)
            if current == entry["old"]:
                continue
            if current != entry["new"]:
                raise RuntimeError(f"Manual edit during rollback: {target}. Backup: {folder}")
            if entry["old"] is None:
                saved = checked_path(folder/"unpublished",entry["path"])
                saved.parent.mkdir(parents=True,exist_ok=True)
                os.replace(target,saved)
            else:
                backup = checked_path(folder,entry["path"])
                if actual(backup) != entry["old"]:
                    raise RuntimeError(f"Invalid rollback copy: {backup}")
                replace_file(backup,target)
        os.replace(self.journal,folder/"rolled_back.json")

    def commit(self, changes, run_id):
        # changes ordered as asset outputs -> UE packages -> state
        entries = []
        folder = self.cache/"backups"/run_id
        for dest,(source,before,after) in changes.items():
            if before == after:
                continue
            rel = dest.relative_to(self.root).as_posix()
            if self.output_path(rel)!=dest or actual(source)!=after or actual(dest)!=before:
                raise RuntimeError(f"Concurrent modification: {dest}")
            if before is not None:
                backup = folder/rel
                backup.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(dest,backup)
                if actual(backup)!=before:
                    raise RuntimeError(f"Backup mismatch: {dest}")
            entries.append(dict(path=rel,old=before,new=after))
        if not entries:
            return []
        folder.mkdir(parents=True,exist_ok=True)
        write_json(self.journal,dict(id=run_id,files=entries))
        try:
            for entry in entries:
                target = self.output_path(entry["path"])
                if actual(target)!=entry["old"]:
                    raise RuntimeError(f"Changed while publishing: {target}")
                replace_file(changes[target][0],target)
                if actual(target)!=entry["new"]:
                    raise RuntimeError(f"Publication mismatch: {target}")
            os.replace(self.journal,folder/"committed.json")
        except BaseException:
            self.recover()
            raise
        return [entry["path"] for entry in entries]


class Job:
    def __init__(self, root, asset, target, resume=False, verify=False):
        self.root, self.asset = root, asset
        self.cache = root/"runtime/p1"/asset.name
        self.work = self.cache/"draft"
        self.state_file = self.cache/"state.json"
        self.checkpoint = self.cache/"checkpoint.json"
        self.resume, self.verify = resume, verify
        self.run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-")+uuid.uuid4().hex[:8]
        self.logs = asset/"reports/p1"
        self.path = self.logs/(self.run_id+".json")
        self.log = dict(run=self.run_id, asset=asset.name, target=target, resume=resume,
                        verify=verify, status="running", stages=[], processes=[], published=[])
        self.changes = {}
        self.inputs = {}
        self.tx = Publication(root,self.cache)

    @contextmanager
    def session(self):
        started = time.monotonic()
        self.logs.mkdir(parents=True,exist_ok=True)
        print(f"Log: {self.path.relative_to(self.root)}",flush=True)
        with exclusive(self.cache.parent):
            try:
                self.work.mkdir(parents=True,exist_ok=True)
                if self.tx.journal.exists():
                    if not self.resume or self.verify:
                        raise RuntimeError("Interrupted publication. Run build --all --resume")
                    self.tx.recover()
                self.state_before = actual(self.state_file)
                self.old = load(self.state_file) if self.state_before else {}
                self.pending = load(self.checkpoint) if self.resume and self.checkpoint.exists() else {}
                self.entries = dict(self.old)
                self.done = {}
                yield self
                if not self.verify:
                    self.publish()
                else:
                    self.check_sources()
                self.log["status"]="ok"
            except BaseException as error:
                self.log.update(status="error",error=str(error))
                raise
            finally:
                self.log["seconds"] = round(time.monotonic()-started,3)
                write_json(self.path,self.log)

    def source(self, path):
        if path not in self.inputs:
            self.inputs[path] = digest(path)
        return self.inputs[path]

    @contextmanager
    def event(self,name,inputs):
        mark = time.monotonic()
        event = dict(name=name,inputs=inputs,status="running")
        self.log["stages"].append(event)
        write_json(self.path,self.log)
        try:
            yield event
        except BaseException as exc:
            event.update(status="error",error=str(exc))
            raise
        finally:
            event["seconds"]=round(time.monotonic()-mark,3)
            print(f"{name:15} {event['status']:10} {event.get('reason','')} ({event['seconds']}s)",flush=True)
            write_json(self.path,self.log)

    def run(self, name, args, timeout, env=None):
        log = self.logs/f"{self.run_id}-{name}.log"
        process = dict(name=name, command=[str(arg) for arg in args], log=log.name)
        self.log["processes"].append(process)
        write_json(self.path,self.log)
        start = time.monotonic()
        print(f"Launching {name}",flush=True)
        try:
            with log.open("wb") as stream:
                proc = subprocess.run(args,cwd=self.root,env=env,stdout=stream,
                                      stderr=subprocess.STDOUT,timeout=timeout)
            process["exit"] = proc.returncode
            if proc.returncode:
                raise RuntimeError(f"{name} exited with {proc.returncode}. See {log}")
        finally:
            process["seconds"] = round(time.monotonic()-start,3)
            write_json(self.path,self.log)

    def stage(self, name, inputs, outputs, build):
        """Use a successful receipt only with a complete, matching set of files."""
        key = signature(inputs)
        live = {rel:actual(self.asset/rel) for rel in outputs}
        old = self.old.get(name,{})
        pending = self.pending.get(name,{})
        with self.event(name,inputs) as e:
            e["key"]=key
            # A downstream pass can take ownership of some previous outputs (e.g. final colour).
            # All files still required by this stage must exist and match their recorded digests.
            if old.get("key")==key and all(h and old["files"].get(rel)==h for rel,h in live.items()):
                e.update(status="skip",reason="hashes match")
                if not self.verify:
                    for rel,h in live.items():
                        if actual(self.work/rel)!=h:
                            replace_file(self.asset/rel,self.work/rel)
            elif self.verify:
                raise ValueError(f"Stale stage or damaged output: {name}")
            elif (pending.get("key")==key and
                  pending["files"]=={rel:actual(self.work/rel) for rel in outputs}):
                e.update(status="resume",reason="verified checkpoint")
            else:
                reason = "first build" if not old else ("invalid output" if old["key"]==key else "inputs changed")
                e.update(reason=reason)
                # Isolate a retry from stale files. A failed stage cannot masquerade as success.
                for rel in outputs:
                    existing = self.work/rel
                    if existing.exists():
                        old_file = self.cache/"superseded"/rel
                        old_file.parent.mkdir(parents=True,exist_ok=True)
                        os.replace(existing,old_file)
                build()
                e["status"]="built"
            where = self.asset if self.verify else self.work
            fingerprint = self.source if self.verify else digest
            files = {rel:fingerprint(where/rel) for rel in outputs}
            if not all((where/rel).stat().st_size for rel in outputs):
                raise ValueError(f"Empty output: {name}")
            e["files"]=files
            self.done[name]=self.entries[name]=dict(key=key,files=files)
            if not self.verify:
                for rel,h in files.items():
                    self.changes[self.asset/rel] = (self.work/rel,live[rel],h)
                write_json(self.checkpoint,{**self.pending,**self.done})
            return files

    def check_sources(self):
        for path,h in self.inputs.items():
            if actual(path)!=h:
                raise RuntimeError(f"An input changed during build: {path}")

    def publish(self):
        self.check_sources()
        for dest,(_,before,_) in self.changes.items():
            if actual(dest)!=before:
                raise RuntimeError(f"Output changed during build: {dest}")
        new_state = self.work/"state.json"
        write_json(new_state,self.entries)
        self.changes[self.state_file]=(new_state,self.state_before,digest(new_state))
        self.log["published"]=self.tx.commit(self.changes,self.run_id)
