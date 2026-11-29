import pytest

from kernellab.memory import allocate, buddy_allocate, page_replace


def test_fit_placement():
    blocks, requests = [100, 500, 200], [120]
    assert allocate(blocks, requests, "first_fit").details["placements"][0]["start"] == 100
    assert allocate(blocks, requests, "best_fit").details["placements"][0]["start"] == 600
    assert allocate(blocks, requests, "worst_fit").details["placements"][0]["start"] == 100


def test_textbook_example_best_fit_places_everything():
    # Silberschatz: holes 100/500/200/300/600, requests 212/417/112/426.
    blocks, requests = [100, 500, 200, 300, 600], [212, 417, 112, 426]
    assert allocate(blocks, requests, "best_fit").metrics["failure_rate"] == 0
    assert allocate(blocks, requests, "first_fit").metrics["failure_rate"] == 0.25
    assert allocate(blocks, requests, "worst_fit").metrics["failure_rate"] == 0.25


def test_failure_and_fragmentation():
    result = allocate([32], [16, 20], "first_fit")
    assert result.metrics["failure_rate"] == 0.5
    assert result.events[-1].event_type == "allocation_failed"
    split = allocate([10, 10], [5], "first_fit")  # free: 5 + 10 -> largest 10 of 15
    assert split.metrics["external_fragmentation"] == pytest.approx(1 - 10 / 15)


@pytest.mark.parametrize("blocks,requests", [([10, -5], [1]), ([10], [0]), ([10], [-3])])
def test_rejects_non_positive_sizes(blocks, requests):
    with pytest.raises(ValueError):
        allocate(blocks, requests, "first_fit")


def test_buddy_rounds_up_and_tracks_internal_fragmentation():
    result = buddy_allocate(32, [5, 8])
    assert [p["block_size"] for p in result.details["placements"]] == [8, 8]
    assert result.metrics["internal_fragmentation"] == 3
    assert buddy_allocate(16, [9, 9]).metrics["failure_rate"] == 0.5
    with pytest.raises(ValueError):
        buddy_allocate(24, [1])


def test_fifo_belady_anomaly():
    refs = [1, 2, 3, 4, 1, 2, 5, 1, 2, 3, 4, 5]
    assert page_replace(refs, 3, "fifo").metrics["page_faults"] == 9
    assert page_replace(refs, 4, "fifo").metrics["page_faults"] == 10


def test_textbook_reference_string():
    # Silberschatz reference string with 3 frames: FIFO 15, LRU 12, OPT 9 faults.
    refs = [7, 0, 1, 2, 0, 3, 0, 4, 2, 3, 0, 3, 2, 1, 2, 0, 1, 7, 0, 1]
    faults = {alg: page_replace(refs, 3, alg).metrics["page_faults"] for alg in ("fifo", "lru", "optimal", "clock")}
    assert faults["fifo"] == 15 and faults["lru"] == 12 and faults["optimal"] == 9
    assert faults["optimal"] <= faults["clock"] <= faults["fifo"]


def test_page_replacement_validation():
    with pytest.raises(ValueError):
        page_replace([1], 0, "lru")
    with pytest.raises(ValueError):
        page_replace([1], 1, "random")
