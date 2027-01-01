"""呼叫 Sports2D 分析一段影片，並整理成統一格式。

姿態推論、追蹤、角度、離群值剔除、插值與濾波全部由 Sports2D 處理，這裡不重做。
只補三個實測確認的缺口：
1. Sports2D 不輸出逐點可信度。包住它建立的推論器，把同一次推論的原始結果抄一份，不重跑模型。
2. TRC／MOT 沒有標示哪些值是插值。用上面的原始結果比對出「偵測」「插值」「缺值」。
3. TRC／MOT 的時間是影格序號除以整數幀率。用影格序號換回影片原始時間戳。
"""

from __future__ import annotations

import importlib
import os
import resource
import subprocess
import time
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import numpy as np

from . import SCHEMA_VERSION
from .models import ensure_models
from .video import VideoInfo, read_video, write_json

# 影片中看到的是受試者的哪一面。left／right 指「朝向鏡頭的身體側」
VIEWS = ("front", "back", "left", "right")

LIKELIHOOD = 0.6          # 單點可信度門檻。預設 0.3 會收下被遮住的手，依據見 docs/PHASE0_TEST_RECORD.md
PERSON_LIKELIHOOD = 0.5   # 整個人的平均可信度門檻（Sports2D 預設）
PERSON_FRACTION = 0.3     # 有效關節點比例門檻（Sports2D 預設）
DETECT_EVERY = (4, 8, 12)  # 每幾格重新找一次人，其餘影格沿用前一格的位置。4 是 Sports2D 預設
SUBJECT_SECONDS = 5  # 用最前面幾秒出現的人當作要追蹤的本人
MAX_GAP_S = 0.2           # 超過這個長度的缺口不插值

MISSING, DETECTED, INTERPOLATED = 0, 1, 2

JOINT_ANGLES = ["Right shoulder", "Left shoulder", "Right elbow", "Left elbow", "Right hip", "Left hip",
                "Right knee", "Left knee"]
SEGMENT_ANGLES = ["Trunk", "Shoulders", "Head", "Right arm", "Left arm", "Right forearm", "Left forearm"]


class PoseError(RuntimeError):
    """影片可以解碼，但得不到可用的姿態。"""


class _RecordingTracker:
    """轉交給原本的推論器，同時保留每一幀的原始關節點與可信度。

    只把可信的人交給 Sports2D 編號。Sports2D 編號後才套用同樣的門檻，人離開畫面時，
    編號會先被低可信度的假人帶走，回到畫面後就接不回來。
    """

    def __init__(self, tracker, frames: list):
        self._tracker = tracker
        self._frames = frames

    def __call__(self, frame):
        keypoints, scores = self._tracker(frame)
        keypoints, scores = np.array(keypoints, dtype=float), np.array(scores, dtype=float)
        self._frames.append((keypoints, scores))
        if scores.ndim != 2:
            return keypoints, scores
        likely = scores >= LIKELIHOOD
        average = np.where(likely, scores, 0).sum(axis=1) / np.maximum(likely.sum(axis=1), 1)
        real = (likely.mean(axis=1) >= PERSON_FRACTION) & (average >= PERSON_LIKELIHOOD)
        return keypoints[real], scores[real]


@lru_cache
def choose_device() -> tuple[str, str]:
    """回傳（裝置, 推論後端）。GPU 版映像而且容器拿得到 NVIDIA 顯示卡時用 GPU，其他情況用 CPU。

    Sports2D 的 auto 要另外安裝 PyTorch 才認得 CUDA，所以自行判斷。FITNESS_DEVICE=cpu 可強制使用 CPU。
    """
    cpu = ("cpu", "openvino")
    if os.environ.get("FITNESS_DEVICE") == "cpu":
        return cpu
    try:
        version("onnxruntime-gpu")
        found = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=20)
    except (PackageNotFoundError, OSError, subprocess.TimeoutExpired):
        return cpu
    return ("cuda", "onnxruntime") if found.returncode == 0 and "GPU" in found.stdout else cpu


