"""分析快取與比較流程，命令列與網頁共用。"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from . import SCHEMA_VERSION
from .compare import compare
from .pose import screen_view, sports2d_config
from .video import file_id, write_json

OUTPUT = Path("/data/output")
ANALYZE = (sys.executable, "-m", "fitness_poc.cli", "video")
PROGRESS = re.compile(rb"(\d+)/(\d+) \[[^\]]*(?:it/s|s/it)\]")  # Sports2D 逐格處理時印出的「已完成/總格數」


class AnalysisFailed(RuntimeError):
    pass


class AnalysisCancelled(Exception):
    pass


def analysis_dir(video: Path, view: str, mode: str, mirrored: bool, detect_every: int = 4) -> Path:
    suffix = ("_mirrored" if mirrored else "") + (f"_every{detect_every}" if detect_every != 4 else "")
    return OUTPUT / "videos" / f"{file_id(video)}_{view}_{mode}{suffix}"


def comparison_dir(name: str) -> Path:
    return OUTPUT / "comparisons" / name


def analyze_cached(video: Path, view: str, mode: str = "balanced", mirrored: bool = False, detect_every: int = 4,
                   cancel: threading.Event | None = None,
                   on_progress: Callable[[dict | None], None] = lambda _: None) -> tuple[dict, bool]:
    """回傳（分析結果，是否來自快取）。每段影片在獨立行程分析，結束後釋放記憶體，也才能中途取消。"""
    cached = load_analysis(video, view, mode, mirrored, detect_every)
    if cached:
        return cached, True
    folder = analysis_dir(video, view, mode, mirrored, detect_every)
    folder.mkdir(parents=True, exist_ok=True)
    # 降低優先權，分析吃滿 CPU 時網頁服務仍能回應
    command = ["nice", "-n", "10", *ANALYZE, str(video), "--view", view, "--mode", mode,
               "--detect-every", str(detect_every), "--output", str(folder)] + (["--mirrored"] if mirrored else [])
    log = folder / "analysis.log"
    with log.open("w", encoding="utf-8") as handle:
        process = subprocess.Popen(command, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
    progress = None
    try:
        while process.poll() is None:
            if cancel and cancel.is_set():
                raise AnalysisCancelled
            progress = _progress(log) or progress  # 後面印出的其他訊息會把數字擠掉，沿用最後一次
            on_progress(progress)
            try:
                process.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                pass
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)  # 連同它開的子行程一起停
            process.wait()
    if process.returncode == -signal.SIGKILL:
        raise AnalysisFailed("記憶體不足，分析被系統中止。請在 Docker Desktop 調高記憶體上限")
    if process.returncode:
        lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
        raise AnalysisFailed(lines[-1].split(": ", 1)[-1] if lines else "分析行程異常結束")
    return json.loads((folder / "standardized.json").read_text(encoding="utf-8")), False


def _progress(log: Path) -> dict | None:
    """只回報 Sports2D 實際數過的影格。沒有數字的階段回傳 None，不估百分比。"""
    with log.open("rb") as handle:
        handle.seek(max(0, log.stat().st_size - 300))
        found = PROGRESS.findall(handle.read())
    return {"done": int(found[-1][0]), "total": int(found[-1][1])} if found else None


def load_analysis(video: Path, view: str, mode: str = "balanced", mirrored: bool = False,
                  detect_every: int = 4) -> dict | None:
    """設定或格式改過就不沿用舊結果。CPU 與 GPU 的結果可以互相沿用，差距見 docs/GPU.md。"""
    path = analysis_dir(video, view, mode, mirrored, detect_every) / "standardized.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    expected = sports2d_config(video, path.parent, screen_view(view, mirrored), mode, data["video"]["mean_fps"], detect_every)
    stored = data["analysis"]["settings"]
    expected["pose"] |= {key: stored["pose"].get(key) for key in ("device", "backend")}
    same = all(stored[part] == expected[part] for part in ("pose", "angles", "post-processing"))
    return data if same and data["schema_version"] == SCHEMA_VERSION else None


def run_comparison(reference: dict, user: dict, reference_range, user_range, name: str) -> dict:
    result = compare(reference, user, reference_range, user_range)
    comparison_dir(name).mkdir(parents=True, exist_ok=True)
    write_json(comparison_dir(name) / "comparison.json", result, indent=1)
    return result


def load_comparison(name: str) -> dict | None:
    path = comparison_dir(name) / "comparison.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    return data if data and data["schema_version"] == SCHEMA_VERSION else None
