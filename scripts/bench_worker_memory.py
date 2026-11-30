# SPDX-License-Identifier: AGPL-3.0-or-later
"""Peak memory of the worker's image-rendition job (ADR-028) on a large synthetic original.

    uv run python scripts/bench_worker_memory.py [--size 6000x4000] [--format jpeg|png]
        [--entry render|render_isolated] [--repeat N] [--vips-concurrency N]

A fresh process stands in for the worker: it renders every image profile of a generated photo-like
original and reports the peak resident memory of that process PLUS its children (the ssimulacra2
tool, a rendering subprocess), sampled with `ps` every 25 ms, and its resident memory once the job
has returned (what a long-lived worker keeps between jobs; --repeat runs N jobs in the same
process, the way a worker really runs, and lists the memory kept after each). Env vars (MALLOC_*, VIPS_CONCURRENCY,
LD_PRELOAD...) pass through, so the same script measures a container's allocator settings.
Resident memory is a proxy for the pod's cgroup memory; inside a container `cgroup_peak_mb` is the
container's own peak (it also counts page cache, e.g. the temporary PNGs) when the kernel exposes it.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time


def _proc_tree_rss_kb(root: int) -> int:
    """Linux: resident pages (statm) of `root` and its descendants, from /proc."""
    page_kb = os.sysconf("SC_PAGE_SIZE") // 1024
    parent, rss = {}, {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat") as f:
                parent[int(name)] = int(f.read().rsplit(")", 1)[1].split()[1])
            with open(f"/proc/{name}/statm") as f:
                rss[int(name)] = int(f.read().split()[1]) * page_kb
        except OSError, IndexError, ValueError:
            continue  # the process exited while we looked
    mine, grew = {root}, True
    while grew:
        grew = False
        for pid, ppid in parent.items():
            if ppid in mine and pid not in mine:
                mine.add(pid)
                grew = True
    return sum(rss.get(p, 0) for p in mine)


def _cgroup_peak_mb() -> int | None:
    for path in ("/sys/fs/cgroup/memory.peak", "/sys/fs/cgroup/memory/memory.max_usage_in_bytes"):
        try:
            with open(path) as f:
                return round(int(f.read()) / 2**20)
        except OSError:
            continue
    return None


def _tree_rss_kb(root: int) -> int:
    if os.path.isdir("/proc/self"):
        return _proc_tree_rss_kb(root)
    rows = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid=,rss="], capture_output=True, text=True, check=True
    ).stdout.split()
    triples = list(zip(*[iter(rows)] * 3, strict=True))
    kids: dict[int, list[tuple[int, int]]] = {}
    for pid, ppid, rss in triples:
        kids.setdefault(int(ppid), []).append((int(pid), int(rss)))
    own = {int(p): int(r) for p, _, r in triples}
    total, stack = 0, [root]
    while stack:
        pid = stack.pop()
        total += own.get(pid, 0)
        stack.extend(p for p, _ in kids.get(pid, []))
    return total


def _make_original(size: str, fmt: str = "jpeg") -> bytes:
    import pyvips

    w, h = (int(v) for v in size.split("x"))
    noise = pyvips.Image.gaussnoise(w, h, sigma=18, mean=0, seed=7).gaussblur(1.2)
    xyz = pyvips.Image.xyz(w, h)
    ramp = (xyz[0] * 160 / w + xyz[1] * 70 / h).cast("float")
    band = lambda k: (noise * (0.6 + 0.2 * k) + ramp + 30 * k).cast("uchar")  # noqa: E731
    img = band(0).bandjoin([band(1), band(2)]).copy(interpretation="srgb")
    img = img.draw_rect([240, 240, 240], w // 8, h // 8, w // 3, h // 4, fill=True)
    return img.pngsave_buffer(compression=1) if fmt == "png" else img.jpegsave_buffer(Q=90)


def worker(entry: str, original: str, repeat: int, vips_concurrency: int | None) -> None:
    from lightwake_domain import derivatives
    from lightwake_worker import media_image

    if entry == "render_isolated":
        from lightwake_worker import isolation

        isolation.configure(True, 600)
    if vips_concurrency and hasattr(media_image, "configure"):  # absent before the memory work
        media_image.configure(vips_concurrency=vips_concurrency)

    with open(original, "rb") as f:
        data = f.read()
    seconds, afters, out_bytes = [], [], 0
    for _ in range(repeat):  # the same long-lived process, job after job: how a worker really runs
        started = time.perf_counter()
        out = getattr(media_image, entry)(data, list(derivatives.IMAGE_PROFILES))
        seconds.append(round(time.perf_counter() - started, 1))
        out_bytes = sum(len(o[1]) for o in out)
        del out
        time.sleep(0.5)
        afters.append(round(_tree_rss_kb(os.getpid()) / 1024))
    print(
        json.dumps(
            {
                "seconds": seconds,
                "renditions": len(derivatives.IMAGE_PROFILES),
                "out_bytes": out_bytes,
                "after_mb": afters,
            }
        )
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", default="6000x4000")
    ap.add_argument("--format", default="jpeg", choices=["jpeg", "png"])
    ap.add_argument("--entry", default="render")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--vips-concurrency", type=int)
    ap.add_argument("--original")
    ap.add_argument("--worker", action="store_true")
    args = ap.parse_args()
    if args.worker:
        worker(args.entry, args.original, args.repeat, args.vips_concurrency)
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = args.original or os.path.join(tmp, "original")  # seeded: same pixels every run
        if not args.original:
            with open(path, "wb") as f:
                f.write(_make_original(args.size, args.format))
        cmd = [sys.executable, __file__, "--worker", "--entry", args.entry, "--original", path]
        cmd += ["--repeat", str(args.repeat)]
        if args.vips_concurrency:
            cmd += ["--vips-concurrency", str(args.vips_concurrency)]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
        peak, stop = 0, threading.Event()

        def sample() -> None:
            nonlocal peak
            while not stop.is_set():
                peak = max(peak, _tree_rss_kb(proc.pid))
                time.sleep(0.025)

        t = threading.Thread(target=sample)
        t.start()
        out, _ = proc.communicate()
        stop.set()
        t.join()
        if proc.returncode:
            sys.exit(f"worker process failed with exit code {proc.returncode}")
        result = json.loads(out.strip().splitlines()[-1])
        result.update(
            entry=args.entry,
            size=args.size,
            original=os.path.basename(path) if args.original else args.format,
            peak_mb=round(peak / 1024),
            cgroup_peak_mb=_cgroup_peak_mb(),
        )
        print(json.dumps(result))


if __name__ == "__main__":
    main()
