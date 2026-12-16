"""sandbox-runner: chạy đoạn Python lạ trong container tạm, cô lập.

API (nội bộ, Bearer SANDBOX_TOKEN):
  POST /run   {"code": "..."} -> {exit_code, timed_out, stdout, stderr, oom_killed, runtime, seconds}
  GET  /probe -> {kernel, runtime, image}
  GET  /health, GET /metrics (không cần token)
Người gọi chỉ gửi được `code`; image, mạng, mount, giới hạn đều cố định ở phía server.
"""
import hmac
import logging
import os
import threading
import time

import docker
import requests
from docker.errors import APIError, ImageNotFound, NotFound
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, ConfigDict, Field

log = logging.getLogger("sandbox-runner")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

TOKEN = os.environ.get("SANDBOX_TOKEN", "")
IMAGE = os.environ.get("SANDBOX_IMAGE", "python:3.12-slim")
TIMEOUT_S = float(os.environ.get("SANDBOX_TIMEOUT", "10"))
MEM = os.environ.get("SANDBOX_MEM", "128m")
PIDS = int(os.environ.get("SANDBOX_PIDS", "64"))
NANO_CPUS = int(float(os.environ.get("SANDBOX_CPUS", "0.5")) * 1e9)
RUNTIME_PREF = os.environ.get("SANDBOX_RUNTIME", "auto")  # auto | runsc | runc
LABEL = "day28.sandbox"
STDOUT_MAX, STDERR_MAX = 4000, 2000

RUNS = Counter("day28_sandbox_runs_total", "Số lần chạy sandbox", ["outcome"])
RUN_SECONDS = Histogram("day28_sandbox_run_seconds", "Thời gian một lần chạy sandbox",
                        buckets=(0.5, 1, 2, 3, 5, 8, 10, 15, 30))

client = docker.from_env(timeout=30)
_runtime_lock = threading.Lock()
_runtime: str | None = None


def runtime() -> str:
    """runsc (gVisor) nếu Docker có, ngược lại runc + cờ cứng hóa."""
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            if RUNTIME_PREF != "auto":
                _runtime = RUNTIME_PREF
            else:
                available = client.info().get("Runtimes", {}) or {}
                _runtime = "runsc" if "runsc" in available else "runc"
            log.info("sandbox runtime = %s", _runtime)
        return _runtime


def ensure_image() -> None:
    try:
        client.images.get(IMAGE)
    except ImageNotFound:
        log.info("kéo image sandbox %s", IMAGE)
        client.images.pull(IMAGE)


def cleanup_orphans() -> None:
    for c in client.containers.list(all=True, filters={"label": LABEL}):
        try:
            c.remove(force=True)
        except APIError:
            pass


def check_auth(authorization: str | None) -> None:
    if not TOKEN:
        raise HTTPException(500, "SANDBOX_TOKEN chưa cấu hình")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "thiếu Bearer token")
    if not hmac.compare_digest(authorization[7:].strip().encode(), TOKEN.encode()):
        raise HTTPException(401, "token sai")


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # không cho gửi image/mount/network...
    code: str = Field(min_length=1, max_length=8000)


app = FastAPI(title="sandbox-runner")


@app.on_event("startup")
def _startup() -> None:
    try:
        ensure_image()
        cleanup_orphans()
        runtime()
    except Exception as exc:  # không chết khi Docker chưa sẵn: /health sẽ báo
        log.warning("startup: %s", exc.__class__.__name__)


def _run(code: str) -> dict:
    container = None
    started = time.monotonic()
    timed_out = False
    try:
        container = client.containers.create(
            IMAGE,
            command=["python", "-I", "-c", code],
            network_mode="none",
            read_only=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            user="65534:65534",
            pids_limit=PIDS,
            mem_limit=MEM,
            memswap_limit=MEM,
            nano_cpus=NANO_CPUS,
            ipc_mode="none",
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
            working_dir="/tmp",
            environment={"HOME": "/tmp", "PYTHONDONTWRITEBYTECODE": "1"},
            runtime=runtime(),
            labels={LABEL: "1"},
            detach=True,
        )
        container.start()
        try:
            exit_code = container.wait(timeout=TIMEOUT_S).get("StatusCode", -1)
        except (requests.exceptions.ReadTimeout, requests.exceptions.ConnectionError):
            timed_out = True
            try:
                container.kill()
            except APIError:
                pass
            exit_code = 137
        stdout = container.logs(stdout=True, stderr=False).decode("utf-8", "replace")[:STDOUT_MAX]
        stderr = container.logs(stdout=False, stderr=True).decode("utf-8", "replace")[:STDERR_MAX]
        container.reload()
        state = container.attrs.get("State", {})
        used_runtime = container.attrs.get("HostConfig", {}).get("Runtime") or runtime()
        return {
            "exit_code": exit_code,
            "timed_out": timed_out,
            "stdout": stdout,
            "stderr": stderr,
            "oom_killed": bool(state.get("OOMKilled", False)),
            "runtime": used_runtime,
            "seconds": round(time.monotonic() - started, 3),
        }
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except (APIError, NotFound):
                pass


@app.post("/run")
def run(req: RunRequest, authorization: str | None = Header(default=None)) -> dict:
    check_auth(authorization)
    t0 = time.monotonic()
    outcome = "error"
    try:
        result = _run(req.code)
        outcome = "timeout" if result["timed_out"] else ("ok" if result["exit_code"] == 0 else "error")
        return result
    except ImageNotFound:
        raise HTTPException(503, "image sandbox chưa có")
    except APIError as exc:
        log.error("docker api: %s", exc.explanation if hasattr(exc, "explanation") else exc)
        raise HTTPException(503, "không tạo được sandbox")
    finally:
        RUNS.labels(outcome=outcome).inc()
        RUN_SECONDS.observe(time.monotonic() - t0)


@app.get("/probe")
def probe(authorization: str | None = Header(default=None)) -> dict:
    check_auth(authorization)
    r = _run("import platform; print(platform.release())")
    return {"kernel": r["stdout"].strip(), "runtime": r["runtime"], "image": IMAGE}


@app.get("/health")
def health() -> dict:
    try:
        client.ping()
    except Exception:
        raise HTTPException(503, "docker không phản hồi")
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
