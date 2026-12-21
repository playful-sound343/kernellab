"""Process snapshots. With WINPROC_BIN set (native/windows) the C++ collector reads the Windows host.
Otherwise psutil is used, which inside Docker sees only the container."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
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


def winproc_snapshot(path: str) -> dict[str, Any]:
    try:
        done = subprocess.run([path], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"winproc could not run: {error}") from None
    if done.returncode != 0:
        raise ValueError(done.stderr.strip() or f"winproc failed with exit code {done.returncode}")
    return json.loads(done.stdout)


def snapshot(source: str = "psutil") -> dict[str, Any]:
    path = os.getenv("WINPROC_BIN") or shutil.which("winproc")
    if path:
        return winproc_snapshot(path)
    return {"taken_at": datetime.now(timezone.utc).isoformat(), "source": source, "processes": capture_processes()}
