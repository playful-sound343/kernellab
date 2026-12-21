"""SQLite persistence: workloads, runs, metrics, event traces and host snapshots."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import HIGHER_IS_BETTER, SimulationResult, better_direction

SCHEMA = """
CREATE TABLE IF NOT EXISTS workloads (
    id          INTEGER PRIMARY KEY,
    seed        INTEGER,
    kind        TEXT NOT NULL,
    params_json TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY,
    workload_id INTEGER NOT NULL REFERENCES workloads(id),
    module      TEXT NOT NULL,
    algorithm   TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS metrics (
    id          INTEGER PRIMARY KEY,
    run_id      INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    metric_name TEXT NOT NULL,
    value       REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id           INTEGER PRIMARY KEY,
    run_id       INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    tick         INTEGER NOT NULL,
    event_type   TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots (
    id           INTEGER PRIMARY KEY,
    taken_at     TEXT NOT NULL,
    source       TEXT NOT NULL,
    process_json TEXT NOT NULL
);
-- Unique indexes (not table constraints) so databases created by older versions get them too.
CREATE UNIQUE INDEX IF NOT EXISTS uq_workloads_kind_params ON workloads(kind, params_json);
CREATE UNIQUE INDEX IF NOT EXISTS uq_metrics_run_name ON metrics(run_id, metric_name);
CREATE INDEX IF NOT EXISTS idx_runs_workload_module ON runs(workload_id, module);
CREATE INDEX IF NOT EXISTS idx_runs_module_id ON runs(module, id);
CREATE INDEX IF NOT EXISTS idx_metrics_name ON metrics(metric_name, run_id);
CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id, tick);
"""

# Sort key that puts the better value first for any metric, used inside window functions.
_HIGHER = ", ".join(f"'{m}'" for m in sorted(HIGHER_IS_BETTER))
_BEST_FIRST = f"CASE WHEN {{metric}} IN ({_HIGHER}) THEN -{{value}} ELSE {{value}} END"


class RunStore:
    def __init__(self, path: str | Path, max_runs: int | None = None) -> None:
        self.path = str(path)
        self.max_runs = max_runs
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:  # commit on success, roll back on error
                yield conn
        finally:
            conn.close()

    def ping(self) -> None:
        with self.connect() as conn:
            conn.execute("SELECT 1")

    def save(self, module: str, params: dict[str, Any], result: SimulationResult,
             seed: int | None = None) -> tuple[int, int]:
        """Store a run; identical (module, params) share a workload so algorithms can be compared."""
        now = datetime.now(timezone.utc).isoformat()
        params_json = json.dumps(params, sort_keys=True, separators=(",", ":"))
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO workloads(seed, kind, params_json, created_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(kind, params_json) DO NOTHING", (seed, module, params_json, now))
            workload_id = conn.execute("SELECT id FROM workloads WHERE kind = ? AND params_json = ?",
                                       (module, params_json)).fetchone()["id"]
            run_id = conn.execute(
                "INSERT INTO runs(workload_id, module, algorithm, created_at) VALUES (?, ?, ?, ?)",
                (workload_id, result.module, result.algorithm, now)).lastrowid
            conn.executemany("INSERT INTO metrics(run_id, metric_name, value) VALUES (?, ?, ?)",
                             [(run_id, k, float(v)) for k, v in result.metrics.items()])
            conn.executemany("INSERT INTO events(run_id, tick, event_type, payload_json) VALUES (?, ?, ?, ?)",
                             [(run_id, e.tick, e.event_type, json.dumps(e.payload)) for e in result.events])
            if self.max_runs:
                cutoff = int(run_id) - self.max_runs
                for table, column in (("events", "run_id"), ("metrics", "run_id"), ("runs", "id")):
                    conn.execute(f"DELETE FROM {table} WHERE {column} <= ?", (cutoff,))
                conn.execute("DELETE FROM workloads WHERE id NOT IN (SELECT workload_id FROM runs)")
            return int(run_id), int(workload_id)

    def history(self, module: str | None = None, algorithm: str | None = None,
                limit: int = 50) -> list[dict[str, Any]]:
        rows = self._query("""
            SELECT r.id, r.workload_id, r.module, r.algorithm, r.created_at,
                   (SELECT json_group_object(m.metric_name, m.value) FROM metrics m WHERE m.run_id = r.id) AS metrics
            FROM runs r
            WHERE (:module IS NULL OR r.module = :module) AND (:algorithm IS NULL OR r.algorithm = :algorithm)
            ORDER BY r.id DESC LIMIT :limit
        """, {"module": module, "algorithm": algorithm, "limit": limit})
        return [r | {"metrics": json.loads(r["metrics"])} for r in rows]

    def run_events(self, run_id: int) -> list[dict[str, Any]]:
        rows = self._query("SELECT tick, event_type, payload_json FROM events WHERE run_id = ? ORDER BY id", (run_id,))
        return [{"tick": r["tick"], "event_type": r["event_type"], "payload": json.loads(r["payload_json"])}
                for r in rows]

    def latest_workload(self, module: str) -> int | None:
        rows = self._query("SELECT workload_id FROM runs WHERE module = ? ORDER BY id DESC LIMIT 1", (module,))
        return rows[0]["workload_id"] if rows else None

    def compare(self, module: str, metric: str, workload_id: int | None = None) -> list[dict[str, Any]]:
        """Rank algorithms on one workload (default: the module's most recent) by their latest run."""
        workload_id = workload_id if workload_id is not None else self.latest_workload(module)
        if workload_id is None:
            return []
        order = "DESC" if metric in HIGHER_IS_BETTER else "ASC"
        rows = self._query(f"""
            WITH latest AS (
                SELECT algorithm, MAX(id) AS run_id, COUNT(*) AS runs
                FROM runs WHERE module = :module AND workload_id = :workload
                GROUP BY algorithm
            )
            SELECT l.run_id, :workload AS workload_id, l.algorithm, l.runs, m.value,
                   RANK() OVER (ORDER BY m.value {order}) AS rank
            FROM latest l JOIN metrics m ON m.run_id = l.run_id AND m.metric_name = :metric
            ORDER BY rank, l.algorithm
        """, {"module": module, "workload": workload_id, "metric": metric})
        return [r | {"better": better_direction(metric)} for r in rows]

    def stats(self, module: str | None = None) -> list[dict[str, Any]]:
        """Average of every metric per algorithm across all runs, ranked within module and metric."""
        best_first = _BEST_FIRST.format(metric="m.metric_name", value="AVG(m.value)")
        rows = self._query(f"""
            SELECT r.module, r.algorithm, m.metric_name, COUNT(*) AS runs,
                   COUNT(DISTINCT r.workload_id) AS workloads,
                   ROUND(AVG(m.value), 4) AS average_value,
                   RANK() OVER (PARTITION BY r.module, m.metric_name ORDER BY {best_first}) AS rank
            FROM runs r JOIN metrics m ON m.run_id = r.id
            WHERE :module IS NULL OR r.module = :module
            GROUP BY r.module, r.algorithm, m.metric_name
            ORDER BY r.module, m.metric_name, rank, r.algorithm
        """, {"module": module})
        return [r | {"better": better_direction(r["metric_name"])} for r in rows]

    def save_snapshot(self, taken_at: str, source: str, processes: list[dict[str, Any]]) -> int:
        with self.connect() as conn:
            return int(conn.execute("INSERT INTO snapshots(taken_at, source, process_json) VALUES (?, ?, ?)",
                                    (taken_at, source, json.dumps(processes))).lastrowid)

    def snapshots(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._query("""
            SELECT id, taken_at, source, json_array_length(process_json) AS process_count
            FROM snapshots ORDER BY id DESC LIMIT ?
        """, (limit,))

    def latest_snapshot(self, top: int = 20) -> dict[str, Any] | None:
        rows = self._query("SELECT id, taken_at, source, process_json FROM snapshots ORDER BY id DESC LIMIT 1")
        if not rows:
            return None
        row = rows[0]
        processes = json.loads(row.pop("process_json"))
        processes.sort(key=lambda p: p.get("rss_bytes", 0), reverse=True)
        return row | {"process_count": len(processes), "processes": processes[:top]}

    def _query(self, sql: str, params: Any = ()) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(sql, params)]
