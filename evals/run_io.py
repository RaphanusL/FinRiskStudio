"""Run one coordinator per output directory; workers never mutate its checkpoints."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing, contextmanager
import json
import sqlite3
from time import sleep


LOCK_FILE = ".run-lock.sqlite3"


@contextmanager
def exclusive_run(out):
    out.mkdir(parents=True, exist_ok=True)
    # A separate SQLite file keeps the OS-backed run lock independent of audit transactions.
    with closing(sqlite3.connect(out / LOCK_FILE, timeout=0)) as guard:
        try:
            guard.execute("PRAGMA journal_mode=MEMORY")
            guard.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorname == "SQLITE_BUSY":
                raise ValueError("输出目录已有运行中的评测") from exc
            raise
        yield


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Windows can deny replacement briefly while a reader holds the old checkpoint.
    for attempt in range(7):
        try:
            temp.replace(path)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33) or attempt == 6:
                raise
            sleep(0.025 * 2**attempt)


def completed_jobs(function, jobs, workers):
    """Yield finished (key, result) pairs; keep at most workers calls in flight."""
    if workers < 1:
        raise ValueError("--workers 须为正整数")
    if workers == 1:
        for key, args in jobs:
            yield key, function(*args)
        return
    jobs = iter(jobs)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {}
        while True:
            while len(pending) < workers:
                job = next(jobs, None)
                if job is None:
                    break
                key, args = job
                pending[pool.submit(function, *args)] = key
            if not pending:
                break
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                yield pending.pop(future), future.result()