def sports2d_config(video: Path, output_dir: Path, view: str, mode: str, fps: float, detect_every: int = 4) -> dict:
    return {
        "base": {
            "video_input": video.name,
            "video_dir": str(video.parent),
            "result_dir": str(output_dir),
            "nb_persons_to_detect": 1,
            "person_ordering_method": "largest_size",  # 只看最前面幾秒，見 _main_person
            # 不用 auto：它依腳尖方向逐幀判斷左右，正面影片會在兩側跳動，使角度正負號翻轉
            "visible_side": [view],
            "time_range": [],
            "show_realtime_results": False,
            "save_vid": False,
            "save_img": False,
            "save_pose": True,
            "calculate_angles": True,
            "save_angles": True,
        },
        "pose": {
            "pose_model": "Body_with_feet",
            "mode": mode,
            "det_frequency": detect_every,
            "device": "cpu",
            "backend": "openvino",
            # 預設消失 1 秒就當成新的人，只留其中一段。鏡頭晃動或短暫出鏡後，要接回同一個人
            "max_unseen_time": 600,
            "blur_faces": False,
            "keypoint_likelihood_threshold": LIKELIHOOD,
            "average_likelihood_threshold": PERSON_LIKELIHOOD,
            "keypoint_number_threshold": PERSON_FRACTION,
        },
        "px_to_meters_conversion": {"to_meters": False, "make_c3d": False, "save_calib": False},
        "angles": {"joint_angles": JOINT_ANGLES, "segment_angles": SEGMENT_ANGLES},
        "post-processing": {
            "interpolate": True,
            # 預設會補滿 100 影格並用最後值填長缺口，遮擋會看起來像真的量到
            "interp_gap_smaller_than": max(1, round(MAX_GAP_S * fps)),
            "fill_large_gaps_with": "nan",
            "sections_to_keep": "all",
            "min_chunk_size": 10,
            "reject_outliers": True,
            "filter": True,
            "filter_type": "butterworth",
            "butterworth": {"cut_off_frequency": 6, "order": 4},
            "show_graphs": False,
            "save_graphs": False,
        },
        "kinematics": {"do_ik": False, "do_augmentation": False},
    }


def screen_view(view: str, mirrored: bool) -> str:
    """鏡像影片中，本人的右側在畫面上看起來像左側。Sports2D 需要的是畫面上看到的那一側。"""
    return {"left": "right", "right": "left"}.get(view, view) if mirrored else view


def analyze(video: Path, output_dir: Path, view: str, mode: str = "balanced", mirrored: bool = False,
            detect_every: int = 4) -> dict:
    """分析一段影片。請在獨立行程中呼叫：Sports2D 會把設定寫回模組層級的預設值。"""
    if view not in VIEWS:
        raise ValueError(f"視角必須是 {VIEWS} 其中之一")
    if detect_every not in DETECT_EVERY:
        raise ValueError(f"找人頻率必須是 {DETECT_EVERY} 其中之一")
    started = time.perf_counter()
    video, output_dir = Path(video).resolve(), Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    info, timestamps = read_video(video)
    decoded = time.perf_counter()
    models = ensure_models(mode)
    models_ready = time.perf_counter()

    # Sports2D 套件內同時有 process 函式與 process 模組，要用模組路徑取得後者
    process_module = importlib.import_module("Sports2D.process")
    sports2d = importlib.import_module("Sports2D.Sports2D")
    raw_frames: list = []
    original_setup = process_module.setup_pose_tracker
    config = sports2d_config(video, output_dir, screen_view(view, mirrored), mode, info.mean_fps, detect_every)
    device, backend = choose_device()
    config["pose"].update(device=device, backend=backend)
    if device == "cuda":
        import onnxruntime
        onnxruntime.preload_dlls(directory="")  # 使用隨套件安裝的 CUDA 函式庫

    def setup(model_class, det_frequency, mode, tracking, *_):
        nonlocal device
        _use_full_precision()
        tracker = original_setup(model_class, det_frequency, mode, tracking, backend, device)
        if device == "cuda" and not _on_gpu(tracker):
            print("顯示卡無法執行模型，改用 CPU")
            device = "cpu"
            tracker = original_setup(model_class, det_frequency, mode, tracking, "openvino", device)
        return _RecordingTracker(tracker, raw_frames)

    original_order = process_module.get_personIDs_with_largest_size
    process_module.setup_pose_tracker = setup
    process_module.get_personIDs_with_largest_size = (
        lambda xs, ys, **_: _main_person(xs, ys, frames=round(SUBJECT_SECONDS * info.mean_fps)))
    imported = time.perf_counter()
    try:
        sports2d.process(config)
    finally:
        process_module.setup_pose_tracker = original_setup
        process_module.get_personIDs_with_largest_size = original_order
    finished = time.perf_counter()

    result = standardize(info, timestamps, output_dir / f"{video.stem}_Sports2D", raw_frames, view, mirrored)
    result["analysis"].update(
        device=device,  # 實際使用的裝置
        settings=config,
        models=models,
        timing_s={
            "decode_timestamps": round(decoded - started, 2),
            "model_check_or_download": round(models_ready - decoded, 2),
            "import_libraries": round(imported - models_ready, 2),
            "sports2d": round(finished - imported, 2),
            "total": round(time.perf_counter() - started, 2),
        },
        peak_memory_mb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024),
    )
    write_json(output_dir / "standardized.json", result)
    return result


