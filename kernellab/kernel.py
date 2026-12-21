"""Dispatches (module, algorithm, params) to the right simulation and documents the defaults."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import limits, native
from .deadlock import bankers, wait_for
from .memory import FIT_ALGORITHMS, PAGE_ALGORITHMS, allocate, buddy_allocate, page_replace
from .models import Process, SimulationResult
from .scheduling import SCHEDULERS
from .synchronization import counter_race, dining_philosophers, producer_consumer

Runner = Callable[[dict[str, Any]], SimulationResult]


def _cpu(name: str) -> Runner:
    return lambda p: SCHEDULERS[name]([Process(**x) for x in p["processes"]], int(p.get("quantum", 2)))


def _fit(name: str) -> Runner:
    return lambda p: allocate(p["blocks"], p["requests"], name)


def _pages(name: str) -> Runner:
    return lambda p: page_replace(p["references"], int(p["frames"]), name)


def _dining(ordered: bool) -> Runner:
    return lambda p: dining_philosophers(int(p["philosophers"]), int(p["rounds"]), ordered)


def _counter(locked: bool) -> Runner:
    return lambda p: counter_race(int(p["workers"]), int(p["increments"]), int(p["quantum"]), locked)


RUNNERS: dict[str, dict[str, Runner]] = {
    "cpu": {name: _cpu(name) for name in SCHEDULERS},
    "memory": {**{name: _fit(name) for name in FIT_ALGORITHMS},
               "buddy": lambda p: buddy_allocate(int(p["memory_size"]), p["requests"])},
    "vm": {name: _pages(name) for name in PAGE_ALGORITHMS},
    "deadlock": {"bankers": lambda p: bankers(p["available"], p["maximum"], p["allocation"]),
                 "wait_for_dfs": lambda p: wait_for(p["graph"])},
    "sync": {"producer_consumer": lambda p: producer_consumer(int(p["buffer_size"]), p["operations"]),
             "dining_naive": _dining(False), "dining_ordered": _dining(True),
             "counter_unlocked": _counter(False), "counter_locked": _counter(True)},
}

# Real memory, run by the C++ core. Listed only where that binary exists (Linux and Docker).
if native.binary():
    RUNNERS["real_vm"] = {name: (lambda p, name=name: native.paging(p, name)) for name in ("fifo", "clock")}
    RUNNERS["real_heap"] = {name: (lambda p, name=name: native.heap(p, name)) for name in FIT_ALGORITHMS}

LABELS = {"real_vm": "Real paging (C++)", "real_heap": "Real heap (C++)",
          "cpu": "CPU scheduling", "memory": "Memory allocation", "vm": "Virtual memory",
          "deadlock": "Deadlock", "sync": "Synchronization"}

_CPU = {"quantum": 2, "processes": [{"pid": "P1", "arrival": 0, "burst": 7, "priority": 2},
                                    {"pid": "P2", "arrival": 2, "burst": 4, "priority": 1},
                                    {"pid": "P3", "arrival": 4, "burst": 1, "priority": 3}]}
_FIT = {"blocks": [100, 500, 200, 300, 600], "requests": [212, 417, 112, 426]}
_VM = {"frames": 3, "references": [1, 2, 3, 4, 1, 2, 5, 1, 2, 3, 4, 5]}
_DINING = {"philosophers": 5, "rounds": 3}
_COUNTER = {"workers": 2, "increments": 3, "quantum": 1}

# Algorithms in the same module share a default workload where possible, so runs are comparable.
DEFAULT_PARAMS: dict[str, dict[str, dict[str, Any]]] = {
    "cpu": {name: _CPU for name in SCHEDULERS},
    "memory": {**{name: _FIT for name in FIT_ALGORITHMS},
               "buddy": {"memory_size": 1024, "requests": [64, 120, 200, 300]}},
    "vm": {name: _VM for name in PAGE_ALGORITHMS},
    "deadlock": {"bankers": {"available": [3, 3, 2],
                             "maximum": [[7, 5, 3], [3, 2, 2], [9, 0, 2], [2, 2, 2], [4, 3, 3]],
                             "allocation": [[0, 1, 0], [2, 0, 0], [3, 0, 2], [2, 1, 1], [0, 0, 2]]},
                 "wait_for_dfs": {"graph": {"P1": ["P2"], "P2": ["P3"], "P3": ["P1"]}}},
    "sync": {"producer_consumer": {"buffer_size": 3,
                                   "operations": ["produce", "produce", "consume", "consume", "consume"]},
             "dining_naive": _DINING, "dining_ordered": _DINING,
             "counter_unlocked": _COUNTER, "counter_locked": _COUNTER},
}


_REAL_VM = {**_VM, "writes": [0, 4, 7]}
# Two holes and a large tail: worst fit spends the tail on a small request, so the last one no longer fits.
_REAL_HEAP = {"arena": 4096, "operations": ["a600", "a100", "a300", "a100", "f0", "f2", "a250", "a2700"]}
DEFAULT_PARAMS["real_vm"] = {name: _REAL_VM for name in ("fifo", "clock")}
DEFAULT_PARAMS["real_heap"] = {name: _REAL_HEAP for name in FIT_ALGORITHMS}


def catalog() -> list[dict[str, Any]]:
    return [{"module": module, "label": LABELS[module],
             "algorithms": [{"name": name, "default_params": DEFAULT_PARAMS[module][name]} for name in algorithms]}
            for module, algorithms in RUNNERS.items()]


def run(module: str, algorithm: str, params: dict[str, Any]) -> SimulationResult:
    if module not in RUNNERS:
        raise ValueError(f"unknown module '{module}'; use one of {sorted(RUNNERS)}")
    if algorithm not in RUNNERS[module]:
        raise ValueError(f"unknown {module} algorithm '{algorithm}'; use one of {sorted(RUNNERS[module])}")
    limits.check(module, params)
    try:
        return RUNNERS[module][algorithm](params)
    except KeyError as missing:
        raise ValueError(f"missing parameter: {missing.args[0]}") from None
    except TypeError as error:
        raise ValueError(f"invalid parameters: {error}") from None
