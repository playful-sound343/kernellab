import pytest

from kernellab.deadlock import bankers, find_cycle, wait_for
from kernellab.synchronization import counter_race, dining_philosophers, producer_consumer

SILBERSCHATZ = dict(available=[3, 3, 2],
                    maximum=[[7, 5, 3], [3, 2, 2], [9, 0, 2], [2, 2, 2], [4, 3, 3]],
                    allocation=[[0, 1, 0], [2, 0, 0], [3, 0, 2], [2, 1, 1], [0, 0, 2]])


def test_wait_for_cycle():
    assert find_cycle({"P1": ["P2"], "P2": ["P1"]}) == ["P1", "P2", "P1"]
    assert find_cycle({"P1": ["P2"], "P2": ["P3"], "P3": []}) is None
    assert wait_for({"A": ["B"], "B": ["C"], "C": ["A"]}).metrics["deadlocked"] == 1


def test_bankers_safe_sequence():
    result = bankers(**SILBERSCHATZ)
    assert result.metrics["safe"] == 1
    assert result.details["safe_sequence"] == [1, 3, 4, 0, 2]


def test_bankers_unsafe_state():
    result = bankers([0, 0], [[2, 2], [2, 2]], [[1, 1], [1, 1]])
    assert result.metrics == {"safe": 0.0, "safe_processes": 0.0}
    assert result.details["unfinished"] == [0, 1]


def test_bankers_validation():
    with pytest.raises(ValueError):
        bankers([1], [[1]], [[2]])  # allocation > maximum
    with pytest.raises(ValueError):
        bankers([1, 1], [[1]], [[1]])


def test_producer_consumer_blocks():
    result = producer_consumer(1, ["consume", "produce", "produce", "consume"])
    assert result.metrics == {"blocked_operations": 2.0, "final_buffer_size": 0.0}
    with pytest.raises(ValueError):
        producer_consumer(1, ["produce", "steal"])


def test_naive_dining_philosophers_deadlock():
    result = dining_philosophers(philosophers=5, rounds=3, ordered=False)
    assert result.metrics["deadlocks"] == 1 and result.metrics["total_meals"] == 0
    assert result.events[-1].payload["holding"] == {p: [p] for p in range(5)}  # everyone holds their left fork


def test_ordered_dining_philosophers_finish():
    result = dining_philosophers(philosophers=5, rounds=3, ordered=True)
    assert result.metrics["deadlocks"] == 0
    assert result.details["meals"] == [3] * 5


def test_unlocked_counter_loses_updates_when_slices_split_the_critical_section():
    assert counter_race(workers=2, increments=3, quantum=1, locked=False).metrics["lost_updates"] == 3
    # A slice of 3 covers LOAD-ADD-STORE exactly, so this interleaving happens to be safe.
    assert counter_race(workers=2, increments=3, quantum=3, locked=False).metrics["lost_updates"] == 0


@pytest.mark.parametrize("quantum", [1, 2, 3, 5])
def test_locked_counter_never_loses_updates(quantum):
    m = counter_race(workers=4, increments=50, quantum=quantum, locked=True).metrics
    assert m["final_count"] == m["expected_count"] == 200


def test_sync_validation():
    with pytest.raises(ValueError):
        dining_philosophers(philosophers=1)
    with pytest.raises(ValueError):
        counter_race(workers=0)