def _main_person(xs: np.ndarray, ys: np.ndarray, frames: int) -> np.ndarray:
    """從有人出現起的前幾秒選出本人：體型 × 出現時間最大的人，之後整段都跟著他。

    Sports2D 內建的 largest_size 取整段影片的平均大小，有人走過鏡頭前就會選到路人。
    輸入是影格 × 人 × 關節點。
    """
    size = np.hypot(np.fmax.reduce(xs, axis=2) - np.fmin.reduce(xs, axis=2),
                    np.fmax.reduce(ys, axis=2) - np.fmin.reduce(ys, axis=2))
    first = int(np.isfinite(size).any(axis=1).argmax())
    return np.nansum(size[first:first + frames], axis=0).argsort()[::-1][:1]


def _use_full_precision() -> None:
    """ARM 處理器（Apple Silicon）預設用 16 位元運算，關節位置會和 x64 不同。統一用 32 位元。"""
    import openvino
    original = openvino.Core.compile_model
    if getattr(original, "full_precision", False):
        return

    def compile_model(self, model, device_name=None, config=None):
        return original(self, model, device_name, {**(config or {}), "INFERENCE_PRECISION_HINT": "f32"})

    compile_model.full_precision = True
    openvino.Core.compile_model = compile_model


def _on_gpu(tracker) -> bool:
    """顯示卡初始化失敗時，ONNX Runtime 會自行改用 CPU 而不報錯，必須查實際狀態。"""
    return all("CUDAExecutionProvider" in model.session.get_providers()
               for model in (tracker.det_model, tracker.pose_model))


