"""Deadlock detection (wait-for graph) and avoidance (Banker's algorithm)."""
from __future__ import annotations

from .models import EventLog, SimulationResult


def find_cycle(graph: dict[str, list[str]]) -> list[str] | None:
    """Depth-first search; returns the first cycle found as a closed path, e.g. [P1, P2, P1]."""
    on_stack: set[str] = set()
    done: set[str] = set()
    path: list[str] = []

    def visit(node: str) -> list[str] | None:
        if node in on_stack:
            return path[path.index(node):] + [node]
        if node in done:
            return None
        on_stack.add(node)
        path.append(node)
        for neighbour in graph.get(node, []):
            if cycle := visit(neighbour):
                return cycle
        path.pop()
        on_stack.remove(node)
        done.add(node)
        return None

    for node in graph:
        if cycle := visit(node):
            return cycle
    return None


def wait_for(graph: dict[str, list[str]]) -> SimulationResult:
    cycle = find_cycle(graph)
    return SimulationResult("deadlock", "wait_for_dfs", {"deadlocked": float(cycle is not None)}, [],
                            {"cycle": cycle or []})


def bankers(available: list[int], maximum: list[list[int]], allocation: list[list[int]]) -> SimulationResult:
    resources = len(available)
    if len(maximum) != len(allocation) or any(len(row) != resources for row in maximum + allocation):
        raise ValueError("available, maximum and allocation dimensions differ")
    if any(a > m for max_row, alloc_row in zip(maximum, allocation) for a, m in zip(alloc_row, max_row)):
        raise ValueError("allocation cannot exceed maximum")
    if any(v < 0 for v in available) or any(v < 0 for row in maximum + allocation for v in row):
        raise ValueError("resource counts must be non-negative")

    need = [[m - a for m, a in zip(max_row, alloc_row)] for max_row, alloc_row in zip(maximum, allocation)]
    work, finished, sequence = list(available), [False] * len(maximum), []
    log = EventLog()
    progress = True
    while progress:
        progress = False
        for i, row in enumerate(need):
            if not finished[i] and all(n <= w for n, w in zip(row, work)):
                work = [w + a for w, a in zip(work, allocation[i])]
                finished[i] = True
                sequence.append(i)
                log.emit(len(sequence), "process_finishes", process=i, work=list(work))
                progress = True

    safe = all(finished)
    metrics = {"safe": float(safe), "safe_processes": float(len(sequence))}
    return SimulationResult("deadlock", "bankers", metrics, log.events,
                            {"safe_sequence": sequence if safe else [], "need": need,
                             "unfinished": [i for i, f in enumerate(finished) if not f]})
