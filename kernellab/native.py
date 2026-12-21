"""Runs the C++ core (native/, Linux only) and turns its JSON into results like the simulator's."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any

from .models import EventLog, SimulationResult

MAX_STEPS = 2000
MAX_PAGES = 1024


def binary() -> str | None:
    return os.getenv("KLMEM_BIN") or shutil.which("klmem")


def _klmem(*args: str) -> dict[str, Any]:
    path = binary()
    if not path:
        raise ValueError("the native core is not built; use Docker or see native/")
    try:
        done = subprocess.run([path, *args], capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        raise ValueError("native run timed out") from None
    if done.returncode != 0:
        raise ValueError(done.stderr.strip() or f"native run failed with exit code {done.returncode}")
    return json.loads(done.stdout)


def _whole(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be a whole number from {low} to {high}")
    return value


def paging(params: dict[str, Any], policy: str) -> SimulationResult:
    """Replay a reference string against real pages. `writes` lists the positions that are stores."""
    frames = _whole(params["frames"], "frames", 1, MAX_PAGES)
    references = [_whole(r, "each reference", 0, MAX_PAGES - 1) for r in params["references"]]
    if not 1 <= len(references) <= MAX_STEPS:
        raise ValueError(f"references must hold 1 to {MAX_STEPS} pages")
    writes = set(params.get("writes", []))
    refs = ",".join(f"{page}{'w' if i in writes else ''}" for i, page in enumerate(references))
    out = _klmem("pager", policy, str(frames), str(max(references) + 1), refs)

    log = EventLog()
    for tick, step in enumerate(out["trace"]):
        log.emit(tick, "page_fault" if step["fault"] else "page_hit", page=step["page"], write=step["write"],
                 frames=[page for page in step["frames"] if page >= 0])
    metrics = {name: float(out[name]) for name in ("page_faults", "soft_faults", "evictions", "write_backs")}
    metrics["hit_ratio"] = (len(references) - out["page_faults"]) / len(references)
    return SimulationResult("real_vm", policy, metrics, log.events,
                            {"page_size": out["page_size"], "data_intact": out["data_intact"]})


def heap(params: dict[str, Any], fit: str) -> SimulationResult:
    """`operations` are "a<bytes>" to allocate and "f<n>" to free the n-th allocation (from 0)."""
    arena = _whole(params["arena"], "arena", 64, 1 << 24)
    operations = params["operations"]
    if not isinstance(operations, list) or not 1 <= len(operations) <= MAX_STEPS:
        raise ValueError(f"operations must be a list of 1 to {MAX_STEPS} strings")
    if not all(isinstance(op, str) and op[:1] in ("a", "f") and op[1:].isdigit() for op in operations):
        raise ValueError('each operation looks like "a128" or "f0"')
    out = _klmem("heap", fit.removesuffix("_fit"), str(arena), ",".join(operations))
    metrics = {
        "utilization": out["used"] / out["arena"],
        "failure_rate": out["failed"] / max(1, sum(op[0] == "a" for op in operations)),
        "external_fragmentation": out["external_fragmentation"],
        "largest_free": float(out["largest_free"]),
    }
    return SimulationResult("real_heap", fit, metrics, [], {"arena": out["arena"], "blocks": out["blocks"]})
