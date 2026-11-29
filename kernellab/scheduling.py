"""CPU scheduling: FCFS, SJF, Priority (non-preemptive), SRTF and Round Robin."""
from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from heapq import heappop, heappush

from .models import EventLog, Process, SimulationResult


@dataclass
class _State:
    process: Process
    remaining: int
    first_start: int | None = None
    finish: int | None = None


def _prepare(processes: Iterable[Process]) -> list[_State]:
    ordered = sorted(processes, key=lambda p: (p.arrival, p.pid))
    if not ordered:
        raise ValueError("at least one process is required")
    if len({p.pid for p in ordered}) != len(ordered):
        raise ValueError("process ids must be unique")
    return [_State(p, p.burst) for p in ordered]


def _result(name: str, states: list[_State], log: EventLog) -> SimulationResult:
    rows = []
    for s in states:
        p = s.process
        turnaround = s.finish - p.arrival
        rows.append({"pid": p.pid, "arrival": p.arrival, "burst": p.burst, "start": s.first_start,
                     "finish": s.finish, "waiting": turnaround - p.burst, "turnaround": turnaround,
                     "response": s.first_start - p.arrival})
    n = len(rows)
    makespan = max(r["finish"] for r in rows)
    metrics = {
        "avg_waiting_time": sum(r["waiting"] for r in rows) / n,
        "avg_turnaround_time": sum(r["turnaround"] for r in rows) / n,
        "avg_response_time": sum(r["response"] for r in rows) / n,
        "makespan": makespan,
        "throughput": n / max(1, makespan),
    }
    return SimulationResult("cpu", name, metrics, log.events, {"processes": rows})


def _non_preemptive(name: str, processes: Iterable[Process], key: Callable[[Process], tuple]) -> SimulationResult:
    """Run each chosen process to completion; `key` picks the next one from the ready set."""
    states = _prepare(processes)
    ready: list[tuple[tuple, str, _State]] = []
    log, now, i = EventLog(), 0, 0
    while i < len(states) or ready:
        if not ready:
            now = max(now, states[i].process.arrival)
        while i < len(states) and states[i].process.arrival <= now:
            s = states[i]
            heappush(ready, (key(s.process), s.process.pid, s))
            i += 1
        _, _, s = heappop(ready)
        s.first_start = now
        log.emit(now, "dispatch", pid=s.process.pid)
        now += s.remaining
        s.remaining, s.finish = 0, now
        log.emit(now, "complete", pid=s.process.pid)
    return _result(name, states, log)


def fcfs(processes: Iterable[Process], quantum: int = 2) -> SimulationResult:
    return _non_preemptive("fcfs", processes, key=lambda p: (p.arrival,))


def sjf(processes: Iterable[Process], quantum: int = 2) -> SimulationResult:
    return _non_preemptive("sjf", processes, key=lambda p: (p.burst,))


def priority(processes: Iterable[Process], quantum: int = 2) -> SimulationResult:
    return _non_preemptive("priority", processes, key=lambda p: (p.priority, p.arrival))


def srtf(processes: Iterable[Process], quantum: int = 2) -> SimulationResult:
    """Preemptive SJF: re-evaluate the shortest remaining time whenever a process arrives."""
    states = _prepare(processes)
    ready: list[tuple[int, str, _State]] = []
    log, now, i = EventLog(), 0, 0

    def admit() -> None:
        nonlocal i
        while i < len(states) and states[i].process.arrival <= now:
            s = states[i]
            heappush(ready, (s.remaining, s.process.pid, s))
            i += 1

    while i < len(states) or ready:
        if not ready:
            now = max(now, states[i].process.arrival)
        admit()
        _, _, s = heappop(ready)
        if s.first_start is None:
            s.first_start = now
        log.emit(now, "dispatch", pid=s.process.pid)
        next_arrival = states[i].process.arrival if i < len(states) else None
        run_for = s.remaining if next_arrival is None else min(s.remaining, next_arrival - now)
        now += run_for
        s.remaining -= run_for
        admit()
        if s.remaining:
            heappush(ready, (s.remaining, s.process.pid, s))
        else:
            s.finish = now
            log.emit(now, "complete", pid=s.process.pid)
    return _result("srtf", states, log)


def round_robin(processes: Iterable[Process], quantum: int = 2) -> SimulationResult:
    """Time slices of `quantum`; processes arriving during a slice queue ahead of the preempted one."""
    if quantum <= 0:
        raise ValueError("quantum must be positive")
    states = _prepare(processes)
    ready: deque[_State] = deque()
    log, now, i = EventLog(), 0, 0

    def admit() -> None:
        nonlocal i
        while i < len(states) and states[i].process.arrival <= now:
            ready.append(states[i])
            i += 1

    while i < len(states) or ready:
        if not ready:
            now = max(now, states[i].process.arrival)
        admit()
        s = ready.popleft()
        if s.first_start is None:
            s.first_start = now
        run_for = min(quantum, s.remaining)
        log.emit(now, "dispatch", pid=s.process.pid, slice=run_for)
        now += run_for
        s.remaining -= run_for
        admit()
        if s.remaining:
            ready.append(s)
        else:
            s.finish = now
            log.emit(now, "complete", pid=s.process.pid)
    return _result("round_robin", states, log)


SCHEDULERS: dict[str, Callable[[Iterable[Process], int], SimulationResult]] = {
    "fcfs": fcfs, "sjf": sjf, "srtf": srtf, "round_robin": round_robin, "priority": priority,
}
