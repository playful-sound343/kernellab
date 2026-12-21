# KernelLab

[![tests](https://github.com/playful-sound343/kernellab/actions/workflows/tests.yml/badge.svg)](https://github.com/playful-sound343/kernellab/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

KernelLab has two parts:

- **A Windows process report.** A small C++ collector records the machine, and the browser flags processes whose memory keeps growing, that use a lot of CPU or that page-fault heavily. The file is read in the browser and not uploaded.
- **An algorithm lab.** CPU scheduling, memory allocation, page replacement, deadlock and synchronization, plus a heap and a pager in C++ running on real memory. Every run is stored in SQLite, so you can rank algorithms on the same workload.

**Live:** <https://kernellab-m6ep.onrender.com> (free hosting, so the first visit after a quiet spell is slow).

## Process report

1. Download `winproc.exe` from [Releases](https://github.com/playful-sound343/kernellab/releases/latest). It is not code-signed, so Windows may warn before running it.
2. Run `.\winproc.exe --record 60 --every 5 --out report.json`.
3. Open the file on the `/processes` page of any KernelLab server.

| Finding | Rule |
| --- | --- |
| Memory keeps growing | private bytes up at least 20 MB, not falling in 80% of steps (needs 5 samples over 30 s) |
| Thread count growing | at least 20 more threads over the same kind of recording |
| High CPU use | 20% of all cores or more on average |
| Heavy page faulting | 5,000 faults per second or more on average |
| Low memory | under 10% of physical memory available |

These are screening rules over a short window. A finding says where to look, not that there is a bug.

## Hosting

`render.yaml` deploys the Docker image with `KERNELLAB_PUBLIC=1`, which disables the process snapshot endpoints, limits request size and keeps only the latest 500 runs. There is no sign-in or rate limiting, and run history is shared by all visitors.

![KernelLab architecture](docs/architecture.svg)

## Real memory management (C++)

[`native/`](native) is a C++17 core that works on memory taken straight from the Linux kernel, not on lists of numbers.

- **Heap** (`heap.hpp`): an allocator over an `mmap` arena with boundary tags, a free list, splitting, coalescing, first, best and worst fit, a mutex for thread safety, and `madvise` to give free pages back.
- **Buddy allocator** (`buddy.hpp`): power-of-two blocks that split and merge with their buddies.
- **Demand pager** (`pager.hpp`): pages start with no access. Each touch raises a real page fault, and the `SIGSEGV` handler loads the page, evicts another by FIFO or Clock, writes dirty pages to swap and releases physical memory.

In the dashboard these are the **Real paging** and **Real heap** modules. They need Linux, so on Windows or macOS use Docker.

How it is checked:
- CI builds it with AddressSanitizer and UBSan and runs a four-thread allocate/free stress test that verifies every byte.
- The pager's hardware fault counts must equal the Python simulator's on random reference strings.

Allocator speed, 200,000 mixed allocate/free operations, one run in Docker on a laptop:

| Allocator | Operations per second |
| --- | ---: |
| glibc `malloc` | 19.8 million |
| Buddy | 13.5 million |
| Heap, best fit | 2.3 million |
| Heap, first fit | 1.9 million |
| Heap, worst fit | 1.1 million |

The heap is much slower than `malloc`: it searches one free list, and `release` walks the arena so that bad pointers and double frees are rejected. It is built to be inspected, not to replace `malloc`. The pager has no LRU, because page protection cannot see every access without faulting on each one.

```bash
docker run --rm -v "$PWD/native:/src:ro" gcc:13 sh -c "apt-get update && apt-get install -y cmake && sh /src/build_and_test.sh"
```

## Real Windows processes (C++)

[`native/windows/winproc.cpp`](native/windows/winproc.cpp) reads the processes running on a Windows machine through the Win32 API (Toolhelp, `GetProcessTimes`, `GetProcessMemoryInfo`). For each one it records working set, private bytes, page faults and threads, and it samples twice to get CPU use and page faults per second. It reads names and counters only, never command lines or process memory. Protected system processes are listed without counters.

A Linux container cannot see the Windows host, so run KernelLab directly on Windows to use **Capture now** on the dashboard:

```powershell
powershell -ExecutionPolicy Bypass -File native\windows\build.ps1   # needs Docker, for the compiler only
$env:WINPROC_BIN = "$PWD\native\windows\winproc.exe"
pip install -e .
uvicorn kernellab.api:app
```

Snapshots are stored in the local SQLite database and list what is running on your machine, so keep the server on localhost.

## Algorithms

| Module | Algorithms | Metrics (better ↓ lower / ↑ higher) |
| --- | --- | --- |
| `cpu` | FCFS, SJF, SRTF, Round Robin, Priority | avg waiting ↓, turnaround ↓, response ↓, makespan ↓, throughput ↑ |
| `memory` | First Fit, Best Fit, Worst Fit, Buddy | utilization ↑, failure rate ↓, external ↓ and internal ↓ fragmentation |
| `vm` | FIFO, LRU, Clock, Optimal | page faults ↓, hit ratio ↑ |
| `deadlock` | Wait-for graph (DFS cycle detection), Banker's algorithm | deadlocked, safe ↑, safe sequence |
| `sync` | Bounded buffer, dining philosophers (naive vs ordered forks), shared counter (unlocked vs locked) | blocked operations, deadlocks ↓, lost updates ↓ |

Each run returns its metrics, a tick-by-tick event trace and algorithm-specific details: per-process timings, placements, final frames, the safe sequence, or the deadlock state.

The synchronization labs are step simulations, not real threads, so they give the same result every run:
- Dining philosophers: with *naive* forks, everyone picks up their left fork and the run deadlocks on tick 2. The trace shows who holds what. With *ordered* forks the circular wait is broken and every philosopher eats.
- Shared counter: each increment is LOAD → ADD → STORE under a round-robin scheduler. Without a lock, a time slice that splits that sequence loses updates (2 workers × 3 increments with quantum 1 → 3 lost). With a lock, none are lost.

## Quick start

**Docker**

```bash
docker compose up --build
```

Open http://localhost:8000. Runs are kept in a named volume, so they survive restarts.

**Local** (Python 3.11+)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
uvicorn kernellab.api:app --reload
```

In the dashboard, pick a module and algorithm, edit the workload JSON and press **Run**. **Run all & compare** runs every algorithm in the module on the same workload and ranks them by the metric you choose.

## API

Interactive docs: http://localhost:8000/docs

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/run` | Run `{module, algorithm, params}`; stores the run and returns metrics, events, `run_id`, `workload_id` |
| `GET` | `/algorithms` | Modules, algorithms and a default workload for each |
| `GET` | `/compare?module=&metric=[&workload_id=]` | Rank algorithms on one workload (default: the module's most recent) |
| `GET` | `/stats[?module=]` | Average of every metric per algorithm across all runs, ranked |
| `GET` | `/history[?module=&algorithm=&limit=]` | Stored runs, newest first |
| `GET` | `/runs/{id}/events` | Event trace of a run |
| `GET` · `POST` | `/snapshots` · `/snapshots/import` · `/snapshots/capture` | List, import or capture process snapshots |
| `GET` | `/health` | Liveness and database check |

```bash
curl -X POST localhost:8000/run -H "Content-Type: application/json" --data @examples/cpu_round_robin.json
curl "localhost:8000/compare?module=cpu&metric=avg_waiting_time"
```

Ready-to-send request bodies are in [`examples/`](examples). Invalid input (unknown algorithm, missing or negative parameters) returns `422` with a message and is not stored.

To keep comparisons fair:
- Runs with identical `(module, params)` share one `workload_id`, enforced by a unique index.
- `/compare` ranks each algorithm's latest run on a single workload.
- Ranking follows each metric's direction, so the highest utilization or hit ratio ranks first and the lowest waiting time does too.
- Ties share a rank.

## Results on a real host workload

[`examples/host_workload.json`](examples/host_workload.json) was derived from 449 processes captured on a Windows machine by [`scripts/capture_windows_snapshot.ps1`](scripts/capture_windows_snapshot.ps1):
- CPU bursts are a log scale of each process's CPU time.
- Memory requests are its working set in 16 MiB units.

Reproduce the tables with:

```bash
python -m kernellab.benchmark examples/host_workload.json
```

| CPU (quantum 4) | Avg waiting | Avg response |
| --- | ---: | ---: |
| FCFS | 3356.3 | 3356.3 |
| SJF | **1035.5** | 1035.5 |
| SRTF | **1035.5** | 1035.5 |
| Round Robin | 2092.4 | **554.9** |
| Priority | 3145.5 | 3145.5 |

| Memory (449 requests, 12 holes) | Utilization | External fragmentation |
| --- | ---: | ---: |
| First Fit | 47.5% | **58.8%** |
| Best Fit | 47.5% | **58.8%** |
| Worst Fit | 47.5% | 88.7% |

SJF and SRTF cut average waiting time by 69% compared with FCFS; Round Robin gives the best response time. On this workload First Fit and Best Fit leave the same free space, and Worst Fit breaks it into many more pieces.

The process data is real. The burst lengths and hole layout are explicit normalisations, not claims about how Windows schedules or allocates memory.

## Database

```text
workloads (id, seed, kind, params_json, created_at)     unique (kind, params_json)
    1 ── * runs (id, workload_id, module, algorithm, created_at)
               1 ── * metrics (run_id, metric_name, value)   unique (run_id, metric_name)
               1 ── * events  (run_id, tick, event_type, payload_json)
snapshots (id, taken_at, source, process_json)
```

The comparison and statistics endpoints are plain SQL with window functions (`RANK() OVER`). History reads each run's metrics with `json_group_object` in a single query. [`sql/analytics.sql`](sql/analytics.sql) has more examples to run against `data/kernellab.db`: best algorithm per workload, gap to best, event volume, and `EXPLAIN QUERY PLAN`.

## Capturing a Windows host

Inside Docker the app sees only its own container's processes. To use real host processes, run the script on Windows and import the result:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\capture_windows_snapshot.ps1 -OutputDirectory .\work
Invoke-RestMethod -Uri http://localhost:8000/snapshots/import -Method Post `
  -ContentType "application/json" -Body (Get-Content .\work\windows-snapshot.json -Raw)
```

The script writes two files to `work/`, which git ignores:
- `windows-snapshot.json`: PID, name, CPU time and RSS for each process.
- `windows-derived-workloads.json`: CPU and memory workloads in the same format as `examples/host_workload.json`.

## Tests

```bash
pytest -q
```

The Python tests cover:
- Hand-computed and textbook cases: FCFS, SJF, SRTF and Round Robin timelines; Silberschatz's allocation and page-reference examples (FIFO 15 / LRU 12 / OPT 9 faults); Belady's anomaly; Banker's safe and unsafe states.
- Synchronization: the deadlocking and deadlock-free philosophers, and lost updates with and without a lock.
- API and storage: input validation, direction-aware ranking, and upgrading a database created by version 1.0.

CI runs the tests on Python 3.11 to 3.13, reruns the benchmark, and builds and smoke-tests the Docker image.

## Project layout

```text
kernellab/
  api.py              FastAPI routes
  kernel.py           (module, algorithm) registry, parameter validation, default workloads
  scheduling.py       CPU schedulers
  memory.py           contiguous and buddy allocation, page replacement
  deadlock.py         wait-for graph and Banker's algorithm
  synchronization.py  bounded buffer, dining philosophers, counter race
  database.py         SQLite schema and queries
  probes.py           psutil process snapshot
  benchmark.py        CPU and memory comparison on a workload file
  static/             dashboard (HTML, CSS, JS; no external dependencies)
  native.py           runs the C++ core
native/               heap, buddy allocator and demand pager in C++
examples/             request bodies and the host-derived workload
scripts/              Windows host capture
sql/                  analytics queries
tests/
```

## Scope

KernelLab is an educational project: apart from the C++ core, it simulates. Metrics are deterministic for a given workload, so trade-offs between algorithms are visible and repeatable. File systems, disk scheduling, IPC and real kernel scheduling are out of scope.

## License

[MIT](LICENSE)
