"""本機網頁用的 API。設定與狀態存在資料庫，分析由 jobs.Worker 在背景執行。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import time
import uuid
from collections.abc import AsyncIterable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import av
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse
from pydantic import BaseModel, ConfigDict, Field

from . import pipeline
from .ai import AiError, Gemini
from .jobs import SIDE_LABEL, SIDES, Worker
from .pose import choose_device
from .report import REQUEST_RULES, Draft, ReportError, check_report, report_text, request_text
from .store import ACTIVE, RECORD, Store, import_phase0
from .vault import Vault
from .video import file_id

UPLOADS = Path("/data/input/uploads")
DATABASE = Path("/data/db/fitness.db")
SECRETS = Path("/data/secrets")
SUFFIXES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm"}
ORIGINS = ["http://localhost:3300", "http://127.0.0.1:3300"]      # 要和 compose.yaml 的埠號一致
API_DOCS = ["http://localhost:8300", "http://127.0.0.1:8300"]
MAX_BYTES = 1 << 30
MAX_SECONDS = 120
DRAWN = ("Head", "Neck", "Hip", "RShoulder", "LShoulder", "RElbow", "LElbow", "RWrist", "LWrist",
         "RHip", "LHip", "RKnee", "LKnee", "RAnkle", "LAnkle")

View = Literal["front", "back", "left", "right"]
Side = Literal["reference", "user"]
Range = tuple[float | None, float | None]


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = Store(DATABASE)
    import_phase0(store, pipeline.OUTPUT / "comparisons", UPLOADS)
    app.state.store, app.state.worker = store, Worker(store, UPLOADS)
    app.state.ai, app.state.writing = Gemini(store, Vault(SECRETS)), set()
    app.state.worker.start()
    yield
    await run_in_threadpool(app.state.worker.stop)
    store.close()


async def only_local_pages(request: Request) -> None:
    """CORS 只擋得住讀取。別的網站仍能送出不帶內容的 POST，所以會改變狀態的請求另外檢查來源。"""
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin not in ORIGINS + API_DOCS:
        raise HTTPException(403, "只接受本機網頁的操作")


app = FastAPI(title="Fitness AI", lifespan=lifespan, dependencies=[Depends(only_local_pages)])
# 只有本機的網頁能讀取影片與結果，其他網站的程式讀不到
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type"])


class Ranges(BaseModel):
    reference: Range = (None, None)
    user: Range = (None, None)


class Record(BaseModel):
    """使用者自己填的訓練紀錄。只更新有送來的欄位。"""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    exercise: str = Field("", max_length=60)
    sets: str = Field("", max_length=60)
    load: str = Field("", max_length=60)
    note: str = Field("", max_length=2000)


class AiSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    model: str | None = Field(None, pattern=r"^[a-z0-9][a-z0-9.\-]{0,79}$")


class NewKey(BaseModel):
    key: str   # 格式由 save_key 檢查。用欄位限制的話，錯誤訊息會附上金鑰


class Confirmed(BaseModel):
    """使用者看過的內容。送出前內容若有變動，就不送。"""
    basis: str


def find(job_id: str) -> dict:
    job = app.state.store.get(job_id)
    if job is None:
        raise HTTPException(404, "找不到這次比較，可能已經刪除")
    return job


def finished(job: Annotated[dict, Depends(find)]) -> dict:
    if job["status"] != "done":
        raise HTTPException(409, "分析尚未完成")
    return job


Found = Annotated[dict, Depends(find)]
Finished = Annotated[dict, Depends(finished)]


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/comparisons")
def history() -> list[dict]:
    return [_state(job) for job in app.state.store.all()]


@app.post("/api/comparisons", status_code=202)
def create(reference: UploadFile, user: UploadFile, view: View = Form(),
           reference_mirrored: bool = Form(False), user_mirrored: bool = Form(False),
           detect_every: Literal["4", "8", "12"] = Form("4"), exercise: str = Form("", max_length=60)) -> dict:
    store: Store = app.state.store
    request = {"view": view, "detect_every": int(detect_every)}
    for side, upload, mirrored in (("reference", reference, reference_mirrored), ("user", user, user_mirrored)):
        path = _save(upload, SIDE_LABEL[side])
        request[side] = {"stored": path.name, "file_name": Path(upload.filename or "").name, "mirrored": mirrored}
    # 影片與設定都相同就是同一筆紀錄，不會重複分析
    key = json.dumps([view, request["detect_every"]] + [[request[s]["stored"], request[s]["mirrored"]] for s in SIDES])
    job_id = hashlib.sha256(key.encode()).hexdigest()[:16]
    existing = store.get(job_id)
    if existing is None:
        store.add(job_id, request)
    elif existing["status"] in ("failed", "cancelled"):
        store.requeue(job_id)
    if exercise.strip():
        store.update(job_id, exercise=exercise.strip())
    app.state.worker.notify()
    return _public(job_id)


@app.get("/api/comparisons/{job_id}")
def read(job: Found) -> dict:
    return _public(job["id"])


@app.patch("/api/comparisons/{job_id}")
def edit(job: Found, record: Record) -> dict:
    if changed := record.model_dump(exclude_unset=True):
        app.state.store.update(job["id"], **changed)
    return _public(job["id"])


@app.delete("/api/comparisons/{job_id}", status_code=204)
def remove(job: Found) -> None:
    """連同影片與骨架一起刪除，其他紀錄還在用的影片會保留。"""
    if job["status"] in ACTIVE:
        raise HTTPException(409, "分析還在進行，請先取消")
    app.state.store.delete(job["id"])
    shutil.rmtree(pipeline.comparison_dir(job["id"]), ignore_errors=True)
    kept = {other["request"][side]["stored"] for other in app.state.store.all() for side in SIDES}
    for stored in {job["request"][side]["stored"] for side in SIDES} - kept:
        (UPLOADS / stored).unlink(missing_ok=True)
        for folder in (pipeline.OUTPUT / "videos").glob(f"{Path(stored).stem}_*"):
            shutil.rmtree(folder, ignore_errors=True)


@app.post("/api/comparisons/{job_id}/cancel")
def cancel(job: Found) -> dict:
    app.state.worker.cancel(job["id"])
    return _public(job["id"])


@app.post("/api/comparisons/{job_id}/rerun", status_code=202)
def rerun(job: Found) -> dict:
    """保留選好的範圍與備註。影片的骨架資料還能用時不會重跑推論。"""
    if job["status"] not in ACTIVE:
        app.state.store.requeue(job["id"])
        app.state.worker.notify()
    return _public(job["id"])


@app.get("/api/comparisons/{job_id}/events", response_class=EventSourceResponse)
async def events(job: Found) -> AsyncIterable[dict]:
    """狀態有變就送出，結束後關閉。斷線時改用上面的 GET 也能查到同樣的狀態。"""
    sent = None
    while True:
        state = _state(await run_in_threadpool(find, job["id"]))
        if state != sent:
            yield state
            sent = state
        if state["status"] not in ACTIVE:
            return
        await asyncio.sleep(0.5)


@app.post("/api/comparisons/{job_id}/ranges")
def change_ranges(job: Finished, ranges: Ranges) -> dict:
    """改選動作範圍只重算比較，不重跑姿態推論。"""
    pipeline.run_comparison(*(_analysis(job, side) for side in SIDES), ranges.reference, ranges.user, job["id"])
    app.state.store.update(job["id"], ranges=ranges.model_dump())
    return _public(job["id"])


@app.get("/api/comparisons/{job_id}/skeleton/{side}")
def skeleton(job: Finished, side: Side) -> dict:
    data = _analysis(job, side)
    return {
        "width": data["video"]["width"], "height": data["video"]["height"],
        "time_s": data["frames"]["time_s"],
        "points": {name: {k: data["keypoints"][name][k] for k in ("x", "y", "status")}
                   for name in DRAWN if name in data["keypoints"]},
    }


@app.get("/api/comparisons/{job_id}/video/{side}")
def video(job: Found, side: Side) -> FileResponse:
    path = UPLOADS / job["request"][side]["stored"]
    if not path.is_file():
        raise HTTPException(404, "影片檔案已不在這台電腦上")
    return FileResponse(path, media_type=SUFFIXES[path.suffix])  # 支援 Range，拖曳進度不需下載整段


# ---- 外部 AI。都用 async，關閉開關時才能立刻中止進行中的請求 ----

@app.get("/api/ai")
async def ai_state() -> dict:
    return app.state.ai.state()


@app.patch("/api/ai")
async def change_ai(settings: AiSettings) -> dict:
    app.state.ai.configure(**settings.model_dump(exclude_none=True))
    return app.state.ai.state()


@app.put("/api/ai/key")
async def save_key(new: NewKey) -> dict:
    try:
        app.state.ai.save_key(new.key)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return app.state.ai.state()


@app.delete("/api/ai/key")
async def forget_key() -> dict:
    app.state.ai.forget_key()
    return app.state.ai.state()


@app.post("/api/ai/test")
async def check_ai() -> dict:
    """讀取模型清單，確認金鑰與網路。不送出量測內容。"""
    began = time.monotonic()
    try:
        models = await app.state.ai.models()
    except AiError as error:
        return {"status": error.status, "message": error.message, "latency_ms": None, "models": None}
    return {"status": "connected", "message": "已連線", "latency_ms": round((time.monotonic() - began) * 1000), "models": models}


@app.post("/api/comparisons/{job_id}/reports", status_code=201)
async def write_report(job: Finished, confirmed: Confirmed) -> dict:
    result = await run_in_threadpool(pipeline.load_comparison, job["id"])
    request = _ai_request(job, result)
    if request is None:
        raise HTTPException(409, "這次無法比較，沒有可以寫成報告的內容")
    if request["basis"] != confirmed.basis:
        raise HTTPException(409, "內容剛剛有變動，所以沒有送出。請重新整理，看過最新的內容再試")
    if job["id"] in app.state.writing:
        raise HTTPException(409, "這份報告還在產生，請稍候")
    app.state.writing.add(job["id"])
    try:
        written = await app.state.ai.write(request["text"], Draft.model_json_schema())
        content = check_report(written["text"], result)
    except AiError as error:
        raise HTTPException(409 if error.status in ("off", "no_key") else 502, error.message) from None
    except ReportError as error:
        raise HTTPException(502, str(error)) from None
    finally:
        app.state.writing.discard(job["id"])
    app.state.store.add_report(job["id"], model=written["model"], basis=request["basis"], content=content, usage=written["usage"])
    return await run_in_threadpool(_public, job["id"])


def _save(upload: UploadFile, label: str) -> Path:
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in SUFFIXES:
        raise HTTPException(415, f"{label}影片格式不支援，請使用 MP4、MOV 或 WebM")
    UPLOADS.mkdir(parents=True, exist_ok=True)
    partial = UPLOADS / f"{uuid.uuid4().hex}.part"
    try:
        with partial.open("wb") as handle:
            shutil.copyfileobj(upload.file, handle, 1 << 20)
        if partial.stat().st_size > MAX_BYTES:
            raise HTTPException(413, f"{label}影片超過 1 GB，請先剪短")
        try:
            with av.open(str(partial)) as container:
                seconds = (container.duration or 0) / av.time_base if container.streams.video else None
        except av.error.FFmpegError:
            seconds = None
        if seconds is None:
            raise HTTPException(422, f"{label}檔案不是可讀取的影片")
        if seconds > MAX_SECONDS:
            raise HTTPException(422, f"{label}影片長 {seconds:.0f} 秒，請先剪到 {MAX_SECONDS} 秒以內")
        final = UPLOADS / f"{file_id(partial)}{suffix}"
        partial.replace(final)
        return final
    finally:
        partial.unlink(missing_ok=True)


def _analysis(job: dict, side: str) -> dict:
    request = job["request"]
    path = UPLOADS / request[side]["stored"]
    data = path.is_file() and pipeline.load_analysis(
        path, request["view"], mirrored=request[side]["mirrored"], detect_every=request["detect_every"])
    if not data:
        raise HTTPException(409, "這段影片的骨架資料不存在或版本較舊，請按「重新分析」")
    return data


def _state(job: dict) -> dict:
    """清單與進度用的精簡狀態，不含比較結果。"""
    began = job["started_at"] or job["queued_at"]
    return {
        **{key: job[key] for key in ("id", "created_at", "status", "stage", "error", "request", "timing")},
        "progress": app.state.worker.progress(job["id"]),
        "elapsed_s": int((job["finished_at"] or time.time()) - began),
        "device": choose_device()[0],
        "record": {key: job[key] for key in RECORD},
    }


def _ai_request(job: dict, result: dict | None) -> dict | None:
    """會送給 AI 的完整內容。basis 用來判斷內容有沒有變，不含寫作規則，改版後舊報告才不會全部變成過期。"""
    text = request_text(result, job["exercise"])
    return text and {"text": text, "basis": hashlib.sha256(text.removeprefix(REQUEST_RULES).encode()).hexdigest()[:16]}


def _public(job_id: str) -> dict:
    job = find(job_id)
    result = pipeline.load_comparison(job_id) if job["status"] == "done" else None
    request = _ai_request(job, result)
    reports = [{**{key: row[key] for key in ("id", "created_at", "model", "usage")}, **row["content"],
                "stale": not request or row["basis"] != request["basis"]} for row in app.state.store.reports(job_id)]
    return {**_state(job), "result": result, "ai_text": report_text(result), "ai_request": request, "reports": reports}
