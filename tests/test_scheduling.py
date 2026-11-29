import pytest

from kernellab.models import Process
from kernellab.scheduling import SCHEDULERS, fcfs, priority, round_robin, sjf, srtf


def workload():
    return [Process("P1", 0, 5), Process("P2", 1, 3), Process("P3", 2, 1)]


def finishes(result):
    return {row["pid"]: row["finish"] for row in result.details["processes"]}


def test_fcfs_hand_computed():
    result = fcfs(workload())
    assert finishes(result) == {"P1": 5, "P2": 8, "P3": 9}
    assert result.metrics["avg_waiting_time"] == pytest.approx((0 + 4 + 6) / 3)


def test_sjf_runs_shortest_ready_job_next():
    # P1 runs to 5 (non-preemptive); then P3 (burst 1) beats P2 (burst 3).
    assert finishes(sjf(workload())) == {"P1": 5, "P3": 6, "P2": 9}


def test_srtf_preempts_on_shorter_arrival():
    # t=1: P2 (3) preempts P1 (4 left); t=2: P3 (1) preempts P2 (2 left); then P2, then P1.
    result = srtf(workload())
    assert finishes(result) == {"P3": 3, "P2": 5, "P1": 9}
    assert result.metrics["avg_waiting_time"] == pytest.approx((4 + 1 + 0) / 3)


def test_round_robin_queue_order():
    # q=2: P1 0-2, P2 2-4, P3 4-5, P1 5-7, P2 7-8, P1 8-9
    result = round_robin(workload(), quantum=2)
    assert finishes(result) == {"P3": 5, "P2": 8, "P1": 9}
    assert result.metrics["avg_response_time"] == pytest.approx((0 + 1 + 2) / 3)


def test_priority_lower_number_wins():
    procs = [Process("A", 0, 2, priority=1), Process("B", 1, 2, priority=3), Process("C", 1, 2, priority=0)]
    assert finishes(priority(procs)) == {"A": 2, "C": 4, "B": 6}


def test_idle_gap_is_skipped():
    result = fcfs([Process("A", 0, 1), Process("B", 10, 2)])
    assert finishes(result) == {"A": 1, "B": 12}
    assert result.metrics["makespan"] == 12


@pytest.mark.parametrize("name", sorted(SCHEDULERS))
def test_every_scheduler_completes_all_work(name):
    procs = [Process(f"P{i}", i % 4, 1 + (i * 7) % 9, i % 3) for i in range(12)]
    result = SCHEDULERS[name](procs, 3)
    rows = result.details["processes"]
    assert len(rows) == 12
    assert all(r["turnaround"] >= p.burst for r, p in zip(rows, sorted(procs, key=lambda p: (p.arrival, p.pid))))
    assert result.metrics["makespan"] == sum(p.burst for p in procs)  # no idle time in this workload


def test_validation():
    with pytest.raises(ValueError):
        fcfs([])
    with pytest.raises(ValueError):
        round_robin(workload(), quantum=0)
    with pytest.raises(ValueError):
        Process("X", 0, 0)
    with pytest.raises(ValueError):
        fcfs([Process("A", 0, 1), Process("A", 1, 1)])
