from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__, kernel, probes
from .database import RunStore

STATIC = Path(__file__).parent / "static"


class RunRequest(BaseModel):
    module: str = Field(examples=["cpu"])
    algorithm: str = Field(examples=["round_robin"])
    params: dict[str, Any] = Field(default_factory=dict)
    seed: int | None = None


class ProcessSample(BaseModel):
    pid: str | int
    name: str = ""
    cpu_seconds: float = Field(0, ge=0)
    rss_bytes: int = Field(0, ge=0)
    private_bytes: int = Field(0, ge=0)
    threads: int = Field(0, ge=0)
    cpu_percent: float = Field(0, ge=0)
    page_faults: int = Field(0, ge=0)
    page_faults_per_sec: float = Field(0, ge=0)
    accessible: bool = True


class SnapshotImport(BaseModel):
    taken_at: str
    source: str = Field(max_length=100)
    processes: list[ProcessSample] = Field(max_length=100_000)


def create_app(db_path: str | Path | None = None, public: bool | None = None) -> FastAPI:
    # Public mode is for a shared server: no process snapshots, and old runs are pruned.
    if public is None:
        public = os.getenv("KERNELLAB_PUBLIC", "").lower() in ("1", "true", "yes")
    store = RunStore(db_path or os.getenv("KERNELLAB_DB", "data/kernellab.db"), max_runs=500 if public else None)

    def local_only() -> None:
        if public:
            raise HTTPException(status_code=404, detail="process snapshots are disabled on the public server")

    local = [Depends(local_only)]
    app = FastAPI(title="KernelLab", version=__version__,
                  description="Run operating-system algorithms on a workload, store every run in SQLite, "
                              "and rank algorithms on the same workload.")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        length = request.headers.get("content-length", "")
        chunked = "transfer-encoding" in request.headers
        if public and request.method == "POST" and (chunked or (length.isdigit() and int(length) > 100_000)):
            return JSONResponse({"detail": "request body is limited to 100 KB"}, status_code=413)
        response = await call_next(request)
        # Revalidate pages and scripts, so a browser never pairs a new page with an old script.
        if request.url.path in ("/", "/processes", "/llms.txt") or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/processes", include_in_schema=False)
    def process_report() -> FileResponse:
        return FileResponse(STATIC / "processes.html")

    site = os.getenv("KERNELLAB_BASE_URL", "https://kernellab-m6ep.onrender.com").rstrip("/")

    ai_bots = ("GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-User", "Claude-SearchBot",
               "Google-Extended", "PerplexityBot", "Perplexity-User", "Applebot-Extended", "CCBot")

    @app.get("/robots.txt", include_in_schema=False)
    def robots() -> PlainTextResponse:
        # Stored runs and snapshots are noise for a crawler. The catalogue and the API description stay open,
        # since they are what an assistant needs to call the API.
        blocked = ("/run", "/runs/", "/history", "/compare", "/stats", "/snapshots", "/config")
        rules = ["Allow: /", *[f"Disallow: {path}" for path in blocked]]
        lines = ["User-agent: *", *rules, ""]
        for bot in ai_bots:
            lines += [f"User-agent: {bot}", *rules, ""]
        lines.append(f"Sitemap: {site}/sitemap.xml")
        return PlainTextResponse("\n".join(lines) + "\n")

    def describe(full: bool) -> str:
        mods = kernel.catalog()
        out = [
            "# KernelLab",
            "",
            "> Run operating-system algorithms (CPU scheduling, memory allocation, paging, deadlock, synchronization) "
            "on a workload and compare them. Some modules run C++ code on real memory. A separate page analyses a "
            "Windows process recording in the browser.",
            "",
            "No account or API key is needed. Every endpoint below returns JSON.",
            "",
            "## Pages",
            f"- [Algorithm lab]({site}/): the interactive dashboard (needs JavaScript)",
            f"- [Process report]({site}/processes): reads a winproc.exe recording in the browser, nothing is uploaded",
            f"- [Source code](https://github.com/playful-sound343/kernellab)",
            "",
            "## API",
            f"- [OpenAPI description]({site}/openapi.json): machine-readable, covers every endpoint",
            f"- [Interactive API docs]({site}/docs)",
            f"- [Catalogue]({site}/algorithms): GET, lists modules, algorithms and a default workload for each",
            f"- POST {site}/run with a JSON body {{\"module\": ..., \"algorithm\": ..., \"params\": {{...}}}}: runs one algorithm and returns metrics, details and an event trace",
            f"- GET {site}/compare?module=cpu&metric=avg_waiting_time: ranks stored runs on one workload",
            "",
            "## Modules",
        ]
        for m in mods:
            names = ", ".join(a["name"] for a in m["algorithms"])
            out.append(f"- {m['module']} ({m['label']}): {names}")
        out += ["", "## Notes",
                "- Workloads are capped (for example at most 2000 items per list), so large inputs return a 422 error.",
                "- Stored history is shared and pruned, so do not rely on old run ids.",
                "- The site runs on a free host that sleeps when idle, so the first request can take about 30 seconds."]
        if full:
            out += ["", "## Default workloads", "", "Send any of these as `params`, changing the values you want to test."]
            for m in mods:
                for a in m["algorithms"]:
                    out += ["", f"### {m['module']} / {a['name']}", "```json", json.dumps(a["default_params"]), "```"]
            out += ["", "## Example", "```", f"curl -X POST {site}/run -H 'content-type: application/json' \\",
                    "  -d '{\"module\":\"cpu\",\"algorithm\":\"round_robin\",\"params\":{\"quantum\":2,"
                    "\"processes\":[{\"pid\":\"P1\",\"arrival\":0,\"burst\":5},{\"pid\":\"P2\",\"arrival\":1,\"burst\":3}]}}'", "```"]
        return "\n".join(out) + "\n"

    @app.get("/llms.txt", include_in_schema=False)
    def llms() -> PlainTextResponse:
        return PlainTextResponse(describe(False), media_type="text/plain; charset=utf-8")

    @app.get("/llms-full.txt", include_in_schema=False)
    def llms_full() -> PlainTextResponse:
        return PlainTextResponse(describe(True), media_type="text/plain; charset=utf-8")

    @app.get("/sitemap.xml", include_in_schema=False)
    def sitemap() -> Response:
        urls = "".join(f"<url><loc>{site}{path}</loc></url>" for path in ("/", "/processes", "/llms.txt"))
        body = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
        return Response(body, media_type="application/xml")

    @app.get("/config", include_in_schema=False)
    def config() -> dict[str, bool]:
        return {"public": public}

    @app.get("/health", tags=["ops"])
    def health() -> dict[str, str]:
        store.ping()
        return {"status": "ok"}

    @app.get("/algorithms", tags=["experiments"], summary="Modules, algorithms and their default workloads")
    def algorithms() -> list[dict[str, Any]]:
        return kernel.catalog()

    @app.post("/run", tags=["experiments"], summary="Run an algorithm and store the result")
    def run(request: RunRequest) -> dict[str, Any]:
        try:
            result = kernel.run(request.module, request.algorithm, request.params)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        run_id, workload_id = store.save(request.module, request.params, result, request.seed)
        return {"run_id": run_id, "workload_id": workload_id, **result.serializable()}

    @app.get("/history", tags=["experiments"], summary="Stored runs, newest first")
    def history(module: str | None = None, algorithm: str | None = None,
                limit: int = Query(50, ge=1, le=250)) -> list[dict[str, Any]]:
        return store.history(module, algorithm, limit)

    @app.get("/runs/{run_id}/events", tags=["experiments"], summary="Event trace of one run")
    def run_events(run_id: int) -> list[dict[str, Any]]:
        return store.run_events(run_id)

    @app.get("/compare", tags=["experiments"],
             summary="Rank algorithms on one workload (default: the module's latest)")
    def compare(module: str, metric: str = "avg_waiting_time", workload_id: int | None = None) -> list[dict[str, Any]]:
        return store.compare(module, metric, workload_id)

    @app.get("/stats", tags=["experiments"], summary="Average of each metric per algorithm, ranked")
    def stats(module: str | None = None) -> list[dict[str, Any]]:
        return store.stats(module)

    @app.get("/snapshots", tags=["snapshots"], dependencies=local)
    def list_snapshots(limit: int = Query(50, ge=1, le=250)) -> list[dict[str, Any]]:
        return store.snapshots(limit)

    @app.get("/snapshots/latest", tags=["snapshots"], summary="Newest snapshot, largest processes first", dependencies=local)
    def latest_snapshot(top: int = Query(20, ge=1, le=200)) -> dict[str, Any] | None:
        return store.latest_snapshot(top)

    @app.post("/snapshots/import", tags=["snapshots"],
              summary="Store a host snapshot from scripts/capture_windows_snapshot.ps1", dependencies=local)
    def import_snapshot(body: SnapshotImport) -> dict[str, Any]:
        processes = [p.model_dump() for p in body.processes]
        snapshot_id = store.save_snapshot(body.taken_at, body.source, processes)
        return {"snapshot_id": snapshot_id, "process_count": len(processes)}

    @app.post("/snapshots/capture", tags=["snapshots"],
              summary="Capture processes visible to the server (only the container's, under Docker)", dependencies=local)
    def capture_snapshot() -> dict[str, Any]:
        try:
            snap = probes.snapshot()
        except ValueError as error:
            raise HTTPException(status_code=503, detail=str(error)) from None
        snapshot_id = store.save_snapshot(snap["taken_at"], snap["source"], snap["processes"])
        return {"snapshot_id": snapshot_id, "process_count": len(snap["processes"])}

    return app


app = create_app()
