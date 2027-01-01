"""背景分析。一次只跑一件，避免兩個姿態模型同時搶 CPU 與記憶體。"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from .pipeline import AnalysisCancelled, AnalysisFailed, analyze_cached, run_comparison
from .store import Store

SIDES = ("reference", "user")
SIDE_LABEL = {"reference": "示範", "user": "本人"}


class Worker:
    def __init__(self, store: Store, uploads: Path):
        self._store, self._uploads = store, uploads
        self._lock = threading.Lock()  # 取件與取消不能同時發生，否則會取消到下一件
        self._wake, self._cancel = threading.Event(), threading.Event()
        self._current: str | None = None
        self._progress: dict | None = None
        self._stopping = False
        self._thread = threading.Thread(target=self._loop, name="analysis", daemon=True)

    def start(self) -> None:
        self._store.requeue_interrupted()
        self._wake.set()
        self._thread.start()

    def stop(self) -> None:
        """關閉服務。跑到一半的工作留在「執行中」，下次啟動會重新排隊。"""
        with self._lock:
            self._stopping = True
            self._cancel.set()
        self._wake.set()
        self._thread.join()

    def notify(self) -> None:
        self._wake.set()

    def cancel(self, job_id: str) -> None:
        with self._lock:
            if not self._store.cancel_queued(job_id) and self._current == job_id:
                self._cancel.set()

    def progress(self, job_id: str) -> dict | None:
        return self._progress if self._current == job_id else None

    def _loop(self) -> None:
        _warm_up()
        while not self._stopping:
            self._wake.wait()
            self._wake.clear()
            while job := self._take():
                self._run(job)

    def _take(self) -> dict | None:
        with self._lock:
            self._progress = None
            job = None if self._stopping else self._store.claim_next()
            self._current = job["id"] if job else None
            if job:
                self._cancel.clear()
            return job

    def _run(self, job: dict) -> None:
        job_id, request, stage, data, timing = job["id"], job["request"], "", {}, {}
        try:
            for side in SIDES:
                stage, began = f"分析{SIDE_LABEL[side]}影片", time.perf_counter()
                self._store.update(job_id, stage=stage)
                data[side], cached = analyze_cached(
                    self._uploads / request[side]["stored"], request["view"], mirrored=request[side]["mirrored"],
                    detect_every=request["detect_every"], cancel=self._cancel, on_progress=self._set_progress)
                self._progress = None
                timing[side] = {"seconds": round(time.perf_counter() - began, 1), "cached": cached,
                                "device": data[side]["analysis"].get("device", "cpu")}
                self._store.update(job_id, timing=dict(timing))
            stage = "比較兩段動作"
            self._store.update(job_id, stage=stage)
            run_comparison(data["reference"], data["user"], job["ranges"]["reference"], job["ranges"]["user"], job_id)
            self._finish(job_id, "done", "完成")
        except AnalysisCancelled:
            if not self._stopping:
                self._finish(job_id, "cancelled", "已取消")
        except AnalysisFailed as error:
            self._finish(job_id, "failed", stage, f"{stage}時停止：{error}")
        except Exception as error:  # 背景工作的例外不會出現在頁面，必須轉成狀態
            logging.getLogger(__name__).exception("%s失敗", stage)
            self._finish(job_id, "failed", stage, f"{stage}時發生未預期的錯誤：{error}")

    def _set_progress(self, progress: dict | None) -> None:
        self._progress = progress

    def _finish(self, job_id: str, status: str, stage: str, error: str | None = None) -> None:
        self._store.update(job_id, status=status, stage=stage, error=error, finished_at=time.time())


def _warm_up() -> None:
    """tslearn 第一次對齊要編譯數秒，先在背景做掉。"""
    from tslearn.metrics import dtw_path
    dtw_path([[0.0], [1.0]], [[0.0], [1.0]])
