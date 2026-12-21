import json

import pytest
from fastapi.testclient import TestClient

from kernellab.api import create_app
from kernellab.database import RunStore
from kernellab.models import SimulationResult


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "public.db", public=True)) as c:
        yield c


def test_public_server_refuses_process_data(client):
    assert client.get("/config").json() == {"public": True}
    assert client.get("/processes").status_code == 200
    for path in ("/snapshots", "/snapshots/latest"):
        assert client.get(path).status_code == 404
    assert client.post("/snapshots/capture", content=b"{}").status_code == 404
    body = {"taken_at": "x", "source": "y", "processes": []}
    assert client.post("/snapshots/import", json=body).status_code == 404


@pytest.mark.parametrize("module,algorithm,params", [
    ("cpu", "round_robin", {"quantum": 1, "processes": [{"pid": "P", "arrival": 0, "burst": 10**9}]}),
    ("sync", "dining_ordered", {"philosophers": 5000, "rounds": 5000}),
    ("sync", "counter_locked", {"workers": "99999", "increments": 9, "quantum": 1}),
    ("vm", "optimal", {"frames": 3, "references": list(range(3000))}),
    ("memory", "first_fit", {"blocks": [float("inf")], "requests": [1]}),
])
def test_oversized_workloads_are_refused(client, module, algorithm, params):
    body = json.dumps({"module": module, "algorithm": algorithm, "params": params})
    r = client.post("/run", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422, r.text


def test_large_body_is_refused(client):
    assert client.post("/run", content=b"x" * 200_000).status_code == 413


def test_old_runs_are_pruned(tmp_path):
    store = RunStore(tmp_path / "p.db", max_runs=3)
    for i in range(6):
        store.save("cpu", {"x": i}, SimulationResult("cpu", "fcfs", {"m": 1.0}))
    assert [r["id"] for r in store.history()] == [6, 5, 4]
