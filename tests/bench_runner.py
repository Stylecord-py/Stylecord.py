import argparse
import asyncio
import functools
import os
import sys
import time

import conftest
import _workers

from stylecord._shareability import aio, runner

async def io_task():
    await aio.sleep(0.01)

def workloads(cpu_n):
    async def cpu_task():
        return _workers.cpu_bound(cpu_n)

    cpu_sync = functools.partial(_workers.cpu_bound, cpu_n)

    return {
        "cpu": {"task": cpu_task, "thread": cpu_sync, "process": cpu_sync},
        "io": {"task": io_task, "thread": _workers.io_bound, "process": _workers.io_bound},
    }

async def measure(func, mode, calls):
    start = time.perf_counter()
    await aio.gather(*[runner.run(func, mode=mode) for _ in range(calls)])
    return time.perf_counter() - start

async def main(calls, workers, cpu_n):
    runner.configure(process_workers=workers)

    await runner.run(_workers.get_pid, mode="process")

    print(f"calls={calls} cpu_n={cpu_n} cpu_count={os.cpu_count()} process_workers={workers or max((os.cpu_count() or 2) - 1, 1)} python={sys.version.split()[0]}")
    print(f"{'workload':<10}{'mode':<10}{'total (s)':>12}{'per call (ms)':>16}")

    for workload, modes in workloads(cpu_n).items():
        for mode, func in modes.items():
            total = await measure(func, mode, calls)
            print(f"{workload:<10}{mode:<10}{total:>12.3f}{total / calls * 1000:>16.3f}")

    runner.shutdown()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--calls", type=int, default=200)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--cpu-n", type=int, default=30000)
    args = parser.parse_args()

    asyncio.run(main(args.calls, args.workers, args.cpu_n))