def standardize(info: VideoInfo, timestamps: np.ndarray, raw_dir: Path, raw_frames: list,
                view: str, mirrored: bool) -> dict:
    """把 TRC、MOT 與原始推論結果合併，逐點標示來源。"""
    from anytree import PreOrderIter
    from Pose2Sim.common import angle_dict, read_mot, read_trc
    from Pose2Sim.skeletons import HALPE_26

    trc_files, mot_files = sorted(raw_dir.glob("*_px_person*.trc")), sorted(raw_dir.glob("*_angles_person*.mot"))
    if not trc_files or not mot_files:
        raise PoseError("影片中找不到可持續追蹤的人")
    coords, _, trc_time, markers, header = read_trc(str(trc_files[0]))
    angles, mot_time, _ = read_mot(str(mot_files[0]))

    # TRC 時間 × 檔頭幀率 = 影格序號。再用序號對回原始時間戳
    rate = float(header[2].split("\t")[0])
    index = np.rint(trc_time.to_numpy(float) * rate).astype(int)
    count = info.frame_count
    keep = index < count
    index = index[keep]

    ids = {node.name: node.id for node in PreOrderIter(HALPE_26) if node.id is not None}
    xy = np.full((count, len(markers), 2), np.nan)
    values = coords.to_numpy(float).reshape(len(coords), len(markers), 3)
    xy[index] = values[keep][:, :, :2]

    scores, accepted, visible_people = _match_person(raw_frames, xy, [ids[m] for m in markers])
    present = np.isfinite(xy).all(axis=2)
    detected = present & accepted
    status = np.where(detected, DETECTED, np.where(present, INTERPOLATED, MISSING))

    if mirrored:  # 自拍鏡像：畫面左右相反，模型標的左右也相反
        markers = [_swap_side(m) for m in markers]
    keypoints = {
        name: {
            "x": _numbers(xy[:, k, 0], 1),
            "y": _numbers(xy[:, k, 1], 1),
            "score": _numbers(scores[:, k], 3),
            "status": status[:, k].tolist(),
        }
        for k, name in enumerate(markers)
    }

    mot_index = np.rint(mot_time.to_numpy(float) * rate).astype(int)
    mot_keep = mot_index < count
    angle_output = {}
    for name in (a.lower() for a in JOINT_ANGLES + SEGMENT_ANGLES):
        series = np.full(count, np.nan)
        if name in angles:
            series[mot_index[mot_keep]] = angles[name].to_numpy(float)[mot_keep]
        points, kind, offset, scale = angle_dict[name]
        target = _swap_side(name) if mirrored else name
        angle_output[target.replace(" ", "_")] = {
            "unit": "deg",
            "source": "Sports2D MOT",
            "definition": {"points": points, "type": kind, "offset": offset, "scale": scale},
            "values": _numbers(series, 2),
        }

    body = [markers.index(m) for m in ("RShoulder", "LShoulder", "RElbow", "LElbow", "RWrist", "LWrist", "RHip", "LHip")]
    return {
        "schema_version": SCHEMA_VERSION,
        "video": info.to_dict(),
        "view": view,
        "mirrored": mirrored,
        "coordinate_system": "影像像素，原點在左上角，x 向右、y 向下，已套用影片旋轉資訊",
        "status_codes": {"0": "缺值", "1": "模型偵測後經 Sports2D 濾波", "2": "短缺口插值"},
        "frames": {
            "time_s": [round(float(t), 6) for t in timestamps],
            "time_source": "PyAV 原始時間戳，對齊播放器時間軸",
        },
        "keypoints": keypoints,
        "angles": angle_output,
        "analysis": {
            "versions": {p: version(p) for p in ("sports2d", "pose2sim", "rtmlib", "openvino", "opencv-python-headless", "av")},
            "raw_files": [trc_files[0].name, mot_files[0].name],
            "sports2d_rows": int(len(trc_time)),
            "inferred_frames": len(raw_frames),
            "frames_with_multiple_people": int((visible_people > 1).sum()),
            # 八個軀幹與手臂關節點中，有多少「點 × 影格」是模型直接偵測到的
            "tracking_coverage": round(float(detected[:, body].mean()), 4),
            "tracking_coverage_definition": "肩、肘、腕、髖共 8 點，模型直接偵測的點數 ÷（8 × 影片影格數）",
        },
    }


def _match_person(raw_frames: list, xy: np.ndarray, ids: list[int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """在每幀的原始偵測中找出 Sports2D 選定的人，取回可信度，並套用相同門檻。"""
    count, points = xy.shape[:2]
    scores = np.full((count, points), np.nan)
    accepted = np.zeros((count, points), dtype=bool)
    people = np.zeros(count, dtype=int)
    for f, (raw_xy, raw_score) in enumerate(raw_frames[:count]):
        if raw_xy.ndim != 3 or not len(raw_xy):
            continue
        candidates, confidence = raw_xy[:, ids], raw_score[:, ids]
        people[f] = int((np.nanmean(confidence, axis=1) >= PERSON_LIKELIHOOD).sum())
        if not np.isfinite(xy[f]).any():
            continue
        distance = np.nanmedian(np.linalg.norm(candidates - xy[f], axis=2), axis=1)
        best = int(np.nanargmin(distance))
        extent = np.nanmax(xy[f], axis=0) - np.nanmin(xy[f], axis=0)
        if distance[best] > 0.1 * np.linalg.norm(extent):
            continue  # 最接近的人也差太遠，表示這幀是補出來的
        scores[f] = confidence[best]
        good = confidence[best] >= LIKELIHOOD
        if good.mean() >= PERSON_FRACTION and confidence[best][good].mean() >= PERSON_LIKELIHOOD:
            accepted[f] = good
    return scores, accepted, people


def _swap_side(name: str) -> str:
    for a, b in (("right ", "left "), ("left ", "right ")):
        if name.startswith(a):
            return b + name[len(a):]
    if name[0] in "RL" and name[1:2].isupper():
        return ("L" if name[0] == "R" else "R") + name[1:]
    return name


def _numbers(values: np.ndarray, digits: int) -> list:
    return [round(float(v), digits) if np.isfinite(v) else None for v in values]
