"""Contiguous allocation (first/best/worst fit), buddy allocation and page replacement."""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass

from .models import EventLog, SimulationResult

FIT_ALGORITHMS = ("first_fit", "best_fit", "worst_fit")
PAGE_ALGORITHMS = ("fifo", "lru", "clock", "optimal")


@dataclass
class Block:
    start: int
    size: int


def _positive(values: Iterable[int], name: str) -> list[int]:
    values = [int(v) for v in values]
    if any(v <= 0 for v in values):
        raise ValueError(f"{name} must be positive integers")
    return values


def _fragmentation(remaining: int, largest_free: int) -> float:
    """Share of free memory that is not in the largest free hole (0 = one contiguous hole)."""
    return 0.0 if remaining == 0 else 1 - largest_free / remaining


def allocate(blocks: Iterable[int], requests: Iterable[int], algorithm: str) -> SimulationResult:
    if algorithm not in FIT_ALGORITHMS:
        raise ValueError(f"unknown allocation algorithm; use one of {FIT_ALGORITHMS}")
    sizes = _positive(blocks, "blocks")
    request_list = _positive(requests, "requests")

    starts = [sum(sizes[:i]) for i in range(len(sizes))]
    free = [Block(start, size) for start, size in zip(starts, sizes)]
    log, placements, failed = EventLog(), [], 0
    for tick, request in enumerate(request_list):
        candidates = [b for b in free if b.size >= request]
        if not candidates:
            failed += 1
            log.emit(tick, "allocation_failed", request=request)
            continue
        if algorithm == "first_fit":
            chosen = candidates[0]
        elif algorithm == "best_fit":
            chosen = min(candidates, key=lambda b: b.size)
        else:
            chosen = max(candidates, key=lambda b: b.size)
        placements.append({"request": request, "start": chosen.start, "block_size": chosen.size})
        log.emit(tick, "allocated", request=request, start=chosen.start)
        chosen.start += request
        chosen.size -= request
        if chosen.size == 0:
            free.remove(chosen)

    total = sum(sizes)
    remaining = sum(b.size for b in free)
    metrics = {
        "utilization": (total - remaining) / total if total else 0.0,
        "failure_rate": failed / max(1, len(request_list)),
        "external_fragmentation": _fragmentation(remaining, max((b.size for b in free), default=0)),
        "internal_fragmentation": 0.0,  # contiguous fits allocate exactly the requested size
    }
    return SimulationResult("memory", algorithm, metrics, log.events,
                            {"placements": placements, "free_blocks": [vars(b) for b in free]})


def buddy_allocate(memory_size: int, requests: Iterable[int]) -> SimulationResult:
    """Split power-of-two blocks on demand. Freeing and coalescing are out of scope."""
    if memory_size < 1 or memory_size & (memory_size - 1):
        raise ValueError("memory_size must be a positive power of two")
    request_list = _positive(requests, "requests")

    free: dict[int, list[int]] = {memory_size: [0]}
    log, placements, failed, internal = EventLog(), [], 0, 0
    for tick, request in enumerate(request_list):
        required = 1 << (request - 1).bit_length()
        size = required
        while size <= memory_size and not free.get(size):
            size *= 2
        if size > memory_size:
            failed += 1
            log.emit(tick, "allocation_failed", request=request)
            continue
        start = free[size].pop()
        while size > required:  # split, keeping the lower half
            size //= 2
            free.setdefault(size, []).append(start + size)
        placements.append({"request": request, "start": start, "block_size": required})
        internal += required - request
        log.emit(tick, "allocated", request=request, start=start, block_size=required)

    remaining = sum(size * len(starts) for size, starts in free.items())
    largest = max((size for size, starts in free.items() if starts), default=0)
    metrics = {
        "utilization": (memory_size - remaining) / memory_size,
        "failure_rate": failed / max(1, len(request_list)),
        "internal_fragmentation": float(internal),
        "external_fragmentation": _fragmentation(remaining, largest),
    }
    return SimulationResult("memory", "buddy", metrics, log.events,
                            {"placements": placements, "free_lists": {k: v for k, v in free.items() if v}})


def page_replace(references: list[int], frames: int, algorithm: str) -> SimulationResult:
    if frames < 1:
        raise ValueError("frames must be positive")
    if algorithm not in PAGE_ALGORITHMS:
        raise ValueError(f"unknown page replacement algorithm; use one of {PAGE_ALGORITHMS}")

    resident: list[int] = []
    load_order: deque[int] = deque()   # FIFO
    last_used: dict[int, int] = {}     # LRU
    referenced: dict[int, bool] = {}   # Clock reference bits
    hand = 0
    log, faults = EventLog(), 0

    def victim(tick: int) -> int:
        nonlocal hand
        if algorithm == "fifo":
            return load_order[0]
        if algorithm == "lru":
            return min(resident, key=last_used.__getitem__)
        if algorithm == "optimal":
            def next_use(page: int) -> float:
                return next((j for j in range(tick + 1, len(references)) if references[j] == page), float("inf"))
            return max(resident, key=next_use)
        while referenced.get(resident[hand]):  # clock: second chance
            referenced[resident[hand]] = False
            hand = (hand + 1) % frames
        page = resident[hand]
        hand = (hand + 1) % frames
        return page

    for tick, page in enumerate(references):
        if page in resident:
            log.emit(tick, "page_hit", page=page, frames=list(resident))
        else:
            faults += 1
            if len(resident) < frames:
                resident.append(page)
            else:
                out = victim(tick)
                resident[resident.index(out)] = page
                load_order.remove(out)
            load_order.append(page)
            log.emit(tick, "page_fault", page=page, frames=list(resident))
        last_used[page] = tick
        referenced[page] = True

    n = len(references)
    metrics = {"page_faults": float(faults), "hit_ratio": (n - faults) / max(1, n)}
    return SimulationResult("vm", algorithm, metrics, log.events, {"final_frames": resident})
