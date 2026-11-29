"""Process snapshots. Inside Docker this sees only the container; use the PowerShell script for the host."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def capture_processes() -> list[dict[str, Any]]:
    import psutil

    processes = []
    for p in psutil.process_iter(["pid", "name", "cpu_times", "memory_info"]):
        cpu, mem = p.info["cpu_times"], p.info["memory_info"]
        processes.append({
            "pid": str(p.info["pid"]),
            "name": p.info["name"] or "",
            "cpu_seconds": round(cpu.user + cpu.system, 3) if cpu else 0.0,
            "rss_bytes": mem.rss if mem else 0,
        })
    return processes


def snapshot(source: str = "psutil") -> dict[str, Any]:
    return {"taken_at": datetime.now(timezone.utc).isoformat(), "source": source, "processes": capture_processes()}
