from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

import psycopg
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

load_dotenv()

from app.apis.deps import CORS_ORIGINS, close_pool, get_pool, open_pool  # noqa: E402
from app.apis.routers import conversations, documents, invoices, jobs, search  # noqa: E402
from app.apis.services import jobs as job_queue  # noqa: E402
from app.evaluation import api as evaluation  # noqa: E402
from app.apis.rate_limit import RateLimitMiddleware, rate_limiting_enabled  # noqa: E402


logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

RUN_WORKER = os.getenv("RUN_WORKER", "true").lower() in ("1", "true", "yes")
WORKER_PROCESSES = max(1, int(os.getenv("WORKER_PROCESSES", "1")))


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool = open_pool()
    app.state.worker = None
    app.state.worker_processes = None

    if RUN_WORKER and WORKER_PROCESSES > 1:
        from app.apis.worker import WorkerProcesses

        app.state.worker_processes = WorkerProcesses(WORKER_PROCESSES).start()
    elif RUN_WORKER:
        from app.apis.worker import JobWorker

        app.state.worker = JobWorker(pool)
        app.state.worker.start()
    else:
        logger.info("RUN_WORKER is off: run `python -m app.apis.worker` separately.")

    yield

    if app.state.worker is not None:
        app.state.worker.stop()
    if app.state.worker_processes is not None:
        app.state.worker_processes.stop()
    close_pool()


app = FastAPI(
    title="Document Intelligence API",
    version="1.0.0",
    description=(
        "Upload invoices and business documents, follow their background "
        "processing, read extracted and validated results, correct them, "
        "and search across all documents."
    ),
    lifespan=lifespan,
)

@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


if rate_limiting_enabled():
    app.add_middleware(RateLimitMiddleware)
else:
    logger.warning("Rate limiting is OFF (RATE_LIMIT_ENABLED=false).")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents.router)
app.include_router(invoices.router)
app.include_router(search.router)
app.include_router(jobs.router)
app.include_router(conversations.router)
app.include_router(evaluation.router)


@app.exception_handler(psycopg.OperationalError)
async def database_unavailable(request: Request, exc: psycopg.OperationalError):
    logger.error("Database unavailable: %s", exc)
    return JSONResponse(status_code=503, content={"detail": "Database is unavailable; try again."})


@app.get("/health", tags=["system"], summary="Database and worker status")
def health():
    database, queue = "ok", None

    try:
        with get_pool().connection() as conn:
            conn.execute("select 1")
            queue = job_queue.queue_counts(conn)
    except Exception as exc:
        database = f"error: {exc}"

    worker = app.state.worker
    processes = app.state.worker_processes
    if processes is not None:
        worker_info = {"mode": "processes", "alive": processes.alive, "processes": processes.status()}
    elif worker is not None:
        worker_info = {"mode": "in-process", "alive": worker.alive, "threads": worker.concurrency,
                       "running": list(worker.current_jobs.values())}
    else:
        worker_info = {"mode": "external (python -m app.apis.worker)"}

    from app.services import llm
    healthy = database == "ok" and (worker is None or worker.alive) and (processes is None or processes.alive)

    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ok" if healthy else "degraded", "database": database,
                 "worker": worker_info, "jobs": queue, "llm": llm.status()},
    )
