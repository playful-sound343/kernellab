"""Deterministic synchronization labs: bounded buffer, dining philosophers, and a shared-counter race."""
from __future__ import annotations

from collections import deque

from .models import EventLog, SimulationResult


def producer_consumer(buffer_size: int, operations: list[str]) -> SimulationResult:
    """Bounded buffer: produce blocks when full, consume blocks when empty."""
    if buffer_size < 1:
        raise ValueError("buffer_size must be positive")
    if unknown := {op for op in operations} - {"produce", "consume"}:
        raise ValueError(f"operations must be 'produce' or 'consume', got {sorted(unknown)}")
    buffer: deque[int] = deque()
    log, blocked = EventLog(), 0
    for tick, op in enumerate(operations):
        if op == "produce" and len(buffer) < buffer_size:
            buffer.append(tick)
            log.emit(tick, "produced", size=len(buffer))
        elif op == "consume" and buffer:
            buffer.popleft()
            log.emit(tick, "consumed", size=len(buffer))
        else:
            blocked += 1
            log.emit(tick, "blocked", operation=op, size=len(buffer))
    metrics = {"blocked_operations": float(blocked), "final_buffer_size": float(len(buffer))}
    return SimulationResult("sync", "producer_consumer", metrics, log.events)


def dining_philosophers(philosophers: int = 5, rounds: int = 1, ordered: bool = True) -> SimulationResult:
    """Tick-based simulation. Each tick, every philosopher takes one step in turn:
    pick up the first fork, pick up the second fork (and eat), or put both down.

    naive:   everyone picks up their left fork first -> all hold one fork -> deadlock.
    ordered: always pick up the lower-numbered fork first, which breaks the circular wait.
    """
    if philosophers < 2 or rounds < 1:
        raise ValueError("need at least 2 philosophers and 1 round")
    name = "dining_ordered" if ordered else "dining_naive"
    owner: list[int | None] = [None] * philosophers
    holding: list[list[int]] = [[] for _ in range(philosophers)]
    eating = [False] * philosophers
    meals = [0] * philosophers
    log, blocked, tick, deadlocked = EventLog(), 0, 0, False

    def forks(p: int) -> tuple[int, int]:
        left, right = p, (p + 1) % philosophers
        return (min(left, right), max(left, right)) if ordered else (left, right)

    while any(m < rounds for m in meals):
        progress = False
        for p in range(philosophers):
            if meals[p] >= rounds:
                continue
            if eating[p]:
                for f in holding[p]:
                    owner[f] = None
                holding[p], eating[p] = [], False
                meals[p] += 1
                log.emit(tick, "finished_eating", philosopher=p, meals=meals[p])
                progress = True
                continue
            wanted = forks(p)[len(holding[p])]
            if owner[wanted] is None:
                owner[wanted] = p
                holding[p].append(wanted)
                progress = True
                if len(holding[p]) == 2:
                    eating[p] = True
                    log.emit(tick, "eating", philosopher=p, forks=list(holding[p]))
                else:
                    log.emit(tick, "picked_up", philosopher=p, fork=wanted)
            else:
                blocked += 1
                log.emit(tick, "waiting", philosopher=p, fork=wanted, held_by=owner[wanted])
        tick += 1
        if not progress:
            deadlocked = True
            log.emit(tick, "deadlock", holding={p: h for p, h in enumerate(holding) if h})
            break

    metrics = {"total_meals": float(sum(meals)), "deadlocks": float(deadlocked),
               "blocked_attempts": float(blocked), "ticks": float(tick)}
    return SimulationResult("sync", name, metrics, log.events, {"meals": meals})


def counter_race(workers: int = 2, increments: int = 3, quantum: int = 1, locked: bool = False) -> SimulationResult:
    """Workers each run `increments` x (LOAD, ADD, STORE) on a shared counter under a round-robin
    scheduler that switches every `quantum` instructions. Without a lock, interleaved
    read-modify-write sequences lose updates; with one, the critical section is atomic."""
    if workers < 1 or increments < 1 or quantum < 1:
        raise ValueError("workers, increments and quantum must be positive")
    if workers * increments > 100_000:
        raise ValueError("workers * increments must be at most 100000")
    program = (["ACQUIRE"] if locked else []) + ["LOAD", "ADD", "STORE"] + (["RELEASE"] if locked else [])
    pc = [0] * workers          # index into program
    done = [0] * workers        # completed increments
    register = [0] * workers
    shared, lock_owner = 0, None
    log, steps, blocked, switches = EventLog(), 0, 0, 0

    while any(d < increments for d in done):
        for w in range(workers):
            if done[w] >= increments:
                continue
            switches += 1
            for _ in range(quantum):
                op = program[pc[w]]
                if op == "ACQUIRE" and lock_owner not in (None, w):
                    blocked += 1
                    log.emit(steps, "blocked", worker=w)
                    break  # yield the rest of the slice
                if op == "ACQUIRE":
                    lock_owner = w
                elif op == "LOAD":
                    register[w] = shared
                elif op == "ADD":
                    register[w] += 1
                elif op == "STORE":
                    shared = register[w]
                    log.emit(steps, "store", worker=w, value=shared)
                elif op == "RELEASE":
                    lock_owner = None
                steps += 1
                pc[w] = (pc[w] + 1) % len(program)
                if pc[w] == 0:
                    done[w] += 1
                    if done[w] >= increments:
                        break

    expected = workers * increments
    metrics = {"expected_count": float(expected), "final_count": float(shared),
               "lost_updates": float(expected - shared), "blocked_steps": float(blocked),
               "context_switches": float(switches)}
    return SimulationResult("sync", "counter_locked" if locked else "counter_unlocked", metrics, log.events)
