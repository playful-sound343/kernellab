import os
import sqlite3

import pytest
from fastapi.testclient import TestClient

from kernellab import kernel
from kernellab.api import create_app
from kernellab.database import RunStore
from kernellab.models import SimulationResult

CPU = {"quantum": 2, "processes": [{"pid": "P1", "arrival": 0, "burst": 5}, {"pid": "P2", "arrival": 1, "burst": 2}]}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "api.db")) as c:
        yield c


def run(client, module, algorithm, params):
    r = client.post("/run", json={"module": module, "algorithm": algorithm, "params": params})
    assert r.status_code == 200, r.text
    return r.json()


def test_health_and_catalog(client):
    assert client.get("/health").json() == {"status": "ok"}
    catalog = {m["module"]: m for m in client.get("/algorithms").json()}
    assert {"cpu", "memory", "vm", "deadlock", "sync"} <= set(catalog)
    assert {a["name"] for a in catalog["sync"]["algorithms"]} >= {"dining_naive", "dining_ordered", "counter_locked"}


def test_every_default_workload_runs(client):
    for module in kernel.catalog():
        for alg in module["algorithms"]:
            body = run(client, module["module"], alg["name"], alg["default_params"])
            assert body["metrics"] and body["algorithm"] == alg["name"]


def test_same_params_share_a_workload_and_compare_ranks_by_direction(client):
    a = run(client, "cpu", "fcfs", CPU)
    b = run(client, "cpu", "srtf", CPU)
    c = run(client, "cpu", "fcfs", CPU)  # repeat: compare uses the latest run per algorithm
    assert a["workload_id"] == b["workload_id"] == c["workload_id"]

    waits = client.get("/compare", params={"module": "cpu", "metric": "avg_waiting_time"}).json()
    assert [(r["algorithm"], r["rank"]) for r in waits] == [("srtf", 1), ("fcfs", 2)]
    assert waits[0]["better"] == "lower" and {r["algorithm"]: r["runs"] for r in waits}["fcfs"] == 2

    throughput = client.get("/compare", params={"module": "cpu", "metric": "throughput"}).json()
    assert {r["rank"] for r in throughput} == {1}  # same makespan -> tie
    assert throughput[0]["better"] == "higher"


def test_higher_is_better_metrics_rank_highest_first(client):
    params = {"blocks": [100, 500, 200, 300, 600], "requests": [212, 417, 112, 426]}
    for alg in ("first_fit", "best_fit", "worst_fit"):
        run(client, "memory", alg, params)
    ranked = client.get("/compare", params={"module": "memory", "metric": "utilization"}).json()
    assert ranked[0]["algorithm"] == "best_fit" and ranked[0]["rank"] == 1
    assert ranked[0]["value"] > ranked[-1]["value"]

    stats = [s for s in client.get("/stats", params={"module": "memory"}).json() if s["metric_name"] == "utilization"]
    assert stats[0]["algorithm"] == "best_fit" and stats[0]["rank"] == 1 and stats[0]["better"] == "higher"


def test_compare_defaults_to_latest_workload(client):
    run(client, "vm", "fifo", {"frames": 3, "references": [1, 2, 3, 1]})
    latest = run(client, "vm", "lru", {"frames": 2, "references": [1, 2, 3, 1]})
    rows = client.get("/compare", params={"module": "vm", "metric": "page_faults"}).json()
    assert [r["workload_id"] for r in rows] == [latest["workload_id"]]
    assert client.get("/compare", params={"module": "deadlock", "metric": "safe"}).json() == []


def test_history_and_events(client):
    first = run(client, "sync", "dining_naive", {"philosophers": 3, "rounds": 1})
    run(client, "cpu", "fcfs", CPU)
    history = client.get("/history", params={"module": "sync"}).json()
    assert [h["id"] for h in history] == [first["run_id"]]
    assert history[0]["metrics"]["deadlocks"] == 1
    events = client.get(f"/runs/{first['run_id']}/events").json()
    assert events[-1]["event_type"] == "deadlock"


