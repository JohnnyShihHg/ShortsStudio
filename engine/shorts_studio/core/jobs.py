"""In-process background job manager with progress reporting and cancellation."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class JobInfo(BaseModel):
    job_id: str
    kind: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"] = "queued"
    progress: float = 0.0
    message: str = ""
    result: Any = None
    error: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class JobManager:
    """Bounded worker pool for media ingest, alignment, and video rendering jobs."""

    def __init__(
        self,
        *,
        max_workers: int = 2,
        on_update: Callable[[JobInfo], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, JobInfo] = {}
        self._futures: dict[str, Future[Any]] = {}
        self._cancel_flags: dict[str, threading.Event] = {}
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ss_job")
        self._on_update = on_update

    def set_on_update(self, callback: Callable[[JobInfo], None] | None) -> None:
        self._on_update = callback

    def _emit(self, info: JobInfo) -> None:
        if self._on_update is not None:
            try:
                self._on_update(info.model_copy(deep=True))
            except Exception:
                pass

    def submit(
        self,
        kind: str,
        fn: Callable[[Callable[[float, str], None]], Any],
        *,
        metadata: dict[str, Any] | None = None,
    ) -> JobInfo:
        job_id = f"job_{uuid.uuid4().hex[:10]}"
        cancel_ev = threading.Event()
        info = JobInfo(job_id=job_id, kind=kind, metadata=dict(metadata or {}))

        with self._lock:
            self._jobs[job_id] = info
            self._cancel_flags[job_id] = cancel_ev

        self._emit(info)

        def _report(progress: float, message: str = "") -> None:
            if cancel_ev.is_set():
                raise InterruptedError("工作已被使用者取消")
            with self._lock:
                cur = self._jobs[job_id]
                cur.progress = max(0.0, min(1.0, float(progress)))
                cur.message = message
                cur.updated_at = datetime.now(UTC).isoformat()
                snapshot = cur.model_copy(deep=True)
            self._emit(snapshot)

        def _runner() -> Any:
            if cancel_ev.is_set():
                with self._lock:
                    cur = self._jobs[job_id]
                    cur.status = "cancelled"
                    cur.updated_at = datetime.now(UTC).isoformat()
                    snap = cur.model_copy(deep=True)
                self._emit(snap)
                return None

            with self._lock:
                cur = self._jobs[job_id]
                cur.status = "running"
                cur.updated_at = datetime.now(UTC).isoformat()
                snap = cur.model_copy(deep=True)
            self._emit(snap)

            try:
                res = fn(_report)
            except InterruptedError as exc:
                with self._lock:
                    cur = self._jobs[job_id]
                    cur.status = "cancelled"
                    cur.message = str(exc)
                    cur.updated_at = datetime.now(UTC).isoformat()
                    snap = cur.model_copy(deep=True)
                self._emit(snap)
                return None
            except Exception as exc:
                with self._lock:
                    cur = self._jobs[job_id]
                    cur.status = "failed"
                    cur.error = str(exc)
                    cur.message = f"執行失敗：{exc}"
                    cur.updated_at = datetime.now(UTC).isoformat()
                    snap = cur.model_copy(deep=True)
                self._emit(snap)
                return None

            with self._lock:
                cur = self._jobs[job_id]
                cur.status = "completed"
                cur.progress = 1.0
                cur.result = res
                cur.updated_at = datetime.now(UTC).isoformat()
                snap = cur.model_copy(deep=True)
            self._emit(snap)
            return res

        fut = self._executor.submit(_runner)
        with self._lock:
            self._futures[job_id] = fut
        return info.model_copy(deep=True)

    def get(self, job_id: str) -> JobInfo | None:
        with self._lock:
            info = self._jobs.get(job_id)
            return info.model_copy(deep=True) if info else None

    def list_jobs(self) -> list[JobInfo]:
        with self._lock:
            return [j.model_copy(deep=True) for j in self._jobs.values()]

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            ev = self._cancel_flags.get(job_id)
            info = self._jobs.get(job_id)
            fut = self._futures.get(job_id)
            if ev is None or info is None:
                return False
            ev.set()
            if fut and fut.cancel():
                info.status = "cancelled"
                info.updated_at = datetime.now(UTC).isoformat()
                self._emit(info)
            return True

    def shutdown(self, wait: bool = True) -> None:
        with self._lock:
            for ev in self._cancel_flags.values():
                ev.set()
        self._executor.shutdown(wait=wait)
