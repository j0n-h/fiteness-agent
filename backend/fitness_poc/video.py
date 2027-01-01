"""影片基本資訊與原始時間戳。

為什麼需要這支程式：Sports2D 0.8.35 輸出的時間是「影格序號 ÷ 四捨五入後的幀率」，
不是影片裡真正的時間戳。29.97 fps 會被當成 30 fps，手機的可變幀率影片誤差更大。
這裡用 PyAV 逐幀讀出原始時間戳，之後以影格序號對回去。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import av
import numpy as np


class VideoError(ValueError):
    """影片無法分析，訊息會直接顯示給使用者。"""


@dataclass
class VideoInfo:
    video_id: str
    file_name: str
    codec: str
    width: int          # 套用旋轉資訊後、實際顯示的寬
    height: int
    rotation: int
    frame_count: int
    duration_s: float
    mean_fps: float
    variable_frame_rate: bool
    first_frame_s: float

    def to_dict(self) -> dict:
        return asdict(self)


def file_id(path: Path) -> str:
    """用內容雜湊當影片 ID，同一支影片改檔名也能沿用分析結果。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def write_json(path: Path, data: dict, indent: int | None = None) -> None:
    """先寫到暫存檔再換名。中途被取消或斷電，不會留下讀不出來的半個檔案。"""
    partial = path.with_name(path.name + ".part")
    partial.write_text(json.dumps(data, ensure_ascii=False, indent=indent, allow_nan=False), encoding="utf-8")
    partial.replace(path)


def read_video(path: Path) -> tuple[VideoInfo, np.ndarray]:
    """回傳影片資訊，以及每個影格在播放器時間軸上的秒數。"""
    path = Path(path)
    if not path.is_file():
        raise VideoError(f"找不到影片：{path.name}")

    try:
        with av.open(str(path)) as container:
            if not container.streams.video:
                raise VideoError(f"{path.name} 沒有影像軌")
            stream = container.streams.video[0]
            stream.thread_type = "AUTO"
            # 播放器的 0 秒對應容器起點，影像軌可能比聲音軌晚開始
            origin = (container.start_time or 0) / av.time_base
            times, rotation, size = [], 0, (0, 0)
            for frame in container.decode(stream):
                if frame.pts is None:
                    raise VideoError(f"{path.name} 有影格缺少時間戳，請先轉檔")
                if not times:
                    rotation = int(getattr(frame, "rotation", 0) or 0)
                    size = (frame.width, frame.height)
                times.append(float(frame.pts * frame.time_base) - origin)
            codec = stream.codec_context.name
    except av.error.FFmpegError as error:
        raise VideoError(f"{path.name} 無法解碼：{error}") from error

    if len(times) < 2:
        raise VideoError(f"{path.name} 的可用影格不足")

    timestamps = np.asarray(times)
    steps = np.diff(timestamps)
    if (steps <= 0).any():
        raise VideoError(f"{path.name} 的時間戳沒有遞增，請先轉檔")

    width, height = size if rotation % 180 == 0 else size[::-1]
    median_step = float(np.median(steps))
    info = VideoInfo(
        video_id=file_id(path),
        file_name=path.name,
        codec=codec,
        width=width,
        height=height,
        rotation=rotation,
        frame_count=len(times),
        duration_s=float(timestamps[-1] - timestamps[0] + median_step),
        mean_fps=float((len(times) - 1) / (timestamps[-1] - timestamps[0])),
        # 容器時間基底會造成約 1 毫秒的捨入，超過中位間隔 20% 才視為可變幀率
        variable_frame_rate=bool(np.abs(steps - median_step).max() > 0.2 * median_step),
        first_frame_s=float(timestamps[0]),
    )
    return info, timestamps