@pytest.mark.parametrize("body,fragment", [
    ({"module": "gpu", "algorithm": "x", "params": {}}, "unknown module"),
    ({"module": "deadlock", "algorithm": "ostrich", "params": {}}, "unknown deadlock algorithm"),
    ({"module": "cpu", "algorithm": "fcfs", "params": {}}, "missing parameter: processes"),
    ({"module": "cpu", "algorithm": "fcfs", "params": {"processes": [{"pid": "A", "arrival": 0}]}}, "invalid parameters"),
    ({"module": "memory", "algorithm": "first_fit", "params": {"blocks": [10], "requests": [-1]}}, "positive"),
])
def test_invalid_runs_are_422_and_not_stored(client, body, fragment):
    r = client.post("/run", json=body)
    assert r.status_code == 422 and fragment in r.json()["detail"]
    assert client.get("/history").json() == []


def test_snapshot_import_and_list(client):
    r = client.post("/snapshots/import", json={"taken_at": "2026-11-21T00:00:00+00:00", "source": "WindowsProbe",
                                               "processes": [{"pid": "1", "name": "Browser", "rss_bytes": 100}]})
    assert r.status_code == 200 and r.json()["process_count"] == 1
    assert client.post("/snapshots/import", json={"taken_at": "x", "source": "y",
                                                  "processes": [{"pid": 1, "rss_bytes": -5}]}).status_code == 422
    assert client.get("/snapshots").json()[0]["process_count"] == 1


def test_latest_snapshot_keeps_process_counters_largest_first(client):
    assert client.get("/snapshots/latest").json() is None
    body = {"taken_at": "2026-12-22T00:00:00+00:00", "source": "winproc (C++)",
            "processes": [{"pid": "1", "name": "small", "rss_bytes": 10},
                          {"pid": "2", "name": "big", "rss_bytes": 20, "page_faults_per_sec": 3.5, "threads": 4}]}
    client.post("/snapshots/import", json=body)
    latest = client.get("/snapshots/latest?top=1").json()
    assert latest["process_count"] == 2
    assert [p["name"] for p in latest["processes"]] == ["big"]
    assert latest["processes"][0]["page_faults_per_sec"] == 3.5


@pytest.mark.skipif(not os.getenv("WINPROC_BIN"), reason="winproc is built on Windows only")
def test_winproc_reads_this_test_process(client):
    assert client.post("/snapshots/capture").status_code == 200
    latest = client.get("/snapshots/latest?top=200").json()
    assert latest["source"] == "winproc (C++)"
    me = next((p for p in latest["processes"] if p["pid"] == str(os.getpid())), None)
    if me is None:  # not among the 200 largest
        from kernellab import probes
        me = next(p for p in probes.snapshot()["processes"] if p["pid"] == str(os.getpid()))
    assert me["accessible"] and me["rss_bytes"] > 0 and me["page_faults"] > 0 and me["threads"] >= 1


def test_capture_snapshot(client, monkeypatch):
    from kernellab import probes
    monkeypatch.delenv("WINPROC_BIN", raising=False)
    monkeypatch.setattr(probes.shutil, "which", lambda name: None)
    monkeypatch.setattr(probes, "capture_processes", lambda: [{"pid": "7", "name": "init", "cpu_seconds": 0.1, "rss_bytes": 64}])
    assert client.post("/snapshots/capture").json()["process_count"] == 1


def test_store_closes_connections_and_upgrades_old_schema(tmp_path):
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:  # schema as created by KernelLab 1.0
        conn.executescript("""
            CREATE TABLE workloads (id INTEGER PRIMARY KEY, seed INTEGER, kind TEXT NOT NULL, params_json TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE runs (id INTEGER PRIMARY KEY, workload_id INTEGER NOT NULL REFERENCES workloads(id), module TEXT NOT NULL, algorithm TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE metrics (id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id), metric_name TEXT NOT NULL, value REAL NOT NULL);
        """)
    conn.close()
    store = RunStore(db)
    ids = {store.save("cpu", {"x": 1}, SimulationResult("cpu", alg, {"avg_waiting_time": v}))[1]
           for alg, v in (("fcfs", 2.0), ("sjf", 1.0))}
    assert len(ids) == 1
    assert store.compare("cpu", "avg_waiting_time")[0]["algorithm"] == "sjf"
    db.unlink()  # fails on Windows if a connection were left open
