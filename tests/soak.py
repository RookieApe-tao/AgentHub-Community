"""Bounded soak against disposable local QA only."""
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from time import monotonic, sleep

from admin_agents_api import qa_origin
from collaboration_api import Fixture


def run():
    duration = int(os.environ.get("HUB_SOAK_SECONDS", "3600"))
    assert 1 <= duration <= 86400
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=4) as pool:
        f = Fixture(stack, qa_origin())
        start = monotonic()
        samples = []
        def check(item):
            user, path = item
            t = monotonic()
            user.read(path)
            return monotonic()-t
        while monotonic()-start < duration:
            samples.extend(pool.map(check, [(f.a,"/personal/files"),(f.b,"/settings"),
                (f.c,"/conversations"),(f.x,"/agent/tasks")]))
            sleep(1)
        print(f"PASS {len(samples)} reads in {monotonic()-start:.1f}s p95 {sorted(samples)[int(len(samples)*0.95)]*1000:.0f}ms")


if __name__ == "__main__":
    run()
