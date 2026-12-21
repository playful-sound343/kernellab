import random

import pytest

from kernellab import kernel, native
from kernellab.memory import page_replace

pytestmark = pytest.mark.skipif(not native.binary(), reason="C++ core not built (Linux only)")


@pytest.mark.parametrize("policy", ["fifo", "clock"])
def test_real_page_faults_match_the_simulator(policy):
    """Two independent implementations: hardware faults in C++ against the Python model."""
    rng = random.Random(7)
    for _ in range(25):
        references = [rng.randrange(8) for _ in range(rng.randint(1, 60))]
        frames = rng.randint(1, 5)
        writes = [i for i in range(len(references)) if rng.random() < 0.3]
        real = kernel.run("real_vm", policy, {"frames": frames, "references": references, "writes": writes})
        model = page_replace(references, frames, policy)
        assert real.metrics["page_faults"] == model.metrics["page_faults"], (references, frames)
        assert real.details["data_intact"]


def test_heap_reports_real_blocks():
    result = kernel.run("real_heap", "best_fit", {"arena": 4096, "operations": ["a100", "a200", "f0"]})
    assert [b["used"] for b in result.details["blocks"]] == [False, True, False]


def test_default_workload_separates_the_fit_policies():
    failures = {fit: kernel.run("real_heap", fit, kernel.DEFAULT_PARAMS["real_heap"][fit]).metrics["failure_rate"]
                for fit in ("first_fit", "best_fit", "worst_fit")}
    assert failures["first_fit"] == failures["best_fit"] == 0 < failures["worst_fit"]


@pytest.mark.parametrize("params", [
    {"arena": 4096, "operations": ["f0"]},
    {"arena": 4096, "operations": ["a1; rm -rf /"]},
    {"arena": 4096, "operations": ["a10", "f0", "f0", "f9"]},
    {"arena": 10**12, "operations": ["a1"]},
])
def test_bad_heap_input_is_rejected(params):
    with pytest.raises(ValueError):
        kernel.run("real_heap", "first_fit", params)
