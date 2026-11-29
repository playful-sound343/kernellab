"""Run every CPU and memory algorithm on a workload file and print a comparison table.

    python -m kernellab.benchmark examples/host_workload.json
"""
from __future__ import annotations

import json
import sys

from . import kernel


def main(path: str) -> None:
    with open(path, encoding="utf-8-sig") as f:
        workload = json.load(f)
    cpu = {"processes": workload["cpu"]["processes"], "quantum": workload["cpu"].get("quantum", 2)}
    memory = {"blocks": workload["memory"]["blocks"], "requests": workload["memory"]["requests"]}

    print(f"CPU: {len(cpu['processes'])} processes, quantum {cpu['quantum']}")
    print(f"{'algorithm':<12} {'avg wait':>10} {'avg turnaround':>15} {'avg response':>13}")
    for name in ("fcfs", "sjf", "srtf", "round_robin", "priority"):
        m = kernel.run("cpu", name, cpu).metrics
        print(f"{name:<12} {m['avg_waiting_time']:>10.2f} {m['avg_turnaround_time']:>15.2f} {m['avg_response_time']:>13.2f}")

    print(f"\nMemory: {len(memory['requests'])} requests into {len(memory['blocks'])} holes")
    print(f"{'algorithm':<12} {'utilization':>12} {'failure rate':>13} {'ext. fragmentation':>19}")
    for name in ("first_fit", "best_fit", "worst_fit"):
        m = kernel.run("memory", name, memory).metrics
        print(f"{name:<12} {m['utilization']:>12.1%} {m['failure_rate']:>13.1%} {m['external_fragmentation']:>19.1%}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "examples/host_workload.json")
