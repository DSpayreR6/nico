"""
Limits for the safe rebuild: how many build jobs and compiler threads fit
into the memory of this machine.

`nixos-rebuild` takes two knobs. `--max-jobs` is the number of packages
built at the same time, `--cores` the number of threads each of them may
use. Memory use is roughly jobs × cores × what one compiler process needs,
so the suggestion divides the memory that is free right now by a rule of
thumb per thread.

It stays an estimate: what a build really needs depends on the package (a
linker run or LTO takes far more than 2 GiB), and `--cores` is only a
request the package may ignore. The suggestion therefore keeps jobs at 1 –
two large packages at once are what brings a machine down – and holds back
a reserve for the desktop before it divides.

Reads /proc/meminfo only with the release "hardware and system values"
(hostread.HARDWARE, Martin 2026-12-29; until then the choice of the safe
rebuild counted as consent). The routes check the switch and pass
`measure=`. No web context needed.

`load()` is the live view of the rebuild monitor (CPU, memory, swap),
behind the same switch: /proc/stat, /proc/meminfo, /proc/swaps.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

GIB = 1024 ** 3

# Rule of thumb for one C++ compiler process.
BYTES_PER_THREAD = 2 * GIB
# Held back for desktop and browser, which keep growing during a build:
# a share of the total memory, but never less than the floor.
RESERVE_SHARE = 0.10
RESERVE_FLOOR = 2 * GIB
# What the safe rebuild used before it measured anything.
FALLBACK_CORES = 4

MEMINFO = Path("/proc/meminfo")
STAT    = Path("/proc/stat")
SWAPS   = Path("/proc/swaps")


def cpu_count() -> int:
    return max(1, os.cpu_count() or 1)


def read_meminfo(path: Path = MEMINFO) -> dict | None:
    """Return {'total': bytes, 'available': bytes} or None when unreadable.

    Swap is deliberately left out: a build that only fits with swap makes
    the machine unusable long before it fails.
    """
    try:
        raw = Path(path).read_text(encoding="ascii", errors="replace")  # outside-config
    except OSError:
        return None
    found = {}
    for line in raw.splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            parts = rest.split()
            if parts and parts[0].isdigit():
                found[key] = int(parts[0]) * 1024      # the file counts in kB
    if "MemTotal" not in found or "MemAvailable" not in found:
        return None
    return {"total": found["MemTotal"], "available": found["MemAvailable"]}


def suggest(meminfo: dict | None = None, cpus: int | None = None,
            *, measure: bool = True) -> dict:
    """Suggested limits for this machine.

    Returns jobs, cores, cpus, measured and – when measured – total, available,
    reserve and usable in bytes. `measure=False` skips reading /proc, so
    tests can pass `meminfo=None` and get the fallback.
    """
    cpus = max(1, int(cpus)) if cpus else cpu_count()
    if meminfo is None and measure:
        meminfo = read_meminfo()
    if not meminfo:
        return {"jobs": 1, "cores": min(FALLBACK_CORES, cpus), "cpus": cpus,
                "measured": False}

    total     = int(meminfo["total"])
    available = int(meminfo["available"])
    reserve   = max(RESERVE_FLOOR, int(total * RESERVE_SHARE))
    usable    = max(0, available - reserve)
    cores     = max(1, min(cpus, usable // BYTES_PER_THREAD))
    return {"jobs": 1, "cores": int(cores), "cpus": cpus, "measured": True,
            "total": total, "available": available,
            "reserve": reserve, "usable": usable}


def clean(value, cpus: int | None = None) -> int | None:
    """A user-supplied limit as int within 1..cpus, or None when it is not one.

    None means "automatic". bool is rejected on purpose: True would otherwise
    pass as 1.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value.isdigit():
            return None
        value = int(value)
    if isinstance(value, float):
        if not value.is_integer():
            return None
        value = int(value)
    if not isinstance(value, int):
        return None
    cpus = max(1, int(cpus)) if cpus else cpu_count()
    if value < 1 or value > cpus:
        return None
    return value


