"""Upper bounds on workload size, so one request cannot tie up a shared server."""
from __future__ import annotations

import math
from typing import Any

MAX_ITEMS = 5_000          # values in one workload, however nested
MAX_LIST = 2_000           # entries in any one list or object
MAX_NUMBER = 1 << 24       # the largest heap arena
MAX_CPU_TICKS = 20_000     # sum of all bursts: round robin logs an event per time slice
MAX_STEPS_PRODUCT = 5_000  # philosophers x rounds, workers x increments
MAX_PROCESSES = 500        # processes or graph nodes


def check(module: str, params: dict[str, Any]) -> None:
    seen, stack = 0, [params]
    while stack:
        value = stack.pop()
        seen += 1
        if seen > MAX_ITEMS:
            raise ValueError(f"workload is too large (over {MAX_ITEMS} values)")
        if isinstance(value, (dict, list)):
            if len(value) > MAX_LIST:
                raise ValueError(f"a list may hold at most {MAX_LIST} entries")
            stack.extend(value.values() if isinstance(value, dict) else value)
        elif isinstance(value, (int, float)):
            if not math.isfinite(value) or abs(value) > MAX_NUMBER:
                raise ValueError(f"numbers must be at most {MAX_NUMBER}")
        elif isinstance(value, str) and len(value) > 100:
            raise ValueError("text values are limited to 100 characters")

    try:
        if module == "cpu":
            processes = params.get("processes", [])
            if len(processes) > MAX_PROCESSES or sum(int(p["burst"]) for p in processes) > MAX_CPU_TICKS:
                raise ValueError(f"at most {MAX_PROCESSES} processes and {MAX_CPU_TICKS} total burst ticks")
        if module == "deadlock" and len(params.get("graph", {})) > MAX_PROCESSES:
            raise ValueError(f"at most {MAX_PROCESSES} graph nodes")
        for a, b in (("philosophers", "rounds"), ("workers", "increments")):
            if a in params and b in params and int(params[a]) * int(params[b]) > MAX_STEPS_PRODUCT:
                raise ValueError(f"{a} x {b} must be at most {MAX_STEPS_PRODUCT}")
    except (KeyError, TypeError, OverflowError) as error:
        raise ValueError(f"invalid parameters: {error}") from None