def resolve(jobs=None, cores=None, settings: dict | None = None,
            *, measure: bool = True) -> tuple[int, int]:
    """The limits a safe rebuild runs with: (jobs, cores).

    Order per value: the one passed in, then the one stored in the app
    settings, then the suggestion. Anything that is not a whole number
    within 1..cpus counts as not given. `measure=False` (no release to read
    this machine): the fallback instead of the suggestion.
    """
    settings = settings or {}
    cpus = cpu_count()
    jobs  = clean(jobs, cpus)  or clean(settings.get("rebuild_safe_jobs"), cpus)
    cores = clean(cores, cpus) or clean(settings.get("rebuild_safe_cores"), cpus)
    if jobs is None or cores is None:
        hint = suggest(cpus=cpus, measure=measure)
        jobs  = jobs  or hint["jobs"]
        cores = cores or hint["cores"]
    return jobs, cores


# ── Live load for the rebuild monitor ─────────────────────────────────────

def _read_cpu_times(path: Path = STAT) -> tuple[int, int] | None:
    """(busy, total) jiffies of all CPUs together, or None when unreadable.
    Idle and iowait count as not busy."""
    try:
        first = Path(path).read_text(encoding="ascii", errors="replace").split("\n", 1)[0]  # outside-config
    except OSError:
        return None
    parts = first.split()
    if len(parts) < 5 or parts[0] != "cpu":
        return None
    try:
        nums = [int(x) for x in parts[1:9]]     # user … steal; guest is counted in user
    except ValueError:
        return None
    idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
    total = sum(nums)
    return total - idle, total


def _read_mem_swap(path: Path = MEMINFO) -> dict | None:
    """MemTotal, MemAvailable, SwapTotal, SwapFree in bytes, or None."""
    try:
        raw = Path(path).read_text(encoding="ascii", errors="replace")  # outside-config
    except OSError:
        return None
    want = ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")
    found = {}
    for line in raw.splitlines():
        key, _, rest = line.partition(":")
        if key in want:
            parts = rest.split()
            if parts and parts[0].isdigit():
                found[key] = int(parts[0]) * 1024
    if "MemTotal" not in found or "MemAvailable" not in found:
        return None
    return found


def _swap_is_zram(path: Path = SWAPS) -> bool:
    """True when every active swap device is zram - swap then lives
    compressed in RAM. Mixed or unreadable: False."""
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[1:]  # outside-config
    except OSError:
        return False
    names = [ln.split()[0] for ln in lines if ln.strip()]
    return bool(names) and all(n.startswith("/dev/zram") for n in names)


_cpu_last: tuple[int, int] | None = None
_cpu_lock = threading.Lock()


def _pct(part: float, whole: float) -> int:
    return max(0, min(100, round(100 * part / whole))) if whole > 0 else 0


def load(stat: Path = STAT, meminfo: Path = MEMINFO, swaps: Path = SWAPS) -> dict:
    """Current load of this machine: cpu, ram and swap in percent.

    cpu is the share since the previous call (the first call has nothing to
    compare with and returns None); ram is MemTotal - MemAvailable; swap is
    None when the machine has none. The caller checks the release
    (hostread.HARDWARE).
    """
    global _cpu_last
    cpu = None
    times = _read_cpu_times(stat)
    if times is not None:
        with _cpu_lock:
            last, _cpu_last = _cpu_last, times
        if last is not None and times[1] > last[1]:
            cpu = _pct(times[0] - last[0], times[1] - last[1])
    mem = _read_mem_swap(meminfo) or {}
    ram = None
    if "MemTotal" in mem:
        ram = _pct(mem["MemTotal"] - mem["MemAvailable"], mem["MemTotal"])
    swap = None
    if mem.get("SwapTotal"):
        swap = _pct(mem["SwapTotal"] - mem.get("SwapFree", mem["SwapTotal"]),
                    mem["SwapTotal"])
    return {"cpu": cpu, "ram": ram, "swap": swap,
            "zram": swap is not None and _swap_is_zram(swaps)}
